"""The facts a renewal review needs, and the proof each one must have.

The LLM points at a quote. Python decides whether to believe it:
  1. the quote is word for word in a passage the agent actually read,
  2. the sentence is about the right thing (a notice period that stops a
     RENEWAL, not one that ends the contract early),
  3. the value is read out of the quote by code, not taken from the LLM.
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
    about: str       # the sentence holding the quote must match this
    query: str       # what the checklist searches for if the agent found nothing
    amendable: bool = True


FACTS = [
    Fact("start_date", "Start date", "On what calendar date did the agreement start?", "date",
         r"effective|dated|as of|commenc|order date|entered into|made (on|this)",
         "effective date, commencement date of the agreement", amendable=False),
    Fact("term_end", "Term ends", "On what calendar date does the current or initial term end?",
         "date", r"expir|\bends?\b|ending|until|through|terminat",
         "initial term expires on, term of agreement end date"),
    Fact("initial_term", "First term", "How long is the initial term?", "duration",
         r"\bterm\b|period|continue", "initial term, duration of the agreement", amendable=False),
    Fact("auto_renews", "Renews automatically", "Does the agreement renew automatically "
         "unless a party gives notice?", "yes",
         r"(automatic\w*|successive|unless)[\s\S]*(renew|extend)|(renew|extend)[\s\S]*(automatic|successive|unless)",
         "automatically renew for successive terms unless notice"),
    Fact("renewal_term", "Each renewal lasts", "How long is each renewal term?", "duration",
         r"successive|(renew|extend)\w*( \w+)? for|renewal (term|period)s? (of|shall be|is)",
         "renewal term, successive periods"),
    Fact("notice", "Notice to stop renewal", "How much notice must a party give to stop the "
         "agreement from renewing?", "duration",
         r"(notice|notif)[\s\S]*(renew|end of|expir)|(renew|extend)[\s\S]*(notice|notif)",
         "written notice of non-renewal before the end of the term"),
    Fact("price_cap", "Price increase limit", "What is the maximum percentage by which fees may "
         "increase at renewal?", "percent", r"increas|escalat",
         "annual fees increase upon renewal, maximum percent"),
]
BY_KEY = {f.key: f for f in FACTS}


# --- reading values out of text ----------------------------------------------

def dates_in(text: str) -> list[date]:
    names = "|".join(MONTHS)
    found = []
    for d, m, y in re.findall(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: day of)?,? ({names}),? (\d{{4}})\b",
                              text, re.I):
        found.append((y, MONTHS[m.lower()], d))
    for m, d, y in re.findall(rf"\b({names}) (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", text, re.I):
        found.append((y, MONTHS[m.lower()], d))
    out = []
    for y, m, d in found:
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass    # 31 February: not a date
    return out


def durations_in(text: str) -> list[dict]:
    """[{"n": 90, "unit": "day"}, ...] from "ninety (90) days" or "one-year"."""
    out = []
    pattern = (rf"(?:\b(\d+)\)?|\b({'|'.join(_WORDS)}))[\s-]+"
               r"(?:calendar |consecutive )?(business )?(day|week|month|year)s?\b")
    for digits, word, business, unit in re.findall(pattern, text, re.I):
        n = int(digits) if digits else _WORDS[word.lower()]
        out.append({"n": n, "unit": ("business " if business else "") + unit.lower()})
    return out


def percents_in(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\)?\s*(?:%|per ?cent)", text, re.I)]


# --- checking what the LLM claims --------------------------------------------

_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\u00a0": " "})


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_FOLD)).strip()


def _sentence(text: str, start: int, end: int) -> str:
    """Widen a quote to the whole sentence it came from."""
    stops = [m.end() for m in re.finditer(r"[.;:]\s", text)]
    left = max((s for s in stops if s <= start), default=0)
    right = min((s for s in stops if s >= end), default=len(text))
    return text[left:right].strip()


def verify(fact: Fact, quote: str, claimed: str, passages: list[dict]) -> dict | None:
    """The fact with its evidence, or None if it cannot be proved.

    The LLM often quotes the sentence next to the right one. Then the rest of
    the same passage may prove its answer, but only word for word: the right
    kind of sentence, holding exactly the value the LLM gave.
    """
    needle = flat(quote).strip(' ."')
    if len(needle) < 12:
        return None
    for p in passages:
        text = flat(p["text"])
        at = text.lower().find(needle.lower())
        if at < 0:
            continue
        sentence = _sentence(text, at, at + len(needle))
        value = None
        if re.search(fact.about, sentence, re.I):
            value = _value(fact.kind, sentence, needle, claimed)
        elif fact.kind != "yes":
            for other in re.split(r"(?<=[.;:])\s", text):
                if re.search(fact.about, other, re.I):
                    match = [v for v in _READ[fact.kind](claimed) if v in _READ[fact.kind](other)]
                    if match:
                        sentence, value = other, _plain(match[0])
                        break
        if value is not None:
            return {"value": value, "quote": sentence, "doc_id": p["doc_id"],
                    "section": p["section"]}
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


_READ = {"date": dates_in, "duration": durations_in, "percent": percents_in}


def _plain(value):
    return value.isoformat() if isinstance(value, date) else value


def _value(kind: str, sentence: str, quote: str, claimed: str):
    if kind == "yes":
        return True if claimed.strip().lower().startswith("yes") else None
    read = _READ[kind]
    # the quote itself first; the LLM may have trimmed it, so then the sentence
    for source in (quote, sentence):
        options = read(source)
        wanted = [v for v in read(claimed) if v in options]
        unique = [v for i, v in enumerate(options) if v not in options[:i]]
        if wanted or len(unique) == 1:
            return _plain(wanted[0] if wanted else unique[0])
    return None    # several candidates and the LLM's answer is none of them
