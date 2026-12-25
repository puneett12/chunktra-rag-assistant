import { describe, expect, it } from "vitest";
import { closestSentence, factValue, filed, longDate, niceTitle, paragraphs, parseAnswer, place, stepText } from "@/lib/text";

const cites = (a: string, n = 5) => parseAnswer(a, n).filter((p) => p.kind === "cite");
const shown = (a: string, n = 5) => parseAnswer(a, n).map((p) => (p.kind === "text" ? p.text : `<${p.n}>`)).join("");

describe("parseAnswer", () => {
  it("turns citations into markers and keeps every other character", () => {
    expect(shown("Ninety days [2]. Then it ends [1, 3].")).toBe("Ninety days <2>. Then it ends <1><3>.");
  });
  it("leaves a number with no source behind it as text", () => {
    expect(shown("Ninety days [6], or [0].", 5)).toBe("Ninety days [6], or [0].");
  });
  it("gives each citation the sentence it supports", () => {
    expect(cites("Fees rise by 7% [2]. Notice is 90 days [1].").map((c) => c.claim)).toEqual([
      "Fees rise by 7% .",
      "Notice is 90 days .",
    ]);
  });
  it("gives a citation standing alone the sentence before it", () => {
    expect(cites("Fees rise by 7%. [2]")[0].claim).toBe("Fees rise by 7%.");
  });
});

describe("closestSentence", () => {
  const paras = [
    "Either party may terminate on 180 days written notice.",
    "The term renews unless either party gives ninety (90) days written notice of non-renewal. Fees are due monthly.",
  ];
  it("finds the sentence that says the same thing", () => {
    expect(closestSentence(paras, "Renews unless a party gives ninety (90) days written notice of non-renewal.")).toBe(
      "The term renews unless either party gives ninety (90) days written notice of non-renewal.",
    );
  });
  it("marks nothing when no sentence is close", () => {
    expect(closestSentence(paras, "Written notice goes by courier to the Delaware office.")).toBeNull();
  });
});

it("joins fixed-width lines but keeps paragraphs", () => {
  expect(paragraphs("one\ntwo\n\nthree\n")).toEqual(["one two", "three"]);
});

it("names the section only when there is one", () => {
  expect(place({ page: 3, section: "12.3 Renewal" })).toBe("Page 3 · near 12.3 Renewal");
  expect(place({ page: 1, section: "(preamble)" })).toBe("Page 1");
});

it("tidies file-name titles", () => {
  expect(niceTitle("abc company msa amendment 2")).toBe("ABC Company MSA Amendment 2");
  expect(niceTitle("halcyon cloud saas terms")).toBe("Halcyon Cloud SaaS Terms");
});

it("reads filing names as company, contract and date", () => {
  const now = "NlsPharmaceuticsLtd 20200228 F 1 EX 10.14 12029046 EX 10.14 Development Agreement";
  expect([niceTitle(now), filed(now)]).toEqual(["Nls Pharmaceutics Ltd: Development Agreement", "28 February 2020"]);
  const old = "NETGEAR,INC 04 21 2003 EX 10.16  AMENDMENT #2 TO THE DISTRIBUTION AGREEMENT";
  expect([niceTitle(old), filed(old)]).toEqual(["NETGEAR, INC: Amendment #2 To The Distribution Agreement", "21 April 2003"]);
  expect(filed("abc company msa amendment 2")).toBeNull();
});

it("writes dates and values as a person would", () => {
  expect(longDate("2027-01-01")).toBe("1 January 2027");
  expect(["2027-02-14", { n: 1, unit: "year" }, { n: 90, unit: "day" }, true, 4].map((v) => factValue(v as never))).toEqual([
    "14 February 2027",
    "1 year",
    "90 days",
    "Yes",
    "4%",
  ]);
});

it("says which steps were the checklist's", () => {
  const args = { query: "end date", document_id: "a" };
  const titleOf = (id: string) => id.toUpperCase();
  expect(stepText({ by: "agent", tool: "search_documents", args }, titleOf)).toBe("Searched for “end date” in A");
  expect(stepText({ by: "checklist", tool: "search_documents", args }, titleOf)).toMatch(/checklist/);
});
