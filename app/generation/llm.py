"""The only place that talks to an LLM.

Ollama on this computer by default, which costs nothing and sends nothing away.
With LLM_API=openai it is an online service instead, one that takes requests the
way OpenAI's API does: Cloudflare Workers AI, Groq and many others. The rest of
the code always speaks Ollama's format; the translation is here.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import httpx

from app.config import settings

# Online services stop early if this is not set, and count it against the limit
# if it is high. Models that think first need room for that too.
MAX_REPLY = 4000


class LLMUnavailable(RuntimeError):
    pass


def online() -> bool:
    """Do questions and passages leave this computer?"""
    return settings.llm_api == "openai"


def complete(system: str, user: str, temperature: float = 0.0, timeout: float = 120.0) -> str:
    return chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperature, timeout=timeout)["content"].strip()


def chat(messages: list[dict], *, tools: list[dict] | None = None, schema: dict | None = None,
         context: int | None = None, temperature: float = 0.0, timeout: float = 120.0) -> dict:
    """One reply from the model, as a message. It may ask for `tools` to be run.

    `schema` asks for JSON of that shape. Ollama enforces it; online services may
    not, so check what comes back. `context` is how many tokens the model can take
    in; Ollama silently drops the start of anything longer, so callers with long
    conversations must set it.
    """
    if online():
        if schema:
            return _json_online(messages, schema, temperature, timeout)
        return _chat_online(messages, tools, temperature, timeout)
    options: dict = {"temperature": temperature}
    if context:
        options["num_ctx"] = context
    payload = {"model": settings.llm_model, "messages": messages, "stream": False,
               "options": options}
    if tools:
        payload["tools"] = tools
    if schema:
        payload["format"] = schema
    try:
        resp = httpx.post(f"{_base()}/api/chat", json=payload, timeout=timeout)
        resp.raise_for_status()
        message = resp.json()["message"]
        return {**message, "content": message.get("content") or ""}
    except httpx.ConnectError as exc:
        raise LLMUnavailable(
            "Could not reach Ollama at "
            f"{settings.llm_base_url}. Is it running? Try: ollama serve"
        ) from exc
    except httpx.TimeoutException as exc:
        raise LLMUnavailable(f"The model took longer than {timeout:.0f} seconds.") from exc
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        raise LLMUnavailable(_NOT_PULLED if code == 404 else
                             f"Ollama had a problem (error {code}). Try again.") from exc
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LLMUnavailable("Ollama sent a reply that could not be read. Try again.") from exc


_NOT_PULLED = f"The model is not downloaded. Run: ollama pull {settings.llm_model}"


# --- an online service --------------------------------------------------------

def _json_online(messages, schema, temperature, timeout) -> dict:
    """JSON is asked for in words: not every model online can be made to follow a schema.

    A reply that is not JSON must not pass for "nothing found": a review would then
    miss what an amendment changed. So ask once more, then give up.
    """
    messages = [*messages, {"role": "user", "content":
                "Reply with JSON only, with nothing before or after it, like this:\n"
                + json.dumps(_example(schema))}]
    for _ in range(2):
        reply = _chat_online(messages, None, temperature, timeout)
        if (text := _json_in(reply["content"])) is not None:
            return {**reply, "content": text}
        messages = [*messages, reply, {"role": "user", "content":
                    "That was not valid JSON. Send it again as valid JSON only."}]
    raise LLMUnavailable("The online AI service sent a reply that could not be read. Try again.")


def _json_in(text: str) -> str | None:
    found = re.search(r"(?s)\{.*\}", text)      # often wrapped in ```json
    if not found:
        return None
    # models escape characters that JSON does not allow to be escaped, such as \'
    fixed = re.sub(r"(?s)\\(.)", lambda m: m[0] if m[1] in '"\\/bfnrtu' else m[1], found[0])
    try:
        json.loads(fixed)
    except ValueError:
        return None
    return fixed


def _chat_online(messages, tools, temperature, timeout) -> dict:
    if problem := _setup_problem():
        raise LLMUnavailable(problem)
    payload = {"model": settings.llm_model, "messages": _to_openai(messages), "stream": False,
               "temperature": temperature, "max_tokens": MAX_REPLY}
    if tools:
        payload["tools"] = tools
    try:
        resp = httpx.post(f"{_base()}/chat/completions", json=payload, timeout=timeout,
                          headers={"Authorization": f"Bearer {settings.llm_api_key.get_secret_value()}"})
        resp.raise_for_status()
        return _from_openai(resp.json()["choices"][0]["message"])
    except httpx.TimeoutException as exc:
        raise LLMUnavailable(f"The model took longer than {timeout:.0f} seconds.") from exc
    except httpx.HTTPStatusError as exc:
        raise LLMUnavailable(_says(exc.response.status_code)) from exc
    except httpx.ConnectError as exc:
        raise LLMUnavailable("Could not reach the online AI service. Try again.") from exc
    except (httpx.HTTPError, ValueError, LookupError, TypeError, AttributeError) as exc:
        raise LLMUnavailable("The online AI service sent a reply that could not be read. "
                             "Try again.") from exc


def _says(code: int) -> str:
    if code in (401, 403):
        return "The online AI service refused the key. Check LLM_API_KEY and LLM_BASE_URL."
    if code == 404:
        return f"The online AI service does not have {settings.llm_model}. Check LLM_MODEL and LLM_BASE_URL."
    if code in (402, 429):
        return "The online AI service has reached its limit for now. Try again later."
    return f"The online AI service had a problem (error {code}). Try again."


def _to_openai(messages: list[dict]) -> list[dict]:
    """Each tool result must name the request it answers; Ollama goes by the order."""
    out, waiting = [], []
    for i, m in enumerate(messages):
        if calls := m.get("tool_calls"):
            ids = [f"call_{i}_{n}" for n in range(len(calls))]
            waiting = list(ids)
            out.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": [
                {"id": id_, "type": "function", "function": {
                    "name": c["function"]["name"],
                    "arguments": json.dumps(c["function"].get("arguments") or {})}}
                for id_, c in zip(ids, calls)]})
        elif m["role"] == "tool" and waiting:
            out.append({"role": "tool", "tool_call_id": waiting.pop(0), "content": m["content"]})
        else:
            out.append({"role": m["role"], "content": m.get("content") or ""})
    return out


def _example(schema: dict):
    """What a reply looks like. Given the schema itself, models copy the schema."""
    if schema.get("type") == "object":
        return {k: _example(v) for k, v in schema.get("properties", {}).items()}
    if schema.get("type") == "array":
        return [_example(schema["items"])]
    if "enum" in schema:
        return "one of: " + ", ".join(map(str, schema["enum"]))
    return "..."


def _from_openai(message: dict) -> dict:
    text = re.sub(r"(?s)^\s*<think>.*?</think>", "", message.get("content") or "")
    out = {"role": "assistant", "content": text}
    if calls := message.get("tool_calls"):
        out["tool_calls"] = [{"function": {"name": c["function"]["name"],
                                           "arguments": _arguments(c["function"].get("arguments"))}}
                             for c in calls]
    return out


def _arguments(raw):
    """Sent as text. If it is not JSON it stays text, and the agent asks the model to try again."""
    if not isinstance(raw, str):
        return raw or {}
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return raw


def _setup_problem() -> str | None:
    if not settings.llm_api_key.get_secret_value():
        return "LLM_API_KEY is missing. Put the key of the online AI service in .env."
    url = urlsplit(settings.llm_base_url)
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "host.docker.internal"):
        return "LLM_BASE_URL must start with https, or the key could be read on the way."
    return None


def _base() -> str:
    return settings.llm_base_url.rstrip("/")


def health() -> dict:
    """Can the LLM be used? For an online one only the settings are checked: asking uses up its limit."""
    if online():
        problem = _setup_problem()
        return {"ok": not problem, "configured_model": settings.llm_model, "online": True,
                **({"error": problem} if problem else {})}
    try:
        resp = httpx.get(f"{_base()}/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json()["models"]]
    except Exception:
        return {"ok": False, "error": f"Could not reach Ollama at {settings.llm_base_url}. "
                                      "Is it running? Try: ollama serve"}
    wanted = settings.llm_model
    ok = wanted in models or f"{wanted}:latest" in models
    return {"ok": ok, "configured_model": wanted, "available": models,
            **({} if ok else {"error": _NOT_PULLED})}
