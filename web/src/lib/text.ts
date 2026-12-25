/** Turning answers and passages into what the page shows. Plain text in, plain data out. */

export type Piece = { kind: "text"; text: string } | { kind: "cite"; n: number; claim: string };

const CITE = /\[(\d+(?:\s*,\s*\d+)*)\]/g;
const bare = (s: string) => s.replace(CITE, " ").replace(/\s+/g, " ").trim();
const hasWords = (s: string) => /[a-z]{2}/i.test(bare(s));

/** The answer cut at its citations. Each one carries the sentence it supports. */
export function parseAnswer(answer: string, sources: number): Piece[] {
  const sentences = answer.split(/(?<=[.!?])\s+/);
  const claimAt = (i: number) => {
    if (hasWords(sentences[i])) return bare(sentences[i]);
    // "... per term. [2]" stands alone: it belongs to the sentence before it
    const near = sentences.slice(0, i).reverse().find(hasWords) ?? sentences.slice(i).find(hasWords);
    return near ? bare(near) : "";
  };
  const pieces: Piece[] = [];
  let last = 0;
  for (const m of answer.matchAll(CITE)) {
    const ns = m[1].split(",").map(Number);
    // a number with no source behind it stays as text: it proves nothing
    if (ns.some((n) => n < 1 || n > sources)) continue;
    if (m.index > last) pieces.push({ kind: "text", text: answer.slice(last, m.index) });
    let pos = 0;
    const i = sentences.findIndex((s) => {
      const start = answer.indexOf(s, pos);
      pos = start + s.length;
      return m.index >= start && m.index < pos;
    });
    const claim = claimAt(Math.max(i, 0));
    for (const n of ns) pieces.push({ kind: "cite", n, claim });
    last = m.index + m[0].length;
  }
  if (last < answer.length) pieces.push({ kind: "text", text: answer.slice(last) });
  return pieces;
}

/** Contract files break lines at a fixed width. Join those, keep real paragraphs. */
export const paragraphs = (text: string) =>
  text.split(/\n\s*\n/).map((p) => p.replace(/\s*\n\s*/g, " ").trim()).filter(Boolean);

/** "Page 3 · near 12.3 Renewal". The section is where the passage starts, so "near". */
export const place = (s: { page: number; section: string }) =>
  s.section && s.section !== "(preamble)" ? `Page ${s.page} · near ${s.section}` : `Page ${s.page}`;

const COMMON = new Set(
  ("the and for that this with from shall will are was were has have had not any all may its their " +
    "which such other than under upon into been being who whom per each either unless").split(" "),
);
const keywords = (s: string) =>
  new Set((s.toLowerCase().match(/[a-z]{3,}|\d+(?:[.,]\d+)*/g) ?? []).filter((w) => !COMMON.has(w)));

/** The sentence of a passage closest to a claim, or null if none is clearly close. */
export function closestSentence(paras: string[], claim: string): string | null {
  const want = keywords(claim);
  let best: string | null = null;
  let most = 0;
  for (const sentence of paras.flatMap((p) => p.split(/(?<=[a-z)%"”][.;])\s+/i))) {
    const shared = [...keywords(sentence)].filter((w) => want.has(w)).length;
    if (shared > most) [best, most] = [sentence, shared];
  }
  return most >= 3 && most >= want.size * 0.35 ? best : null;
}

const UPPER = new Set(["abc", "msa", "hr", "saas", "llc", "inc", "sla", "q1", "q2", "q3", "q4"]);
const SMALL = new Set(["of", "the", "and", "to", "for", "in", "on"]);

/** "abc company msa amendment 2" -> "ABC Company MSA Amendment 2". Mixed case is left alone. */
export const niceTitle = (title: string) =>
  title
    .replace(/_/g, " ")
    .split(/\s+/)
    .map((w, i) => {
      if (w === "saas") return "SaaS";
      if (UPPER.has(w)) return w.toUpperCase();
      return i > 0 && SMALL.has(w) ? w : w.charAt(0).toUpperCase() + w.slice(1);
    })
    .join(" ");
