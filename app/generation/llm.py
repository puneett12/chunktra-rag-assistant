"""Thin LLM wrapper. Defaults to Ollama running locally, which costs nothing.

Keeping generation behind this one function means you can swap in a hosted API
later by changing this file only -- nothing else in the codebase imports a
provider SDK.
"""

from __future__ import annotations

import httpx

from app.config import settings


class LLMUnavailable(RuntimeError):
    pass


def complete(system: str, user: str, temperature: float = 0.0, timeout: float = 120.0) -> str:
    return chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperature, timeout=timeout)["content"].strip()


def chat(messages: list[dict], *, tools: list[dict] | None = None, schema: dict | None = None,
         context: int | None = None, temperature: float = 0.0, timeout: float = 120.0) -> dict:
    """One reply from the model, as a message. It may ask for `tools` to be run.

    `schema` forces the reply to be JSON of that shape. `context` is how many
    tokens the model can take in; Ollama silently drops the start of anything
    longer, so callers with long conversations must set it.
    """
    url = f"{settings.llm_base_url.rstrip('/')}/api/chat"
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
        resp = httpx.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
    except httpx.ConnectError as exc:
        raise LLMUnavailable(
            "Could not reach Ollama at "
            f"{settings.llm_base_url}. Is it running? Try: ollama serve"
        ) from exc
    except httpx.TimeoutException as exc:
        raise LLMUnavailable(f"The model took longer than {timeout:.0f} seconds.") from exc
    except httpx.HTTPStatusError as exc:
        raise LLMUnavailable(
            f"Ollama returned {exc.response.status_code}. "
            f"Have you pulled the model?  ollama pull {settings.llm_model}"
        ) from exc
    return resp.json()["message"]


def health() -> dict:
    try:
        resp = httpx.get(f"{settings.llm_base_url.rstrip('/')}/api/tags", timeout=5)
        models = [m["name"] for m in resp.json().get("models", [])]
        return {"ok": True, "configured_model": settings.llm_model, "available": models}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
