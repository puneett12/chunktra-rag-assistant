"""An online LLM instead of Ollama: the translation, the key, and what goes wrong."""

import json
import tarfile

import httpx
import pytest
from pydantic import SecretStr

from app import health
from app.config import Settings, settings
from app.generation import llm
from app.retrieval import store
from test_public import script  # noqa: F401

KEY = "not-a-real-key"


@pytest.fixture
def online(monkeypatch):
    """Records what is sent, and answers with online.reply."""
    monkeypatch.setattr(settings, "llm_api", "openai")
    monkeypatch.setattr(settings, "llm_api_key", SecretStr(KEY))
    monkeypatch.setattr(settings, "llm_base_url", "https://ai.example/v1/")

    class Service:
        sent: list = []
        replies: list = []      # used up first, one for each request
        status = 200
        reply: object = {"content": "Ninety days. [1]"}

        def post(self, url, *, json, timeout, headers=None):
            self.sent.append({"url": url, "body": json, "headers": headers or {}})
            reply = self.replies.pop(0) if self.replies else self.reply
            if isinstance(reply, Exception):
                raise reply
            return httpx.Response(self.status, request=httpx.Request("POST", url),
                                  json={"choices": [{"message": reply}]})

    service = Service()
    service.sent, service.replies = [], []
    monkeypatch.setattr(httpx, "post", service.post)
    return service


def test_a_question_goes_to_the_service_with_the_key(online):
    assert llm.complete("system", "user") == "Ninety days. [1]"
    [sent] = online.sent
    assert sent["url"] == "https://ai.example/v1/chat/completions"
    assert sent["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert sent["body"]["messages"] == [{"role": "system", "content": "system"},
                                        {"role": "user", "content": "user"}]
    assert sent["body"]["model"] == settings.llm_model and sent["body"]["temperature"] == 0
    assert sent["body"]["max_tokens"] >= 1000 and sent["body"]["stream"] is False
    assert KEY not in json.dumps(sent["body"])


def test_ollama_is_the_default_and_never_gets_the_key(online, monkeypatch):
    assert Settings(_env_file=None).llm_api == "ollama"
    monkeypatch.setattr(settings, "llm_api", "ollama")
    with pytest.raises(llm.LLMUnavailable):     # this fake does not speak Ollama
        llm.complete("s", "u")
    [sent] = online.sent
    assert sent["url"].endswith("/api/chat") and sent["headers"] == {}


def test_tool_requests_are_translated_both_ways(online):
    call = {"function": {"name": "read_section", "arguments": {"section": "12"}}}
    said = [{"role": "user", "content": "Review it"},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_name": "read_section", "content": "Ninety days"},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_name": "read_section", "content": "Four percent"}]
    online.reply = {"content": None, "tool_calls": [
        {"id": "x", "type": "function", "function": {"name": "search", "arguments": '{"query": "fees"}'}}]}
    reply = llm.chat(said, tools=[{"type": "function"}])
    assert reply["content"] == ""
    assert reply["tool_calls"] == [{"function": {"name": "search", "arguments": {"query": "fees"}}}]
    body = online.sent[0]["body"]
    assert body["tools"] == [{"type": "function"}]
    _, a1, t1, a2, t2 = body["messages"]
    assert json.loads(a1["tool_calls"][0]["function"]["arguments"]) == {"section": "12"}
    assert a1["tool_calls"][0]["type"] == "function"
    # each result names its own request, and no two requests share a name
    assert t1["tool_call_id"] == a1["tool_calls"][0]["id"] != a2["tool_calls"][0]["id"] == t2["tool_call_id"]
    assert (t1["content"], t2["content"]) == ("Ninety days", "Four percent")


@pytest.mark.parametrize("raw, got", [("{broken", "{broken"), ("", {}), (None, {}), ({"a": 1}, {"a": 1})])
def test_odd_tool_arguments_do_not_stop_a_review(online, raw, got):
    online.reply = {"content": "", "tool_calls": [{"function": {"name": "x", "arguments": raw}}]}
    assert llm.chat([])["tool_calls"][0]["function"]["arguments"] == got


@pytest.mark.parametrize("text", ['{"answers": []}', '```json\n{"answers": []}\n```',
                                  '<think>maybe {this}</think>\nHere it is: {"answers": []}'])
def test_json_is_asked_for_and_found(online, text):
    online.reply = {"content": text}
    # the schema itself must not be sent: a real model copied it into its reply
    schema = {"type": "object", "required": ["answers"], "properties": {"answers": {
        "type": "array", "items": {"type": "object", "properties": {
            "key": {"enum": ["a", "b"]}, "quote": {"type": "string"}}}}}}
    reply = llm.chat([{"role": "user", "content": "q"}], schema=schema)
    assert json.loads(reply["content"]) == {"answers": []}
    asked = online.sent[0]["body"]["messages"][-1]["content"]
    assert json.loads(asked[asked.index("{"):]) == {"answers": [{"key": "one of: a, b", "quote": "..."}]}


def test_one_illegal_escape_does_not_lose_the_whole_reply(online):
    """A real model wrote \\' once, and the review missed what an amendment changed."""
    online.reply = {"content": r'{"answers": [{"quote": "the \'\"Term\"\' \\ 4%\n"}]}'}
    reply = llm.chat([], schema={"type": "object"})
    assert json.loads(reply["content"]) == {"answers": [{"quote": "the '\"Term\"' \\ 4%\n"}]}
    assert len(online.sent) == 1


@pytest.mark.parametrize("bad", ['{"answers": [{"quote": "cut off', "Sorry, no.", '{"a": }'])
def test_unreadable_json_is_asked_for_again_and_never_passes_for_nothing_found(online, bad):
    good = {"content": '{"answers": []}'}
    online.replies = [{"content": bad}, good]
    assert llm.chat([], schema={"type": "object"})["content"] == good["content"]
    assert online.sent[1]["body"]["messages"][-2]["content"] == bad
    online.replies = [{"content": bad}, {"content": bad}, good]
    with pytest.raises(llm.LLMUnavailable, match="could not be read"):
        llm.chat([], schema={"type": "object"})
    assert len(online.sent) == 4


def test_thinking_is_not_part_of_the_answer(online):
    online.reply = {"content": "<think>Sixty?\nNo.</think>Ninety days. {1}"}
    assert llm.complete("s", "u") == "Ninety days. {1}"


@pytest.mark.parametrize("status, says", [(401, "LLM_API_KEY"), (403, "LLM_API_KEY"), (404, "LLM_MODEL"),
                                          (402, "limit"), (429, "limit"), (500, "error 500")])
def test_a_refusal_is_explained_without_the_key(online, status, says):
    online.status = status
    with pytest.raises(llm.LLMUnavailable, match=says) as e:
        llm.complete("s", "u")
    assert KEY not in str(e.value) and "ollama" not in str(e.value).lower()


@pytest.mark.parametrize("reply, says", [(httpx.ConnectError("x"), "Could not reach"),
                                         (httpx.ReadTimeout("x"), "longer than"),
                                         (None, "could not be read"), (["x"], "could not be read")])
def test_a_lost_or_strange_reply_is_explained(online, reply, says):
    online.reply = reply
    with pytest.raises(llm.LLMUnavailable, match=says):
        llm.complete("s", "u")


@pytest.mark.parametrize("name, value, says", [
    ("llm_api_key", SecretStr(""), "LLM_API_KEY"),
    ("llm_base_url", "http://ai.example/v1", "https")])
def test_nothing_is_sent_with_unsafe_settings(online, monkeypatch, name, value, says):
    monkeypatch.setattr(store, "stats", lambda: {"chunks_indexed": 5, "keyword_index": True})
    assert health.check()["ready"]
    monkeypatch.setattr(settings, name, value)
    assert says in health.check()["problems"][0]
    with pytest.raises(llm.LLMUnavailable, match=says):
        llm.complete("s", "u")
    assert online.sent == []


def test_health_does_not_use_up_the_limit_or_show_the_key(online):
    assert KEY not in str(llm.health()) and llm.health()["ok"]
    assert online.sent == []


# --- moving the site to a server ----------------------------------------------

def test_the_pack_holds_only_what_the_site_shows(script, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(script, "ROOT", tmp_path)
    assert script.pack() == 1
    for f in ("raw/a.pdf", "index/bm25.pkl", "accounts/accounts.db", "audit/audit.jsonl",
              "logs/errors.log", "reviews/r.json", "outbox/x.txt"):
        p = tmp_path / "data/public" / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    (tmp_path / "web/out").mkdir(parents=True)
    (tmp_path / "web/out/index.html").write_text("x")
    (tmp_path / ".env").write_text("LLM_API_KEY=x")
    assert script.pack() == 0
    with tarfile.open(tmp_path / "data/public/site.tgz") as tar:
        names = {m.name for m in tar if m.isfile()}
    assert names == {"data/public/raw/a.pdf", "data/public/index/bm25.pkl", "web/out/index.html"}


@pytest.mark.parametrize("env, host", [({}, "127.0.0.1"), ({"PUBLIC_HOST": "0.0.0.0"}, "0.0.0.0")])
def test_the_site_is_closed_to_the_network_unless_told(script, monkeypatch, env, host):  # noqa: F811
    import uvicorn

    from app import public
    seen = {}
    monkeypatch.setattr(script.os, "environ", dict(env))
    monkeypatch.setattr(script.shutil, "which", lambda _: None)
    monkeypatch.setattr(script, "set_limits", lambda s: None)
    monkeypatch.setattr(public, "build", lambda site: "app")
    monkeypatch.setattr(store, "stats", lambda: {"chunks_indexed": 5})
    monkeypatch.setattr(uvicorn, "run", lambda app, **k: seen.update(k))
    assert script.run("") == 0 and seen["host"] == host
