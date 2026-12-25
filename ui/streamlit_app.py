"""Minimal browser UI: ask a question, read the answer, inspect the sources.

Run:  make ui
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

from app import audit, health  # noqa: E402
from app.config import settings  # noqa: E402
from app.generation.answer import answer_question  # noqa: E402
from app.users import GUEST, load_users  # noqa: E402
from ui import review_page  # noqa: E402
from ui.guard import guard  # noqa: E402

st.set_page_config(page_title="Chunktra", page_icon="📄", layout="wide")
st.title("Chunktra")

if settings.require_login:      # this page has no login, only the demo picker
    st.info(f"Login is on. Use the website instead: {settings.site_origin}")
    st.stop()

users = load_users(settings.users_path)

with st.sidebar:
    user = users[st.selectbox(
        "Acting as", list(users), index=list(users).index(GUEST),
        format_func=lambda uid: users[uid].name,
        help="Demo switch, not a login. Each user finds only the documents they may see.",
    )]
    st.caption(f"Sees: {', '.join(user.tags)}")
    page = st.radio("Page", ["Ask a question", "Renewal review"])
    st.divider()
    st.subheader("System")
    with guard():
        system = health.check()
    st.caption(f"{system['index'].get('chunks_indexed', 0):,} passages indexed")
    if system["ready"]:
        st.success("Ready")
    for problem in system["problems"]:
        st.error(problem)
    if page == "Ask a question":
        st.divider()
        top_k = st.slider("Sources in context (k)", 1, 10, 5)
        use_rerank = st.checkbox(
            "Use reranker", value=True,
            help="Turn off to see how much the reranker is contributing.",
        )

if page == "Renewal review":
    with guard():
        review_page.show(user)
    st.stop()

st.caption("Ask a question about your documents. Every answer cites its source.")

question = st.text_input(
    "Question",
    placeholder="What is the notice period for terminating the master services agreement?",
)

if question:
    with guard(), st.spinner("Retrieving and generating..."):
        result = answer_question(question, top_k=top_k, use_rerank=use_rerank,
                                 allowed_tags=list(user.tags))
        audit.record_answer(user.id, question, result)

    if result.get("error"):
        st.error(result["error"])
    else:
        st.markdown("### Answer")
        st.write(result["answer"])
        if not result.get("grounded"):
            st.info("No answer found in the documents available to you.")

    st.markdown("### Sources")
    for s in result.get("sources", []):
        label = f"[{s['n']}] {s['title']} — page {s['page']} · {s['section']}"
        with st.expander(label):
            st.caption(
                f"rerank score {s['rerank_score']} · found by {', '.join(s['found_by'])}"
            )
            st.text(s["excerpt"])
            st.caption(s["source_path"])
