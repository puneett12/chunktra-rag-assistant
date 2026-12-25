"use client";

import { motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Evidence } from "@/components/evidence";
import { QuestionBox } from "@/components/question-box";
import { SiteHeader } from "@/components/site-header";
import { Skeleton } from "@/components/ui/skeleton";
import { type Answer, ApiError, ask, getDocuments, getUsers, type Source, type User } from "@/lib/api";
import { niceTitle, parseAnswer, place } from "@/lib/text";
import { cn } from "@/lib/utils";

const EXAMPLES = [
  "How much notice stops the ABC Company agreement from renewing?",
  "What is the cap on Halcyon fee increases?",
  "What did the Meridian board decide about Project Kestrel?",
  "How much is the retention payment at Meridian?",
];

type State =
  | { step: "idle" }
  | { step: "asking"; question: string }
  | { step: "answered"; question: string; result: Answer }
  | { step: "failed"; question: string; message: string; sources: Source[] };

const told = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong. Try again.");

export function AskPage() {
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [state, setState] = useState<State>({ step: "idle" });
  const running = useRef<AbortController | null>(null);

  useEffect(() => {
    getUsers().then(
      (all) => {
        setUsers(all);
        setUserId((all.find((u) => u.id === "guest") ?? all[0]).id);
      },
      (e) => setProblem(told(e)),
    );
    return () => running.current?.abort();
  }, []);

  useEffect(() => {
    if (!userId) return;
    const stop = new AbortController();
    getDocuments(userId, stop.signal).then(
      (docs) => {
        if (stop.signal.aborted) return;
        setDocuments(docs.length);
        setProblem(null);
      },
      (e) => !stop.signal.aborted && setProblem(told(e)),
    );
    return () => stop.abort();
  }, [userId]);

  const switchUser = (id: string) => {
    // the last person's answer must not stay on screen for the next one
    running.current?.abort();
    setState({ step: "idle" });
    setDocuments(null);
    setUserId(id);
  };

  const submit = useCallback(
    async (question: string) => {
      if (!userId) return;
      running.current?.abort();
      const mine = new AbortController();
      running.current = mine;
      setState({ step: "asking", question });
      try {
        const result = await ask(question, userId, mine.signal);
        if (!mine.signal.aborted) setState({ step: "answered", question, result });
      } catch (e) {
        if (mine.signal.aborted) return;
        setState({
          step: "failed",
          question,
          message: told(e),
          sources: e instanceof ApiError ? e.sources : [],
        });
      }
    },
    [userId],
  );

  const user = users.find((u) => u.id === userId) ?? null;
  const idle = state.step === "idle";

  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader users={users} user={user} onUser={switchUser} />
      <main className={cn("mx-auto flex w-full max-w-6xl flex-1 flex-col px-6 pb-20", idle && "justify-center")}>
        {idle && (
          <motion.h1
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            className="mx-auto mb-10 max-w-3xl text-center font-heading text-5xl leading-[1.08] tracking-tight text-balance sm:text-6xl"
          >
            Ask your contracts
          </motion.h1>
        )}
        <div className={cn("w-full", idle ? "mx-auto max-w-2xl" : "max-w-3xl pt-4")}>
          <QuestionBox
            value={text}
            busy={state.step === "asking" || !userId}
            onChange={setText}
            onAsk={() => submit(text.trim())}
          />
        </div>
        {problem && (
          <p role="alert" className="mx-auto mt-6 max-w-2xl text-center text-sm text-destructive">
            {problem}
          </p>
        )}
        {idle && (
          <div className="mx-auto mt-8 w-full max-w-2xl">
            <ul className="divide-y border-y">
              {EXAMPLES.map((q) => (
                <li key={q}>
                  <button
                    type="button"
                    disabled={!userId}
                    className="w-full px-1 py-3.5 text-left text-[0.95rem] text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:text-foreground focus-visible:underline"
                    onClick={() => {
                      setText(q);
                      submit(q);
                    }}
                  >
                    {q}
                  </button>
                </li>
              ))}
            </ul>
            {user && documents !== null && (
              <p className="mt-5 text-center text-sm text-muted-foreground">
                {documents} documents are open to {user.name}. The last two questions need more access than a guest has.
              </p>
            )}
          </div>
        )}
        <div aria-live="polite">
          {state.step === "asking" && <Waiting documents={documents} />}
          {state.step === "failed" && (
            <Result
              key={`failed ${state.question}`}
              sources={state.sources}
              note={state.sources.length ? "These passages were found before it stopped." : undefined}
            >
              <p role="alert" className="font-heading text-2xl leading-snug">
                {state.message}
              </p>
            </Result>
          )}
          {state.step === "answered" && <Answered key={state.question} result={state.result} />}
        </div>
      </main>
    </div>
  );
}

function Waiting({ documents }: { documents: number | null }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <div className="mt-12 max-w-3xl">
      <p className="text-sm text-muted-foreground">
        Searching {documents ?? "your"} documents and writing an answer
        <span aria-hidden className="ml-2 tabular-nums">{seconds} s</span>
      </p>
      <div className="mt-6 space-y-3">
        <Skeleton className="h-6 w-full" />
        <Skeleton className="h-6 w-11/12" />
        <Skeleton className="h-6 w-3/5" />
      </div>
      {seconds >= 15 && (
        <p className="mt-6 text-sm text-muted-foreground">
          The first question after a start is slower, because the models have to load.
        </p>
      )}
    </div>
  );
}

function Answered({ result }: { result: Answer }) {
  const pieces = useMemo(
    () => parseAnswer(result.answer ?? "", result.sources.length),
    [result.answer, result.sources.length],
  );
  if (!result.grounded) {
    return (
      <Result sources={result.sources} note="The closest passages, in case they help. They do not contain the answer.">
        <p className="font-heading text-2xl leading-snug text-balance">
          No answer found in the documents available to you.
        </p>
      </Result>
    );
  }
  return (
    <Result sources={result.sources} pieces={pieces}>
      {(selected, select) => (
        <p className="font-heading text-[1.6rem] leading-[1.45] whitespace-pre-line [overflow-wrap:anywhere]">
          {pieces.map((piece, i) =>
            piece.kind === "text" ? (
              <span key={i}>{piece.text}</span>
            ) : (
              <button
                key={i}
                type="button"
                aria-label={`Show source ${piece.n}`}
                aria-pressed={selected === piece.n}
                onClick={() => select(piece.n, piece.claim)}
                className="mx-0.5 inline-flex size-6 -translate-y-0.5 items-center justify-center rounded-full bg-secondary font-sans text-xs font-medium text-secondary-foreground transition-colors outline-none hover:bg-primary hover:text-primary-foreground focus-visible:ring-3 focus-visible:ring-ring/50 aria-pressed:bg-primary aria-pressed:text-primary-foreground"
              >
                {piece.n}
              </button>
            ),
          )}
        </p>
      )}
    </Result>
  );
}

type Select = (n: number, claim: string) => void;
type ResultProps = {
  sources: Source[];
  pieces?: ReturnType<typeof parseAnswer>;
  note?: string;
  children: React.ReactNode | ((selected: number | null, select: Select) => React.ReactNode);
};

/** The answer and its sources on the left, the chosen passage on the right. */
function Result({ sources, pieces = [], note, children }: ResultProps) {
  const claimFor = (n: number) => {
    const cite = pieces.find((p) => p.kind === "cite" && p.n === n);
    return cite?.kind === "cite" ? cite.claim : "";
  };
  const cited = new Set(pieces.flatMap((p) => (p.kind === "cite" ? [p.n] : [])));
  const first = [...cited][0] ?? sources[0]?.n ?? null;
  const [chosen, setChosen] = useState({ n: first, claim: first ? claimFor(first) : "" });
  const source = sources.find((s) => s.n === chosen.n);

  const select: Select = (n, claim) => {
    setChosen({ n, claim });
    // on a phone the passage is below the answer
    document.getElementById("evidence")?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      className="mt-12 grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]"
    >
      <section>
        {typeof children === "function" ? children(chosen.n, select) : children}
        {note && <p className="mt-6 text-sm text-muted-foreground">{note}</p>}
        {sources.length > 0 && (
          <ol aria-label="Sources" className="mt-10 border-t">
            {sources.map((s) => (
              <li key={s.chunk_id} className="border-b">
                <button
                  type="button"
                  aria-pressed={chosen.n === s.n}
                  onClick={() => select(s.n, claimFor(s.n))}
                  className="group flex w-full items-baseline gap-4 py-3.5 text-left outline-none focus-visible:underline"
                >
                  <span className={cn("w-4 text-sm tabular-nums", cited.has(s.n) ? "font-semibold text-primary" : "text-muted-foreground")}>
                    {s.n}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[0.95rem] group-aria-pressed:font-medium">{niceTitle(s.title)}</span>
                    <span className="block truncate text-sm text-muted-foreground">{place(s)}</span>
                  </span>
                  {cited.has(s.n) && <span className="text-xs text-primary">Cited</span>}
                </button>
              </li>
            ))}
          </ol>
        )}
      </section>
      <div id="evidence" className="lg:sticky lg:top-8 lg:self-start">
        {source && <Evidence source={source} claim={chosen.claim} />}
      </div>
    </motion.div>
  );
}
