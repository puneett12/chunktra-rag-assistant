"""Facts need proof, and dates and policy are worked out by plain code."""

from datetime import date
from pathlib import Path

import pytest

from app.agent.assess import (PolicyError, add_months, assess, business_days, load_policy,
                              shift, words)
from app.agent.facts import BY_KEY, clause_of, dates_in, durations_in, percents_in, verify
from app.config import settings

RENEWAL = ("12.3 Renewal. This Agreement shall automatically renew for successive one-year terms "
           "unless either party gives ninety (90) days\nwritten notice prior to the end of the "
           "then-current term. Notice under this Section 12.3 is effective upon receipt.\n\n"
           "12.4 Convenience. Customer may terminate upon one hundred eighty (180) days written notice.")
TODAY = date(2026, 12, 24)
POLICY = load_policy(settings.renewal_policy_path)


def _verify(key, quote, claimed, text=RENEWAL):
    return verify(BY_KEY[key], quote, claimed, [{"doc_id": "d", "section": "s", "text": text}])


def _facts(**values):
    return {k: {"value": v} for k, v in values.items()}


ABC = dict(start_date="2024-03-04", term_end="2027-02-14", initial_term={"n": 3, "unit": "year"},
           auto_renews=True, renewal_term={"n": 1, "unit": "year"}, notice={"n": 90, "unit": "day"},
           price_cap=4.0)


# --- reading values ----------------------------------------------------------

def test_values_are_read_from_contract_wording():
    assert dates_in("on 4 March 2024, March 5th, 2025 and the 6th day of April, 2026") == [
        date(2024, 3, 4), date(2026, 4, 6), date(2025, 3, 5)]
    assert dates_in("31 February 2025") == []
    assert durations_in("three (3) years, ninety days, 5 business days, one-year") == [
        {"n": 3, "unit": "year"}, {"n": 90, "unit": "day"}, {"n": 5, "unit": "business day"},
        {"n": 1, "unit": "year"}]
    assert percents_in("four percent (4%) or 7.5 per cent") == [4.0, 7.5]


# --- evidence ----------------------------------------------------------------

def test_a_quote_must_be_in_a_passage_that_was_read():
    good = _verify("notice", "gives ninety (90) days written notice prior to the end", "90 days")
    assert good["value"] == {"n": 90, "unit": "day"}
    assert _verify("notice", "gives sixty (60) days written notice prior to the end", "60 days") is None
    assert _verify("notice", "days", "90 days") is None      # too short to prove anything


def test_early_termination_notice_is_not_renewal_notice():
    assert _verify("notice", "upon one hundred eighty (180) days written notice", "180 days") is None


def test_the_value_comes_from_the_text_not_from_the_llm():
    assert _verify("notice", "gives ninety (90) days written notice prior to the end",
                   "120 days")["value"] == {"n": 90, "unit": "day"}
    two = "The fee shall increase by 3% or, for storage, increase by 5% each year."
    assert _verify("price_cap", "shall increase by 3% or, for storage, increase by 5%", "9%", two) is None
    assert _verify("price_cap", "shall increase by 3% or, for storage, increase by 5%", "5%", two)["value"] == 5


def test_a_quote_one_sentence_off_is_repaired_only_by_the_same_value():
    off = "Notice under this Section 12.3 is effective upon receipt"
    fact = _verify("notice", off, "90 days")
    assert fact["value"] == {"n": 90, "unit": "day"} and "ninety (90) days" in fact["quote"]
    assert _verify("notice", off, "180 days") is None


def test_a_price_sentence_does_not_prove_the_renewal_length():
    price = ("Annual fees shall increase upon each renewal term by the lesser of the increase in "
             "CPI over the preceding twelve months or 4%.")
    assert _verify("renewal_term", "increase in CPI over the preceding twelve months", "12 months", price) is None
    assert _verify("renewal_term", "successive one-year terms", "one year")["value"] == {"n": 1, "unit": "year"}


def test_yes_needs_a_renewal_sentence_and_the_word_yes():
    quote = "shall automatically renew for successive one-year terms"
    assert _verify("auto_renews", quote, "Yes")["value"] is True
    assert _verify("auto_renews", quote, "No") is None
    assert _verify("auto_renews", "Customer may terminate upon one hundred", "Yes") is None


def test_the_clause_number_comes_from_the_whole_document():
    text = RENEWAL.replace("\n", " ")
    assert clause_of("Notice under this Section 12.3 is effective upon receipt.", text) == "12.3"
    assert clause_of("Customer may terminate upon one hundred eighty (180) days written notice.", text) == "12.4"
    assert clause_of("then see it", "5.1 Fees. As Section 9.9 Says, then see it") == "5.1"
    assert clause_of("not in there", text) == ""


# --- dates -------------------------------------------------------------------

def test_date_arithmetic():
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2027, 1, 31), 2) == date(2027, 3, 31)
    assert shift(date(2027, 2, 14), {"n": 90, "unit": "day"}, -1) == date(2026, 11, 16)
    assert shift(date(2027, 2, 14), {"n": 2, "unit": "week"}) == date(2027, 2, 28)
    assert shift(date(2024, 2, 29), {"n": 1, "unit": "year"}) == date(2025, 2, 28)
    assert business_days(date(2026, 11, 16), -5) == date(2026, 11, 9)
    assert business_days(date(2026, 12, 25), 1) == date(2026, 12, 28)


def test_the_abc_review_matches_the_answer_worked_out_by_hand():
    r = assess(_facts(**ABC), POLICY, TODAY)
    assert (r["term_end"], r["deadline"], r["next_deadline"]) == ("2027-02-14", "2026-11-16", "2027-11-16")
    levels = [(f["level"], f["source"][-3:]) for f in r["findings"]]
    assert levels == [("problem", "5.4"), ("problem", "4.2"), ("check", ""), ("ok", "4.3")]
    text = " ".join(f["text"] for f in r["findings"])
    assert "16 November 2026" in text and "3 March 2027" in text and "CFO" in text


def test_an_open_deadline_asks_for_notice_early():
    r = assess(_facts(**ABC), POLICY, date(2026, 10, 1))
    assert r["next_deadline"] == r["deadline"] == "2026-11-16"
    first = next(f for f in r["findings"] if "To stop" in f["text"])
    assert first["level"] == "check" and "9 November 2026" in first["text"]
    assert not any("review was due" in f["text"] for f in r["findings"])     # due 17 October
    late = assess(_facts(**ABC), POLICY, date(2026, 11, 12))["findings"]
    assert next(f for f in late if "To stop" in f["text"])["level"] == "problem"
    assert any("17 October 2026" in f["text"] for f in late)


def test_a_deadline_today_has_not_passed():
    r = assess(_facts(**ABC), POLICY, date(2026, 11, 16))
    assert not any("has passed" in f["text"] for f in r["findings"])


def test_an_ended_contract_rolls_forward_only_if_it_renews():
    r = assess(_facts(**ABC), POLICY, date(2028, 6, 1))
    assert r["term_end"] == "2029-02-14" and r["deadline"] == "2028-11-16"
    del (gone := dict(ABC))["auto_renews"]
    r = assess(_facts(**gone), POLICY, date(2028, 6, 1))
    assert r["deadline"] is None and any("no automatic renewal" in f["text"] for f in r["findings"])


def test_missing_facts_give_no_deadline_rather_than_a_guess():
    for key in ("notice", "auto_renews"):
        some = {k: v for k, v in ABC.items() if k != key}
        r = assess(_facts(**some), POLICY, TODAY)
        assert r["deadline"] is None and r["next_deadline"] is None
    assert assess({}, POLICY, TODAY)["findings"] == []


def test_a_missing_end_date_is_worked_out_and_says_so():
    some = {k: v for k, v in ABC.items() if k != "term_end"}
    r = assess(_facts(**some), POLICY, TODAY)
    assert r["term_end"] == "2027-03-03"
    assert any("No end date is stated" in f["text"] for f in r["findings"])


def test_policy_limits():
    level = lambda **kw: assess(_facts(**{**ABC, **kw}), POLICY, TODAY)["findings"]  # noqa: E731
    assert any(f["level"] == "ok" and "3%" in f["text"] for f in level(price_cap=3.0))
    for n, ok in [(30, False), (60, True), (180, True), (181, False)]:
        f = next(f for f in level(notice={"n": n, "unit": "day"}) if "notice period" in f["text"])
        assert (f["level"] == "ok") is ok


def test_the_policy_file_matches_the_policy_document():
    text = Path("data/samples/meridian-procurement-policy-2026.txt").read_text().lower()
    text = " ".join(text.split())
    for key, unit in [("max_price_increase_percent", "3%"), ("min_notice_days", "sixty (60)"),
                      ("max_notice_days", "one hundred eighty (180)"),
                      ("review_days_before_renewal", "one hundred twenty (120)"),
                      ("send_notice_business_days_early", "five (5) business days")]:
        assert unit in text and str(POLICY[key]) in unit


@pytest.mark.parametrize("content", [None, "{", "a: 1", "sources: {}",
                                     "max_price_increase_percent: many\nsources: {a: b}"])
def test_a_broken_policy_file_is_an_error(tmp_path, content):
    path = tmp_path / "p.yaml"
    if content is not None:
        path.write_text(content)
    with pytest.raises(PolicyError):
        load_policy(path)


def test_values_read_like_a_person_wrote_them():
    assert [words(v) for v in (True, {"n": 1, "unit": "year"}, {"n": 90, "unit": "day"}, 4.0,
                               "2027-02-14")] == ["Yes", "1 year", "90 days", "4%", "14 February 2027"]
