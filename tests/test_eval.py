"""The scorer and the CUAD question builder: what counts as a correct answer."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import yaml  # noqa: E402

import run_eval  # noqa: E402
from build_cuad_questions import pick_windows  # noqa: E402
from build_everyday_questions import WORDINGS, pick_evenly  # noqa: E402
from run_eval import hit_position  # noqa: E402

FIRST = "neither party shall be liable for indirect damages"
SECOND = "total liability shall not exceed one million dollars"


def _r(doc, text):
    return {"meta": {"doc_id": doc, "section": ""}, "text": text}


def test_another_highlighted_clause_is_a_hit():
    results = [_r("a", "Trademarks."), _r("a", f"9.3 {SECOND.upper()}.")]
    assert hit_position(results, "a", FIRST, [SECOND]) == 2


def test_every_extra_passage_counts_not_only_the_first():
    assert hit_position([_r("a", SECOND)], "a", FIRST, ["something else entirely", SECOND]) == 1


def test_first_highlight_still_counts():
    assert hit_position([_r("a", FIRST)], "a", FIRST, [SECOND]) == 1


def test_best_ranked_accepted_passage_wins():
    assert hit_position([_r("a", SECOND), _r("a", FIRST)], "a", FIRST, [SECOND]) == 1


def test_extra_passage_from_another_contract_is_a_miss():
    assert hit_position([_r("b", SECOND)], "a", FIRST, [SECOND]) is None


def test_unhighlighted_passage_is_a_miss():
    assert hit_position([_r("a", "Insurance.")], "a", FIRST, [SECOND]) is None


def test_question_without_extras_scores_as_before():
    assert hit_position([_r("a", SECOND)], "a", FIRST) is None
    assert hit_position([_r("a", FIRST)], "a", FIRST) == 1


def test_run_scores_both_ways(monkeypatch):
    monkeypatch.setattr(run_eval, "search", lambda *a, **k: [_r("a", SECOND)])
    q = {"question": "q", "expect_doc": "a", "expect_text": FIRST, "also_accept": [SECOND]}
    res = run_eval.run([q], k=5, use_rerank=False, verbose=False)
    assert res.positions == [1] and res.recall == 1.0
    assert res.first_only == [None]


def test_one_window_per_highlight_first_leading():
    assert pick_windows([FIRST, SECOND], f"{FIRST} and also {SECOND}") == [FIRST, SECOND]


def test_highlights_lost_in_parsing_are_skipped():
    assert pick_windows([FIRST, SECOND], f"only {SECOND} survived") == [SECOND]
    assert pick_windows([FIRST], "nothing survived") == []


def test_short_extra_highlight_is_not_accepted():
    text = f"{FIRST} under the state of texas"
    assert pick_windows([FIRST, "the state of texas"], text) == [FIRST]


def test_short_first_highlight_is_kept():
    assert pick_windows(["the state of texas", FIRST], f"the state of texas {FIRST}") == [
        "the state of texas", FIRST]


def test_repeated_highlight_is_listed_once():
    assert pick_windows([FIRST, FIRST], FIRST) == [FIRST]


# --- the everyday-wording set ------------------------------------------------

LEGAL_TERMS = {
    "Cap On Liability": ["limit"],
    "Termination For Convenience": ["terminat", "convenience"],
    "Anti-Assignment": ["assign", "transfer"],
    "Renewal Term": ["renew", "extend", "extension", "successive"],
    "Audit Rights": ["audit"],
}


def test_everyday_wordings_avoid_the_contracts_own_term():
    assert set(WORDINGS) == set(LEGAL_TERMS)
    for col, wordings in WORDINGS.items():
        for w in wordings:
            assert not [t for t in LEGAL_TERMS[col] if t in w.lower()], w


def test_pick_evenly_spreads_over_the_whole_list():
    assert pick_evenly(list(range(100)), 4) == [0, 25, 50, 75]
    assert pick_evenly(list(range(23)), 20) == sorted(set(pick_evenly(list(range(23)), 20)))
    assert pick_evenly([1, 2], 20) == [1, 2]


def test_everyday_set_is_balanced_and_current():
    path = Path(run_eval.__file__).parent / "questions_everyday.yaml"
    qs = yaml.safe_load(path.read_text())["questions"]
    for col, wordings in WORDINGS.items():
        mine = [q for q in qs if q["category"] == col]
        assert len(mine) == 20 and len({q["expect_doc"] for q in mine}) == 20
        for w in wordings:
            head = w.split("{doc}")[0]
            tail = w.split("{doc}")[1]
            assert sum(q["question"].startswith(head) and q["question"].endswith(tail)
                       for q in mine) == 5, w
