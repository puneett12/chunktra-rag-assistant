"use client";

import { useEffect, useState } from "react";
import { useSession } from "@/components/session";
import { Skeleton } from "@/components/ui/skeleton";
import { getUsage, told, type UsageDay } from "@/lib/api";
import { longDate } from "@/lib/text";

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

export function Usage() {
  const { user } = useSession();
  const userId = user?.id;
  const [days, setDays] = useState<UsageDay[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!userId) return;
    const stop = new AbortController();
    getUsage(userId, stop.signal).then(
      (d) => !stop.signal.aborted && setDays(d),
      (e) => !stop.signal.aborted && setError(told(e)),
    );
    return () => stop.abort();
  }, [userId]);

  if (error) return <p role="alert" className="mt-6 text-sm text-destructive">{error}</p>;
  if (!days) return <Skeleton className="mt-6 h-64 w-full" />;
  const total = (key: "questions" | "reviews") => days.reduce((sum, d) => sum + d[key], 0);
  const busy = days.filter((d) => d.questions || d.reviews).reverse();
  return (
    <>
      <p className="mt-2 text-muted-foreground">Your last {days.length} days, counted from the audit log.</p>
      <dl className="mt-8 flex gap-14">
        {(["questions", "reviews"] as const).map((key) => (
          <div key={key} className="flex flex-col-reverse">
            <dt className="text-sm text-muted-foreground">{key === "questions" ? "Questions asked" : "Reviews started"}</dt>
            <dd className="font-heading text-4xl">{total(key)}</dd>
          </div>
        ))}
      </dl>
      <Chart days={days} />
      {busy.length > 0 && (
        <details className="mt-8">
          <summary className="cursor-pointer text-sm text-muted-foreground hover:text-foreground">Show as a table</summary>
          <table className="mt-4 w-full max-w-md text-sm tabular-nums">
            <thead className="text-left text-muted-foreground">
              <tr className="border-b">
                <th className="py-2 font-normal">Day</th>
                <th className="py-2 text-right font-normal">Questions</th>
                <th className="py-2 text-right font-normal">Reviews</th>
              </tr>
            </thead>
            <tbody>
              {busy.map((d) => (
                <tr key={d.day} className="border-b">
                  <td className="py-2">{longDate(d.day)}</td>
                  <td className="py-2 text-right">{d.questions}</td>
                  <td className="py-2 text-right">{d.reviews}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </>
  );
}

function Chart({ days }: { days: UsageDay[] }) {
  const [at, setAt] = useState<number | null>(null);
  const most = Math.max(...days.map((d) => d.questions));
  // an even top, so the line half way up is a whole number
  const top = Math.max(2, Math.ceil(most / 2) * 2);
  const shown = at === null ? null : days[at];
  return (
    <figure className="mt-10">
      <figcaption className="flex min-h-6 flex-wrap justify-between gap-x-6 text-sm">
        <span>Questions per day</span>
        <span className="text-muted-foreground tabular-nums">
          {shown && `${longDate(shown.day)}: ${count(shown.questions, "question")}, ${count(shown.reviews, "review")}`}
        </span>
      </figcaption>
      <div className="mt-4 flex gap-3 text-xs text-muted-foreground tabular-nums">
        <div aria-hidden className="flex h-44 w-5 flex-col justify-between text-right leading-none">
          <span className="-translate-y-1/2">{top}</span>
          <span>{top / 2}</span>
          <span className="translate-y-1/2">0</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="relative h-44 border-y" onPointerLeave={() => setAt(null)}>
            <div aria-hidden className="absolute inset-x-0 top-1/2 border-t" />
            <ul aria-label="Questions per day" className="relative flex h-full">
              {days.map((d, i) => (
                <li
                  key={d.day}
                  tabIndex={0}
                  aria-label={`${longDate(d.day)}: ${count(d.questions, "question")}, ${count(d.reviews, "review")}`}
                  onPointerEnter={() => setAt(i)}
                  onFocus={() => setAt(i)}
                  onBlur={() => setAt(null)}
                  className="flex min-w-0 flex-1 items-end justify-center px-px outline-none hover:bg-muted focus-visible:bg-muted"
                >
                  <span className="w-full max-w-6 rounded-t bg-primary" style={{ height: `${(d.questions / top) * 100}%` }} />
                </li>
              ))}
            </ul>
          </div>
          <div aria-hidden className="mt-2 flex justify-between">
            <span>{longDate(days[0].day)}</span>
            <span>Today</span>
          </div>
        </div>
      </div>
    </figure>
  );
}
