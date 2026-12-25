"""Dates and policy checks. Plain arithmetic: no LLM anywhere in this file."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from pathlib import Path

import yaml

PROBLEM, CHECK, OK, MISSING = "problem", "check", "ok", "missing"
_LIMITS = ("max_price_increase_percent", "min_notice_days", "max_notice_days",
           "review_days_before_renewal", "send_notice_business_days_early")


class PolicyError(ValueError):
    """The renewal policy file is missing or does not have the expected shape."""


def load_policy(path: Path) -> dict:
    if not path.exists():
        raise PolicyError(f"Renewal policy file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise PolicyError(f"{path}: not valid YAML ({e})") from e
    if not isinstance(data, dict) or not isinstance(data.get("sources"), dict):
        raise PolicyError(f"{path}: expected limits and a 'sources:' section")
    for key in _LIMITS:
        if isinstance(data.get(key), bool) or not isinstance(data.get(key), (int, float)):
            raise PolicyError(f"{path}: '{key}' must be a number")
    for key in (*_LIMITS, "missed_notice"):
        if not isinstance(data["sources"].get(key), str):
            raise PolicyError(f"{path}: 'sources' needs an entry for '{key}'")
    return data


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def shift(d: date, duration: dict, sign: int = 1) -> date:
    """`d` plus (or minus) a duration such as {"n": 90, "unit": "day"}."""
    n, unit = duration["n"] * sign, duration["unit"]
    if unit == "business day":
        return business_days(d, n)
    if unit in ("day", "week"):
        return d + timedelta(days=n * (7 if unit == "week" else 1))
    return add_months(d, n * (12 if unit == "year" else 1))


def business_days(d: date, n: int) -> date:
    """Move n working days, Monday to Friday. Public holidays are not known."""
    step = 1 if n > 0 else -1
    while n:
        d += timedelta(days=step)
        if d.weekday() < 5:
            n -= step
    return d


def nice(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def words(value) -> str:
    """A fact's value as a person would write it."""
    if value is True:
        return "Yes"
    if isinstance(value, dict):
        return f"{value['n']} {value['unit']}{'' if value['n'] == 1 else 's'}"
    if isinstance(value, float):
        return f"{value:g}%"
    return nice(date.fromisoformat(value))


def assess(facts: dict, policy: dict, today: date) -> dict:
    """Turn proven facts into dates and findings. Missing facts are said, not guessed."""
    get = lambda k: (facts.get(k) or {}).get("value")  # noqa: E731
    start = get("start_date") and date.fromisoformat(get("start_date"))
    end = get("term_end") and date.fromisoformat(get("term_end"))
    renews, notice = get("auto_renews"), get("notice")
    findings: list[dict] = []
    say = lambda level, text, source="": findings.append(  # noqa: E731
        {"level": level, "text": text, "source": source})
    out: dict = {"term_end": None, "deadline": None, "next_deadline": None}

    by_length = None
    if start and get("initial_term"):
        by_length = shift(start, get("initial_term")) - timedelta(days=1)
    if end and by_length and abs((end - by_length).days) > 1:
        say(CHECK, f"The contract contradicts itself: {words(get('initial_term'))} from "
                   f"{nice(start)} ends on {nice(by_length)}, but it says {nice(end)}. Ask Legal.")
    if not end and by_length:
        end = by_length
        say(CHECK, f"No end date is stated. {nice(end)} is worked out from the start date "
                   "and the length of the first term.")

    if end and end < today:
        if renews and get("renewal_term"):
            first, i = end, 0
            while end < today:      # always from the first end, so 31 Jan stays 31 Jan
                i += 1
                end = shift(first, {**get("renewal_term"), "n": get("renewal_term")["n"] * i})
            say(CHECK, f"The first term ended on {nice(first)}. If nobody stopped it, it has "
                       f"renewed and now runs to {nice(end)}.")
        else:
            say(CHECK, f"The term ended on {nice(end)}, and no automatic renewal was proved. "
                       "Check whether the contract is still running.")

    if end:
        out["term_end"] = end.isoformat()
    if end and end >= today and renews and notice:
        deadline = shift(end, notice, -1)
        out["deadline"] = deadline.isoformat()
        early = policy["send_notice_business_days_early"]
        if deadline < today:
            say(PROBLEM, f"The notice deadline has passed. It was {nice(deadline)}. Unless notice "
                         f"was already given, this renews after {nice(end)}, and the missed "
                         "deadline must be reported.", policy["sources"]["missed_notice"])
            if get("renewal_term"):
                out["next_deadline"] = shift(shift(end, get("renewal_term")), notice, -1).isoformat()
        else:
            send = business_days(deadline, -early)
            say(PROBLEM if send < today else CHECK,
                f"To stop the renewal, notice must be given by {nice(deadline)}. Policy asks "
                f"for it to be sent by {nice(send)}.",
                policy["sources"]["send_notice_business_days_early"])
            out["next_deadline"] = deadline.isoformat()
        review = end - timedelta(days=policy["review_days_before_renewal"])
        if deadline >= today and review < today:
            say(CHECK, f"The policy review was due by {nice(review)}.",
                policy["sources"]["review_days_before_renewal"])

    if get("price_cap") is not None:
        limit = policy["max_price_increase_percent"]
        src = policy["sources"]["max_price_increase_percent"]
        if get("price_cap") > limit:
            say(PROBLEM, f"Prices may rise by up to {get('price_cap'):g}% a year. Policy allows "
                         f"{limit:g}%, so this needs written CFO approval.", src)
        else:
            say(OK, f"The {get('price_cap'):g}% price limit is within policy ({limit:g}%).", src)

    if renews and notice and notice["unit"] != "business day":
        anchor = end or today
        days = (anchor - shift(anchor, notice, -1)).days
        low, high = policy["min_notice_days"], policy["max_notice_days"]
        src = policy["sources"]["min_notice_days"]
        if low <= days <= high:
            say(OK, f"The notice period is within policy ({low} to {high} days).", src)
        else:
            say(PROBLEM, f"The notice period is {words(notice)}. Policy requires {low} to "
                         f"{high} days.", src)

    order = {PROBLEM: 0, CHECK: 1, OK: 2}
    findings.sort(key=lambda f: order[f["level"]])
    return {**out, "findings": findings}
