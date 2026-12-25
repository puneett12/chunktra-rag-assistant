"""The facts a renewal review needs, and the proof each one must have.

The LLM points at a quote. Python decides whether to believe it:
  1. the quote is word for word in a passage the agent actually read,
  2. one single sentence there is about the right thing (a notice period that
     stops a RENEWAL, not one that ends the contract early or cures a breach),
  3. code reads the value out of that sentence, and the LLM named the same one.
Anything that fails is "not found". A gap is safer than a wrong date.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], 1)}
_WORDS = {w: i for i, w in enumerate(
    ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
     "eleven", "twelve"], 1)} | {"eighteen": 18, "thirty": 30, "sixty": 60, "ninety": 90}


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    question: str
    kind: str        # date, duration, percent or yes
    about: str       # the sentence holding the value must match this
    query: str       # what the checklist searches for if the agent found nothing
    never: str = r"(?!)"    # and must not match this (the default matches nothing)
    amendable: bool = True


_START = r"effective|dated|as of|commenc|order date|entered into|\bmade\b|begin|start"
_END = r"expir|\bend(s|ing)?\b|until|through|terminat"

FACTS = [
    Fact("start_date", "Start date", "On what calendar date did the agreement start?", "date",
         _START, "effective date, commencement date of the agreement",
         never=r"(additional|renewal|extended|extension) (term|period) (shall|will)", amendable=False),
    Fact("term_end", "Term ends", "On what calendar date does the current or initial term end?",
         "date", _END, "initial term expires on, term of agreement end date",
         never=r"(additional|renewal|extended|extension) (term|period) (shall|will)"),
    Fact("initial_term", "First term", "How long is the initial term?", "term",
         r"\bterm\b|continue|remain|for a period of|expires|effective until",
         "initial term, duration of the agreement",
         # duties that outlive the contract have lengths of their own
         never=r"\bcure\b|remedy|(months?|years?) (thereafter|(after|following) (the )?"
               r"(expiration|termination))", amendable=False),
    # an option to extend, or a renewal that depends on sales, is not automatic
    Fact("auto_renews", "Renews automatically", "Does the agreement renew automatically "
         "unless a party gives notice?", "yes",
         r"(?=[\s\S]*(automatic|successive))(?=[\s\S]*(renew|extend))"
         r"(?=[\s\S]*(unless|until|fails? to|notice|notif))",
         "automatically renew for successive terms unless notice",
         never=r"\boption\b|mutual(ly)? (agree|consent)|not (automatically )?(renew|extend)"),
    Fact("renewal_term", "Each renewal lasts", "How long is each renewal term?", "term",
         r"(renew|extend|additional|successive)[\s\S]*\b(for|terms?|periods?)\b",
         "renewal term, successive periods", never=r"increas|\bfees?\b|\bprice"),
    Fact("notice", "Notice to stop renewal", "How much notice must a party give to stop the "
         "agreement from renewing?", "duration",
         r"(notice|notif)[\s\S]*(renew|end of|expir)|(renew|extend)[\s\S]*(notice|notif)",
         "written notice of non-renewal before the end of the term",
         never=r"\boption\b|exercise|\bcure\b|remedy|default|breach|increas"),
    Fact("price_cap", "Price increase limit", "What is the maximum percentage by which fees may "
         "increase at renewal?", "percent", r"increas|escalat",
         "annual fees increase upon renewal, maximum percent"),
]
BY_KEY = {f.key: f for f in FACTS}


# --- reading values out of text ----------------------------------------------

def _dates_at(text: str) -> list[tuple[int, date]]:
    """(position, date) of every calendar date."""
    names = "|".join(MONTHS)
    found = [(m.start(), m[3], m[2], m[1]) for m in re.finditer(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: day of)?,? ({names}),? (\d{{4}})\b", text, re.I)]
    found += [(m.start(), m[3], m[1], m[2]) for m in re.finditer(
        rf"\b({names}) (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", text, re.I)]
    out = []
    for at, y, m, d in found:
        try:
            out.append((at, date(int(y), MONTHS[m.lower()], int(d))))
        except ValueError:
            pass    # 31 February: not a date
    return out


def dates_in(text: str) -> list[date]:
    return [d for _, d in _dates_at(text)]


def _dates_for(key: str, text: str) -> list[date]:
    """Only the dates that start (or end) something.

    "shall commence on X and shall expire on Y": the nearest such word before a
    date says which it is. With none before it, look just after: "X (the
    "Effective Date")".
    """
    mine, other = (_START, _END) if key == "start_date" else (_END, _START)
    out = []
    for at, d in _dates_at(text):
        last = lambda p: max((m.end() for m in re.finditer(p, text[:at], re.I)), default=-1)  # noqa: E731
        a, b = last(mine), last(other)
        if a > b or (a == b == -1 and re.search(mine, text[at:at + 50], re.I)):
            out.append(d)
    return out


def durations_in(text: str) -> list[dict]:
    """[{"n": 90, "unit": "day"}, ...] from "ninety (90) days" or "one-year"."""
    out = []
    pattern = (rf"(?:\b(\d+)\)?|\b({'|'.join(_WORDS)}))[\s-]+"
               r"(?:calendar |consecutive )?(business )?(day|week|month|year)s?\b")
    for digits, word, business, unit in re.findall(pattern, text, re.I):
        n = int(digits) if digits else _WORDS[word.lower()]
        out.append({"n": n, "unit": ("business " if business else "") + unit.lower()})
    # "for an additional year"
    out += [{"n": 1, "unit": u.lower()} for u in re.findall(r"\ban? additional (month|year)\b", text, re.I)]
    return out


def percents_in(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\)?\s*(?:%|per ?cent)", text, re.I)]


# --- checking what the LLM claims --------------------------------------------

_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\u00a0": " "})


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_FOLD)).strip()


def verify(fact: Fact, quote: str, claimed: str, passages: list[dict]) -> dict | None:
    """The fact with its evidence, or None if it cannot be proved.

    The LLM often quotes the sentence next to the right one, so the sentences of
    the quote are tried first and then the rest of that passage. Every one has
    to pass the same test on its own: two half-right sentences prove nothing.
    """
    needle = flat(quote).strip(' ."')
    if len(needle) < 12:
        return None
    for p in passages:
        text = flat(p["text"])
        at = text.lower().find(needle.lower())
        if at < 0:
            continue
        near, far, pos = [], [], 0
        for sentence in re.split(r"(?<=[.;])\s", text):
            end = pos + len(sentence)
            (near if pos < at + len(needle) and end > at else far).append(sentence)
            pos = end + 1
        for sentence in near + far:
            value = _value(fact, sentence, claimed, sure=sentence in near)
            if value is not None:
                return {"value": value, "quote": sentence, "doc_id": p["doc_id"],
                        "section": p["section"]}
    return None


def _value(fact: Fact, sentence: str, claimed: str, sure: bool = True):
    """The value this one sentence proves, if it is the one the LLM named."""
    if not re.search(fact.about, sentence, re.I) or re.search(fact.never, sentence, re.I):
        return None
    if fact.kind == "yes":
        return True if claimed.strip().lower().startswith("yes") else None
    read = {"date": dates_in, "percent": percents_in}.get(fact.kind, durations_in)
    options = _dates_for(fact.key, sentence) if fact.kind == "date" else read(sentence)
    if fact.kind == "term":     # a contract's term is months or years; days are something else
        options = [v for v in options if v["unit"] in ("month", "year")]
    said = [_same(v) for v in read(claimed)]
    for v in options:
        if _same(v) in said:
            return _plain(v)
    # the LLM named no value we can read: accept the only one in its own quote
    if sure and not said and len({str(_same(v)) for v in options}) == 1:
        return _plain(options[0])
    return None


def renews_by_itself(facts: dict[str, dict]) -> dict | None:
    """Proof of automatic renewal inside a sentence already proved for another fact."""
    for key in ("notice", "renewal_term"):
        if key in facts and _value(BY_KEY["auto_renews"], facts[key]["quote"], "yes"):
            return {**facts[key], "value": True}
    return None


def clause_of(sentence: str, document: str) -> str:
    """The number of the clause a sentence is in, e.g. "12.3", or "".

    A passage can start in the middle of a clause, so its own section label may
    name the next one. The whole document settles it.
    """
    text = flat(document)
    at = text.find(sentence)
    # "Section 12.3 ..." in running text is a mention, not the start of a clause
    numbers = re.findall(r'(?:^|(?<!ection)[\s"])(\d{1,2}(?:\.\d{1,2})+)\.? (?=[A-Z])',
                         text[:at + 12]) if at >= 0 else []
    return numbers[-1] if numbers else ""


def _same(value):
    """12 months and 1 year are the same length."""
    if isinstance(value, dict) and value["unit"] == "year":
        return {"n": value["n"] * 12, "unit": "month"}
    return value


def _plain(value):
    return value.isoformat() if isinstance(value, date) else value
