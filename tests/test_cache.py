"""A repeated question is instant, and never crosses permissions."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.generation import answer, cache
from app.generation.llm import LLMUnavailable

Q = "What is the retention payment?"


@pytest.fixture
def calls(monkeypatch):
    """Counts real work. The answer names the permissions it was made with."""
    made = []

    def search(question, top_k=None, use_rerank=True, *, allowed_tags):
        made.append((question, top_k, use_rerank, sorted(allowed_tags)))
        name = "-".join(sorted(allowed_tags))
        return [{"chunk_id": name, "text": f"text for {name}", "found_by": ["vector"], "meta": {
            "doc_id": name, "title": name, "page": 1, "section": "1", "source_path": f"{name}.txt"}}]
    monkeypatch.setattr(answer, "search", search)
    monkeypatch.setattr(answer, "complete", lambda system, prompt: prompt.split("text for ")[1].split()[0])
    return made


def _ask(q=Q, tags=("public",), **options):
    return answer.answer_question(q, allowed_tags=list(tags), **options)


def test_a_repeat_does_no_work_and_gives_the_same_answer(calls):
    first, again = _ask(), _ask("  what is the RETENTION\n payment? ")
    assert len(calls) == 1 and (first["cached"], again["cached"]) == (False, True)
    assert again["question"] == "  what is the RETENTION\n payment? "
    assert {**first, "cached": 0, "question": 0} == {**again, "cached": 0, "question": 0}


def test_an_answer_never_crosses_permissions(calls):
    tags = [["public", "hr"], ["public"], ["public", "board"], ["hr"], ["hr", "public", "board"]]
    for t in tags + tags:
        result = _ask(tags=t)
        want = "-".join(sorted(t))
        assert result["answer"] == want and result["sources"][0]["title"] == want
    assert len(calls) == len(tags)
    _ask(tags=["hr", "public"])         # the same permissions in another order
    assert len(calls) == len(tags)


def test_through_the_api_a_guest_never_gets_hrs_answer(calls, audit_file):
    api = TestClient(main.app)
    ask = lambda user: api.post("/ask", json={"question": Q}, headers={"X-User": user}).json()  # noqa: E731
    assert "hr" in ask("hr")["answer"] and "hr" in ask("hr")["answer"]
    guest = ask("guest")
    assert guest["answer"] == "public" and guest["cached"] is False
    # every question is logged with its documents, the repeated one too
    lines = audit_file.read_text().splitlines()
    assert len(lines) == 3 and lines[0].count("hr") == lines[1].count("hr") > 1


def test_other_words_options_or_settings_are_a_new_question(calls, monkeypatch):
    _ask()
    for q, options in ((Q + " Please", {}), (Q, {"top_k": 9}), (Q, {"use_rerank": False})):
        assert _ask(q, **options)["cached"] is False
    assert _ask(top_k=settings.top_k)["cached"] is True      # the default, spelled out
    for name, value in (("llm_model", "other"), ("candidates", 99), ("glossary", True)):
        monkeypatch.setattr(settings, name, value)
        assert _ask()["cached"] is False


@pytest.mark.parametrize("reply", ["down", "blank"])
def test_failures_are_not_remembered(calls, monkeypatch, reply):
    good = answer.complete

    def bad(*_):
        if reply == "down":
            raise LLMUnavailable("off")
        return ""
    monkeypatch.setattr(answer, "complete", bad)
    assert _ask()["error"]
    monkeypatch.setattr(answer, "complete", good)
    assert _ask()["answer"] == "public"


def test_changing_a_result_does_not_change_the_memory(calls):
    for _ in range(3):
        result = _ask()
        assert result["sources"][0]["title"] == "public"
        result["sources"][0]["title"] = "changed"


def test_the_least_recently_used_answer_goes_first(calls, monkeypatch):
    monkeypatch.setattr(settings, "answer_cache", 2)
    _ask("one"), _ask("two"), _ask("one"), _ask("three")
    assert len(cache._answers) == 2
    assert _ask("one")["cached"] is True and _ask("two")["cached"] is False


def test_zero_turns_it_off(calls, monkeypatch):
    monkeypatch.setattr(settings, "answer_cache", 0)
    _ask()
    assert _ask()["cached"] is False and not cache._answers
