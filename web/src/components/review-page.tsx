"use client";

import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import { ReviewResult } from "@/components/review-result";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/components/ui/combobox";
import { getReview, getReviews, type Review, type ReviewSummary, startReview, told } from "@/lib/api";
import { longDate, niceTitle, stepText } from "@/lib/text";

const POLL_MS = 2000;

export function ReviewPage() {
  const { user, problem } = useSession();
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-6 pt-4 pb-20">
      <h1 className="font-heading text-4xl tracking-tight">Renewal review</h1>
      <p className="mt-3 max-w-2xl text-muted-foreground">
        An agent reads one contract, checks its dates against your policy and drafts what to send. You decide on every
        draft, and nothing is ever sent.
      </p>
      {problem && <p role="alert" className="mt-6 text-sm text-destructive">{problem}</p>}
      {/* the key throws everything away when the user changes */}
      {user && <Reviews key={user.id} userId={user.id} />}
    </main>
  );
}

function Reviews({ userId }: { userId: string }) {
  const { documents, picked } = useSession();
  const [doc, setDoc] = useState<string | null>(picked?.id ?? null);
  const [mine, setMine] = useState<ReviewSummary[]>([]);
  const [openId, setOpenId] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    getReviews(userId).then(setMine, () => {});   // the list is a convenience; the page works without it
  }, [userId]);
  useEffect(refresh, [refresh]);

  const titleOf = (id: string) => niceTitle(documents?.find((d) => d.id === id)?.title ?? id.replace(/[-_]/g, " "));
  const items = (documents ?? [])
    .map((d) => ({ value: d.id, label: niceTitle(d.title) }))
    .sort((a, b) => a.label.localeCompare(b.label));

  const start = async () => {
    if (!doc || starting) return;
    setStarting(true);
    setError(null);
    try {
      setOpenId((await startReview(doc, userId)).review_id);
      refresh();
    } catch (e) {
      setError(told(e));
    }
    setStarting(false);
  };

  const active = mine.filter((r) => r.status === "waiting" || r.status === "running");
  const earlier = mine.filter((r) => r.status === "done").slice(0, 5);

  return (
    <>
      <div className="mt-8 flex max-w-2xl flex-wrap gap-3">
        <Combobox
          items={items}
          value={items.find((i) => i.value === doc) ?? null}
          onValueChange={(item) => setDoc(item?.value ?? null)}
        >
          <ComboboxInput
            aria-label="Contract"
            placeholder="Choose a contract"
            className="h-11 min-w-0 flex-1 basis-72 rounded-xl bg-card px-1.5"
          />
          <ComboboxContent>
            <ComboboxEmpty>No contract matches that.</ComboboxEmpty>
            <ComboboxList>
              {(item: { value: string; label: string }) => (
                <ComboboxItem key={item.value} value={item} className="py-2 pl-3">
                  {item.label}
                </ComboboxItem>
              )}
            </ComboboxList>
          </ComboboxContent>
        </Combobox>
        <Button className="h-11 rounded-xl px-5" disabled={!doc || starting} onClick={start}>
          Start review
        </Button>
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
      {openId ? (
        <OpenReview key={openId} id={openId} userId={userId} titleOf={titleOf} onChange={refresh} />
      ) : (
        <>
          <ReviewList title="Waiting for you" reviews={active} titleOf={titleOf} onOpen={setOpenId} />
          <ReviewList title="Decided" reviews={earlier} titleOf={titleOf} onOpen={setOpenId} />
        </>
      )}
      {openId && (
        <Button
          variant="link"
          className="mt-12 px-0 text-muted-foreground"
          onClick={() => {
            setOpenId(null);
            refresh();
          }}
        >
          Back to all your reviews
        </Button>
      )}
    </>
  );
}

type ListProps = {
  title: string;
  reviews: ReviewSummary[];
  titleOf: (id: string) => string;
  onOpen: (id: string) => void;
};

function ReviewList({ title, reviews, titleOf, onOpen }: ListProps) {
  if (!reviews.length) return null;
  return (
    <section className="mt-12 max-w-2xl">
      <h2 className="font-heading text-xl">{title}</h2>
      <ul aria-label={title} className="mt-3 border-t">
        {reviews.map((r) => (
          <li key={r.review_id} className="border-b">
            <button
              type="button"
              onClick={() => onOpen(r.review_id)}
              className="flex w-full items-baseline justify-between gap-4 py-3.5 text-left outline-none hover:text-primary focus-visible:underline"
            >
              <span className="min-w-0 [overflow-wrap:anywhere]">{titleOf(r.doc_id)}</span>{" "}
              <span className="shrink-0 text-sm text-muted-foreground">
                {r.status === "running" ? "Still reading" : longDate(r.today)}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

type OpenProps = { id: string; userId: string; titleOf: (id: string) => string; onChange: () => void };

/** One review: followed while it runs, then shown for a decision. */
function OpenReview({ id, userId, titleOf, onChange }: OpenProps) {
  const [review, setReview] = useState<Review | null>(null);
  const [trouble, setTrouble] = useState<string | null>(null);

  useEffect(() => {
    const stop = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const look = async () => {
      let again = true;
      try {
        const now = await getReview(id, userId, stop.signal);
        if (stop.signal.aborted) return;
        setReview(now);
        setTrouble(null);
        again = now.status === "running";
      } catch (e) {
        if (stop.signal.aborted) return;
        setTrouble(told(e));    // it may still be running, so keep looking
      }
      if (again) timer = setTimeout(look, POLL_MS);
    };
    look();
    return () => {
      stop.abort();
      clearTimeout(timer);
    };
  }, [id, userId]);

  return (
    <div className="mt-14">
      {trouble && <p role="alert" className="mb-6 text-sm text-destructive">{trouble}</p>}
      {review && (
        <h2 className="font-heading text-3xl leading-tight tracking-tight text-balance [overflow-wrap:anywhere]">
          {titleOf(review.doc_id)}
        </h2>
      )}
      {review?.status === "running" && <Following review={review} titleOf={titleOf} />}
      {review?.status === "failed" && (
        <p role="alert" className="mt-4 max-w-2xl text-destructive">
          {review.error}
        </p>
      )}
      {(review?.status === "waiting" || review?.status === "done") && (
        <ReviewResult
          review={review}
          userId={userId}
          titleOf={titleOf}
          onDecided={(done) => {
            setReview(done);
            onChange();
          }}
        />
      )}
    </div>
  );
}

function Following({ review, titleOf }: { review: Review; titleOf: (id: string) => string }) {
  return (
    <div className="mt-4 max-w-2xl">
      <p role="status" className="text-sm text-muted-foreground">
        Reading the contract. This takes a minute or two, and you can leave and come back.
      </p>
      <ol aria-label="Steps so far" className="mt-6 border-t">
        <AnimatePresence initial={false}>
          {(review.steps ?? []).map((step, i) => (
            <motion.li
              key={i}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              className="border-b py-3 text-[0.95rem]"
            >
              {stepText(step, titleOf)}
            </motion.li>
          ))}
        </AnimatePresence>
      </ol>
      <span aria-hidden className="mt-5 block h-0.5 w-24 animate-pulse rounded-full bg-primary motion-reduce:animate-none" />
    </div>
  );
}
