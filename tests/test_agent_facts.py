"""Facts need proof, and dates and policy are worked out by plain code."""

from datetime import date
from pathlib import Path

import pytest

from app.agent.assess import (PolicyError, add_months, assess, business_days, load_policy,
                              shift, words)
from app.agent.facts import (BY_KEY, clause_of, dates_in, durations_in, percents_in,
                             renews_by_itself, verify)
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


def test_the_text_and_the_llm_must_name_the_same_value():
    quote = "gives ninety (90) days written notice prior to the end"
    assert _verify("notice", quote, "120 days") is None
    alone = "Either party may stop the renewal by ninety (90) days written notice."
    assert _verify("notice", alone, "as stated", alone)["value"] == {"n": 90, "unit": "day"}
    assert _verify("notice", quote, "as stated") is None        # one year or 90 days? unclear
    assert _verify("renewal_term", "successive one-year terms", "12 months")["value"] == {"n": 1, "unit": "year"}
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
    only = "12.4 Convenience. Customer may terminate upon one hundred eighty (180) days written notice."
    assert _verify("auto_renews", "Customer may terminate upon one hundred", "Yes", only) is None


def test_the_clause_number_comes_from_the_whole_document():
    text = RENEWAL.replace("\n", " ")
    assert clause_of("Notice under this Section 12.3 is effective upon receipt.", text) == "12.3"
    assert clause_of("Customer may terminate upon one hundred eighty (180) days written notice.", text) == "12.4"
    assert clause_of("then see it", "5.1 Fees. As Section 9.9 Says, then see it") == "5.1"
    assert clause_of("not in there", text) == ""


@pytest.mark.parametrize("key, claimed, text", [
    # each of these fooled the first version on a real contract
    ("notice", "90 days", "To exercise this option, the Company must notify the Vendor no later than "
                          "90 days prior to the expiration of the initial Term."),
    ("notice", "10 days", "You will have ten (10) days after written notice of such default to remedy it. "
                          "Section 9 applies following expiration of that period."),
    ("initial_term", "30 days", "Termination following expiration of the term. You will have thirty (30) "
                                "days after notice within which to remedy the default."),
    ("initial_term", "3 years", "During the term of this Agreement and for three (3) years thereafter, "
                                "each party shall keep the information secret."),
    ("auto_renews", "Yes", "If net sales reach $50 million, this Agreement shall automatically be renewed "
                           "for an additional term of three (3) years."),
    ("auto_renews", "Yes", "The Company shall have the option to extend for successive terms by notice."),
    ("term_end", "22 July 2019", "The First Additional Term shall commence on July 23, 2016 and shall "
                                 "expire on July 22, 2019."),
    ("start_date", "31 March 2011", "The Initial Term shall commence upon the Effective Date and shall "
                                    "expire on March 31, 2011."),
    ("renewal_term", "12 months", "Fees may increase for any renewal terms once in twelve (12) months."),
])
def test_a_real_sentence_about_something_else_proves_nothing(key, claimed, text):
    assert _verify(key, text, claimed, text) is None


@pytest.mark.parametrize("key, claimed, text, value", [
    ("start_date", "1 March 2012", "THIS AGREEMENT is made as of March 14, 2012 but effective as of "
                                   "March 1, 2012.", "2012-03-01"),
    ("start_date", "23 July 2013", "The Term shall commence on July 23, 2013 and shall expire on July 22, "
                                   "2016.", "2013-07-23"),
    ("term_end", "22 July 2016", "The Term shall commence on July 23, 2013 and shall expire on July 22, "
                                 "2016.", "2016-07-22"),
    ("start_date", "5 May 2020", 'This Agreement, May 5, 2020 (the "Effective Date"), binds both.', "2020-05-05"),
    ("start_date", "22 August 2025", "Order date: 22 August 2025.", "2025-08-22"),
    ("renewal_term", "1 year", "The Parties may extend the Term for an additional year period.",
     {"n": 1, "unit": "year"}),
    ("renewal_term", "4 years", "It will automatically renew, upon the same terms, for an additional four "
                                "(4) -year period.", {"n": 4, "unit": "year"}),
    ("initial_term", "2 years", "Unless ended under Section 10.2 [Termination for Breach], it shall remain "
                                "effective for two (2) years.", {"n": 2, "unit": "year"}),
])
def test_the_right_sentence_is_still_accepted(key, claimed, text, value):
    assert _verify(key, text, claimed, text)["value"] == value


def test_the_right_value_with_an_invented_quote_proves_nothing():
    assert _verify("notice", "this sentence is not in the contract", "90 days") is None


def test_two_half_right_sentences_prove_nothing():
    text = "Either party may stop the renewal by written notice. Invoices are paid within thirty (30) days."
    assert _verify("notice", text, "30 days", text) is None


def test_the_llm_must_name_the_value_when_it_quotes_the_sentence_next_door():
    text = "Headings are for convenience only. Either party may stop the renewal by ninety (90) days notice."
    assert _verify("notice", "Headings are for convenience only", "as stated", text) is None


def test_a_lone_value_does_not_overrule_the_llm():
    text = "Either party may stop the renewal by ninety (90) days written notice."
    assert _verify("notice", text, "120 days", text) is None


def test_payment_days_are_not_the_length_of_the_term():
    text = "During the term, invoices are due within thirty (30) days."
    assert _verify("initial_term", text, "30 days", text) is None


def test_renewal_is_proved_by_a_sentence_already_proved_for_the_notice():
    notice = _verify("notice", "gives ninety (90) days written notice prior to the end", "90 days")
    proof = renews_by_itself({"notice": notice})
    assert proof["value"] is True and proof["quote"] == notice["quote"]
    assert notice["value"] == {"n": 90, "unit": "day"}
    assert renews_by_itself({"renewal_term": {"quote": "They may extend it for one (1) year."}}) is None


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
