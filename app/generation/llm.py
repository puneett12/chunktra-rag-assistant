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


def health() -> dict:
    """Can Ollama be reached, and does it have the model we use?"""
    try:
        resp = httpx.get(f"{settings.llm_base_url.rstrip('/')}/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json()["models"]]
    except Exception:
        return {"ok": False, "error": f"Could not reach Ollama at {settings.llm_base_url}. "
                                      "Is it running? Try: ollama serve"}
    wanted = settings.llm_model
    ok = wanted in models or f"{wanted}:latest" in models
    return {"ok": ok, "configured_model": wanted, "available": models,
            **({} if ok else {"error": _NOT_PULLED})}
