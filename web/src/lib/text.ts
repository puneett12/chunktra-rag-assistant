import type { FactValue, Step } from "@/lib/api";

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

const words = (title: string) =>
  title
    .split(/\s+/)
    .map((w, i) => {
      if (w === "saas") return "SaaS";
      if (UPPER.has(w)) return w.toUpperCase();
      return i > 0 && SMALL.has(w) ? w : w.charAt(0).toUpperCase() + w.slice(1);
    })
    .join(" ");

// The real contracts are named after their stock exchange filing:
// "NlsPharmaceuticsLtd 20200228 F 1 EX 10.14 12029046 EX 10.14 Development Agreement"
const FILING = /^(.+?) (\d{8}) .* ((?:[A-Z][a-z]+ )+Agreement\S*)$/;
const OLD_FILING = /^(.+?) (\d\d) (\d\d) (\d{4}) EX \S+(?: AGREE)?\s+(.+)$/;
const company = (s: string) => s.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/,(?=\S)/, ", ");
const calm = (s: string) =>
  s === s.toUpperCase() ? s.toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase()) : s;

/** A file name as a person would write it. Names it does not recognise keep their words. */
export function niceTitle(title: string): string {
  const t = title.replace(/_/g, " ").trim();
  const now = t.match(FILING);
  if (now) return `${company(now[1])}: ${now[3]}`;
  const old = t.match(OLD_FILING);
  if (old) return `${company(old[1])}: ${calm(old[5].replace(/\s+/g, " "))}`;
  return words(t);
}

const MONTHS = "January February March April May June July August September October November December".split(" ");

/** "2027-02-14" -> "14 February 2027". By hand: Date would shift it in some time zones. */
export function longDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return MONTHS[m - 1] ? `${d} ${MONTHS[m - 1]} ${y}` : iso;
}

/** When a contract was filed, if its name says so. */
export function filed(title: string): string | null {
  const now = title.match(/ (\d{4})(\d\d)(\d\d) /);
  if (now) return longDate(`${now[1]}-${now[2]}-${now[3]}`);
  const old = title.match(/ (\d\d) (\d\d) (\d{4}) EX /);
  return old ? longDate(`${old[3]}-${old[1]}-${old[2]}`) : null;
}

/** The facts a renewal review looks for, in the order to show them. */
export const FACT_LABELS: Record<string, string> = {
  start_date: "Start date",
  term_end: "Term ends",
  initial_term: "First term",
  auto_renews: "Renews automatically",
  renewal_term: "Each renewal lasts",
  notice: "Notice to stop renewal",
  price_cap: "Price increase limit",
};

export function factValue(value: FactValue): string {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return `${value}%`;
  if (typeof value === "string") return longDate(value);
  return `${value.n} ${value.unit}${value.n === 1 ? "" : "s"}`;
}

/** One step of the agent in a sentence. */
export function stepText(step: Step, titleOf: (id: string) => string): string {
  const args = typeof step.args === "object" && step.args ? step.args : {};
  const arg = (k: string) => (args[k] ? String(args[k]) : "");
  const where = arg("document_id") ? ` in ${titleOf(arg("document_id"))}` : "";
  const did =
    step.tool === "search_documents"
      ? `Searched for “${arg("query")}”${where}`
      : step.tool === "read_section"
        ? `Read section ${arg("section")}${where}`
        : step.tool === "list_documents"
          ? `Looked for documents named “${arg("name_contains")}”`
          : step.tool.replace(/_/g, " ");
  return step.by === "checklist" ? `${did} (backup checklist)` : did;
}
