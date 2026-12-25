"use client";

import { AnimatePresence, motion } from "motion/react";
import type { Source } from "@/lib/api";
import { closestSentence, niceTitle, paragraphs, place } from "@/lib/text";

/** One passage in full, with the sentence closest to the answer marked. */
export function Evidence({ source, claim }: { source: Source; claim: string }) {
  const paras = paragraphs(source.text);
  const match = claim ? closestSentence(paras, claim) : null;
  return (
    <AnimatePresence mode="wait" initial={false}>
      <motion.article
        key={source.chunk_id}
        aria-label={`Source ${source.n}`}
        initial={{ opacity: 0, x: 16 }}
        animate={{ opacity: 1, x: 0 }}
        exit={{ opacity: 0, transition: { duration: 0.12 } }}
        className="rounded-2xl border bg-card p-7"
      >
        <h2 className="font-heading text-xl leading-snug text-balance [overflow-wrap:anywhere]">
          {niceTitle(source.title)}
        </h2>
        <p className="mt-1.5 text-sm text-muted-foreground">{place(source)}</p>
        <div className="mt-6 space-y-4 text-[0.95rem] leading-7 [overflow-wrap:anywhere]">
          {paras.map((p, i) => {
            const at = match ? p.indexOf(match) : -1;
            if (at < 0) return <p key={i}>{p}</p>;
            return (
              <p key={i}>
                {p.slice(0, at)}
                <mark className="rounded-sm bg-highlight box-decoration-clone px-0.5 text-foreground">{match}</mark>
                {p.slice(at + match!.length)}
              </p>
            );
          })}
        </div>
        {match && (
          <p className="mt-6 border-t pt-4 text-xs text-muted-foreground">
            Marked: the sentence closest to the answer. Check it says what the answer says.
          </p>
        )}
      </motion.article>
    </AnimatePresence>
  );
}
