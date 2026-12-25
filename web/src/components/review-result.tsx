"use client";

import { CircleAlert, CircleCheck, CircleHelp, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { type Decision, decide, type Draft, type Finding, type Review, told } from "@/lib/api";
import { FACT_LABELS, factValue, longDate, stepText } from "@/lib/text";
import { cn } from "@/lib/utils";

const LEVELS: Record<Finding["level"], { icon: typeof CircleAlert; name: string; tone: string }> = {
  problem: { icon: CircleAlert, name: "Problem", tone: "text-destructive" },
  check: { icon: TriangleAlert, name: "Check", tone: "text-warning" },
  missing: { icon: CircleHelp, name: "Not found", tone: "text-muted-foreground" },
  ok: { icon: CircleCheck, name: "Fine", tone: "text-primary" },
};

type Props = {
  review: Review;
  userId: string;
  titleOf: (id: string) => string;
  onDecided: (review: Review) => void;
};

export function ReviewResult({ review, userId, titleOf, onDecided }: Props) {
  const facts = review.facts ?? {};
  const first = Object.keys(FACT_LABELS).find((k) => facts[k]) ?? null;
  const [chosen, setChosen] = useState(first);
  const fact = chosen ? facts[chosen] : undefined;

  return (
    <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}>
      <p className="mt-2 text-sm text-muted-foreground">Reviewed on {longDate(review.today)}</p>
      <ul aria-label="Findings" className="mt-8 max-w-3xl space-y-5">
        {(review.assessment?.findings ?? []).map((f, i) => {
          const { icon: Icon, name, tone } = LEVELS[f.level];
          return (
            <li key={i} className="flex gap-3.5">
              <Icon role="img" aria-label={name} className={cn("mt-1 size-5 shrink-0", tone)} />
              <div>
                <p className={cn("leading-7", f.level === "problem" && "font-heading text-xl leading-snug")}>{f.text}</p>
                {f.source && <p className="mt-1 text-sm text-muted-foreground">{f.source}</p>}
              </div>
            </li>
          );
        })}
      </ul>

      <div className="mt-14 grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        <section>
          <h3 className="font-heading text-2xl">Facts</h3>
          <ul aria-label="Facts" className="mt-4 border-t">
            {Object.entries(FACT_LABELS).map(([key, label]) => {
              const got = facts[key];
              return (
                <li key={key} className="border-b">
                  <button
                    type="button"
                    disabled={!got}
                    aria-pressed={chosen === key}
                    onClick={() => {
                      setChosen(key);
                      document.getElementById("evidence")?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
                    }}
                    className="group flex w-full items-baseline justify-between gap-6 py-3.5 text-left outline-none focus-visible:underline"
                  >
                    <span className="text-muted-foreground group-aria-pressed:text-foreground">{label}</span>{" "}
                    <span className={cn("text-right", got ? "font-medium group-aria-pressed:text-primary" : "text-muted-foreground")}>
                      {got ? factValue(got.value) : "Not found"}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <details className="mt-6 text-sm text-muted-foreground">
            <summary className="cursor-pointer">What it did ({review.steps?.length ?? 0} steps)</summary>
            <ol className="mt-3 space-y-1.5">
              {(review.steps ?? []).map((s, i) => (
                <li key={i}>{stepText(s, titleOf)}</li>
              ))}
            </ol>
          </details>
        </section>
        <div id="evidence" className="lg:sticky lg:top-8 lg:self-start">
          {fact && chosen && (
            <motion.article
              key={chosen}
              aria-label={`Evidence for ${FACT_LABELS[chosen]}`}
              initial={{ opacity: 0, x: 16 }}
              animate={{ opacity: 1, x: 0 }}
              className="rounded-2xl border bg-card p-7"
            >
              <h4 className="font-heading text-xl leading-snug [overflow-wrap:anywhere]">{titleOf(fact.doc_id)}</h4>
              <p className="mt-1.5 text-sm text-muted-foreground">
                {fact.section && fact.section !== "(preamble)" ? `Section ${fact.section}` : "Opening section"}
                {review.helped?.includes(chosen) && " · found by the backup checklist"}
              </p>
              <blockquote className="mt-6 leading-7 [overflow-wrap:anywhere]">{fact.quote}</blockquote>
            </motion.article>
          )}
        </div>
      </div>

      {review.status === "waiting" ? (
        <Decide review={review} userId={userId} onDecided={onDecided} />
      ) : (
        <Outcome review={review} />
      )}
    </motion.div>
  );
}

const CHOICES = [
  { action: "approve", label: "Approve" },
  { action: "edit", label: "Edit" },
  { action: "reject", label: "Reject" },
] as const;

function Decide({ review, userId, onDecided }: Pick<Props, "review" | "userId" | "onDecided">) {
  const drafts = review.drafts ?? [];
  const [choices, setChoices] = useState<Record<string, Decision["action"]>>({});
  const [bodies, setBodies] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const bodyOf = (d: Draft) => bodies[d.id] ?? d.body;
  const settled = drafts.filter((d) => choices[d.id] && (choices[d.id] !== "edit" || bodyOf(d).trim()));
  const ready = settled.length === drafts.length && !saving;

  const confirm = async () => {
    if (!ready) return;
    setSaving(true);
    setError(null);
    try {
      const decisions = Object.fromEntries(
        drafts.map((d): [string, Decision] => [
          d.id,
          choices[d.id] === "edit" ? { action: "edit", body: bodyOf(d) } : { action: choices[d.id] },
        ]),
      );
      onDecided(await decide(review.review_id, decisions, userId));
    } catch (e) {
      setError(told(e));
      setSaving(false);
    }
  };

  return (
    <section className="mt-16">
      <h3 className="font-heading text-2xl">Your decision</h3>
      <div className="mt-6 grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-2">
        {drafts.map((d) => (
          <article key={d.id} aria-label={d.title} className="rounded-2xl border bg-card p-7">
            <DraftHead draft={d} />
            {choices[d.id] === "edit" ? (
              <Textarea
                aria-label={`New text for: ${d.title}`}
                value={bodyOf(d)}
                maxLength={20000}
                onChange={(e) => setBodies((b) => ({ ...b, [d.id]: e.target.value }))}
                className="mt-5 min-h-64 bg-background p-4 text-[0.95rem] leading-7 md:text-[0.95rem]"
              />
            ) : (
              <p className="mt-5 text-[0.95rem] leading-7 whitespace-pre-line [overflow-wrap:anywhere]">{d.body}</p>
            )}
            <fieldset className="mt-6 flex flex-wrap gap-2 border-t pt-5" disabled={saving}>
              <legend className="sr-only">Decision for: {d.title}</legend>
              {CHOICES.map(({ action, label }) => (
                <label
                  key={action}
                  className="cursor-pointer rounded-full border px-4 py-1.5 text-sm transition-colors hover:border-primary has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground has-focus-visible:ring-3 has-focus-visible:ring-ring/50"
                >
                  <input
                    type="radio"
                    className="sr-only"
                    name={`${review.review_id} ${d.id}`}
                    checked={choices[d.id] === action}
                    onChange={() => setChoices((c) => ({ ...c, [d.id]: action }))}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
          </article>
        ))}
      </div>
      <div className="mt-8 flex flex-wrap items-center gap-5">
        <Button className="h-11 rounded-xl px-6" disabled={!ready} onClick={confirm}>
          Confirm decisions
        </Button>
        <p className="text-sm text-muted-foreground">
          {settled.length} of {drafts.length} decided. Approved drafts are saved as files, not sent.
        </p>
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
    </section>
  );
}

function DraftHead({ draft }: { draft: Draft }) {
  return (
    <>
      <p className="text-sm text-muted-foreground">
        {draft.kind === "reminder" && draft.date ? `Reminder for ${longDate(draft.date)}` : `Email to ${draft.to}`}
      </p>
      <h4 className="mt-1 font-heading text-xl leading-snug text-balance [overflow-wrap:anywhere]">{draft.title}</h4>
    </>
  );
}

function Outcome({ review }: { review: Review }) {
  const saved = review.saved ?? [];
  if (!review.drafts?.length) return <p className="mt-16 text-muted-foreground">There was nothing to draft.</p>;
  return (
    <section role="status" className="mt-16">
      <h3 className="font-heading text-2xl">{saved.length ? "Saved. Nothing was sent." : "Nothing was saved."}</h3>
      {saved.length ? (
        <>
          <p className="mt-2 text-muted-foreground">In the project folder, under data/outbox:</p>
          <ul className="mt-3 space-y-1 [overflow-wrap:anywhere]">
            {saved.map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </>
      ) : (
        <p className="mt-2 text-muted-foreground">You rejected every draft.</p>
      )}
    </section>
  );
}
