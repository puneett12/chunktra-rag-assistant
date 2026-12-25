"""Is everything the app needs in place? If not, what should be done about it?"""

from __future__ import annotations

from typing import Any

from app.generation import llm
from app.retrieval import store


def check() -> dict[str, Any]:
    index, model = store.stats(), llm.health()
    problems = []
    if not index.get("chunks_indexed"):
        problems.append(store.NO_INDEX)
    elif not index.get("keyword_index"):
        problems.append(store.NO_KEYWORDS)
    if not model.get("ok"):
        problems.append(model.get("error") or "The LLM is not available.")
    return {"ready": not problems, "problems": problems, "index": index, "llm": model}
