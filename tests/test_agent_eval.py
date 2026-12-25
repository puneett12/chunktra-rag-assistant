"""The agent's scorer: a wrong fact must never be counted as right or as missed."""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import agent_eval as E  # noqa: E402


@pytest.mark.parametrize("answer, got, expected", [
    (["12 months", "q"], {"n": 1, "unit": "year"}, "correct"),
    (["14 days", "q"], {"n": 2, "unit": "week"}, "correct"),
    (["90 days", "q"], {"n": 90, "unit": "business day"}, "wrong"),
    (["6 months", "q"], {"n": 6, "unit": "year"}, "wrong"),
    (["4%", "q"], 4.0, "correct"),
    (["4%", "q"], 3.0, "wrong"),
    ([True, "q"], True, "correct"),
    ([date(2024, 3, 4), "q"], "2024-03-04", "correct"),
    ([date(2024, 3, 4), "q"], "2024-04-03", "wrong"),
    ([[date(2013, 7, 26), date(2013, 7, 23)], "q"], "2013-07-23", "correct"),
    (["90 days", "q"], None, "missed"),
    ("none", None, "correct"),
    ("none", True, "wrong"),
])
def test_verdicts(answer, got, expected):
    assert E.verdict(answer, got) == expected


def test_the_answer_file_has_ten_contracts_with_every_fact():
    contracts = E.load_answers()
    assert len({c["id"] for c in contracts}) == 10
    assert all(c[k] == "none" or len(c[k]) == 2 for c in contracts for k in E.KEYS)
    assert contracts[0]["auto_renews"][0] is True


def _rows(correct, missed, wrong):
    return [{"id": "c", "fact": "notice", "verdict": v, "expected": "x", "got": "y", "quote": "z",
             "stated": True, "by": "agent"}
            for v, n in (("correct", correct), ("missed", missed), ("wrong", wrong)) for _ in range(n)]


@pytest.mark.parametrize("counts, met", [((49, 18, 3), True), ((48, 19, 3), False), ((66, 0, 4), False)])
def test_targets_are_the_ones_set_before_the_run(counts, met):
    assert E.report(_rows(*counts)) is met


def test_a_failed_review_counts_as_missed_and_the_checklist_gets_credit(capsys):
    a, b = E.load_answers()[:2]
    quote = {"quote": "q"}
    runs = {a["id"]: {"facts": {"price_cap": {"value": 4.0, **quote}, "notice": {
        "value": {"n": 90, "unit": "day"}, **quote}}, "helped": ["price_cap"]}, b["id"]: {"error": "x"}}
    rows = E.score([a, b], runs)
    assert len(rows) == 14
    assert [r["by"] for r in rows if r["verdict"] == "correct" and r["stated"]] == ["agent", "checklist"]
    assert sum(r["verdict"] == "missed" for r in rows if r["id"] == b["id"]) == 6
    E.report(rows)
    assert "1 by the agent alone, 1 with the checklist" in capsys.readouterr().out


def test_an_incomplete_answer_file_is_an_error(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("contracts: [{id: x, notice: none}]")
    with pytest.raises(ValueError, match="needs exactly"):
        E.load_answers(path)


def test_the_second_set_shares_no_contract_with_the_first():
    first = {c["id"] for c in E.load_answers()}
    second = {c["id"] for c in E.load_answers(E.ANSWERS.with_name("renewal_answers_2.yaml"))}
    assert len(second) == 8 and not first & second
