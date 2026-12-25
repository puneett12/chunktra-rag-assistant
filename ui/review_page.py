"""The "Renewal review" page: start a review, follow it, decide on its drafts.

All rules live in app/agent/review.py. This page only shows and asks.
"""

from __future__ import annotations

import streamlit as st

from app.agent import review
from app.agent.assess import words
from app.agent.facts import FACTS
from app.config import settings
from app.retrieval import store
from app.users import User
from ui.guard import guard

SHOW = {"problem": st.error, "check": st.warning, "ok": st.success, "missing": st.info}


def plain(text: str) -> str:
    """Text from a document or the LLM, shown as it is: no formatting, links or images."""
    return "".join("\\" + c if c in "\\`*_{}[]()<>#+-.!|$~:" else c for c in text)


def show(user: User) -> None:
    st.caption("The agent reads one contract, checks dates and policy, and drafts what to send. "
               "It stops for your approval and never sends anything.")
    key = f"review_{user.id}"       # each user keeps their own place
    _choose(user, key)
    if key not in st.session_state:
        return
    try:
        r = review.open_review(user, st.session_state[key])
    except review.ReviewError as e:
        del st.session_state[key]
        st.error(plain(str(e)))
        return
    st.divider()
    st.subheader(plain(f"Review of {r['doc_id']}"))
    if r["status"] == "running":
        _follow(user, r["review_id"])
    elif r["status"] == "failed":
        st.error(plain(r["error"]))
        _steps(r)
    else:
        _findings(r)
        _decide(user, r) if r["status"] == "waiting" else _outcome(r)


def _choose(user: User, key: str) -> None:
    titles = store.visible_documents(allowed_tags=list(user.tags))
    doc_id = st.selectbox("Contract", list(titles), index=None, format_func=titles.get,
                          placeholder="Type to search your documents", key=f"contract_{user.id}")
    if st.button("Start review", type="primary", disabled=doc_id is None):
        try:
            st.session_state[key] = review.launch(user, doc_id)
        except review.ReviewError as e:
            st.warning(plain(str(e)))
    waiting = [r for r in review.list_reviews(user)
               if r["status"] == "waiting" and r["review_id"] != st.session_state.get(key)]
    if waiting:
        st.markdown("**Waiting for your decision**")
    for r in waiting:
        if st.button(plain(f"{r['doc_id']} ({r['today']})"), key=f"open_{r['review_id']}"):
            st.session_state[key] = r["review_id"]
            st.rerun()


@st.fragment(run_every=2)
def _follow(user: User, review_id: str) -> None:
    """Redraws itself every two seconds until the review stops running."""
    with guard():       # this part redraws alone, outside the page's own guard
        r = review.open_review(user, review_id)
    if r["status"] != "running":
        st.rerun()
    st.info("Working. This takes a minute or two. You can leave this page and come back.")
    _steps(r)


def _steps(r: dict) -> None:
    for s in r["steps"] or []:
        args = s["args"] if isinstance(s["args"], dict) else {}
        detail = ", ".join(str(v) for v in args.values() if v)
        who = "Agent" if s["by"] == "agent" else "Checklist"
        st.markdown(f"{who}: {plain(s['tool'].replace('_', ' '))} · {plain(detail)}")


def _findings(r: dict) -> None:
    for f in r["assessment"]["findings"]:
        SHOW[f["level"]](plain(f["text"] + (f" ({f['source']})" if f["source"] else "")))
    st.markdown("#### Facts")
    for fact in FACTS:
        got = r["facts"].get(fact.key)
        if not got:
            st.markdown(f"**{fact.label}:** not found")
            continue
        with st.expander(f"**{fact.label}:** {plain(words(got['value']))}"):
            st.text(got["quote"])
            st.caption(plain(f"{got['doc_id']}, section {got['section']} · found by the "
                             + ("checklist" if fact.key in r["helped"] else "agent")))
    with st.expander(f"What it did ({len(r['steps'])} steps)"):
        _steps(r)


def _decide(user: User, r: dict) -> None:
    st.markdown("#### Drafts")
    rid, decisions = r["review_id"], {}
    for d in r["drafts"]:
        with st.container(border=True):
            st.markdown(f"**{d['kind'].capitalize()}:** {plain(d['title'])}")
            st.caption(f"To: {d['to']}" if d.get("to") else f"On: {d['date']}")
            choice = st.radio("Decision", ["Approve", "Edit", "Reject"], index=None,
                              horizontal=True, key=f"choice_{rid}_{d['id']}")
            if choice == "Edit":
                body = st.text_area("New text", d["body"], height=260, key=f"body_{rid}_{d['id']}")
                decisions[d["id"]] = {"action": "edit", "body": body}
            else:
                st.text(d["body"])
                if choice:
                    decisions[d["id"]] = {"action": choice.lower()}
    if st.button("Confirm decisions", type="primary", disabled=len(decisions) < len(r["drafts"])):
        try:
            review.decide(user, rid, decisions)
        except review.ReviewError as e:
            st.error(plain(str(e)))
        else:
            st.rerun()


def _outcome(r: dict) -> None:
    if not r["drafts"]:
        st.info("Nothing to draft.")
        return
    if r["saved"]:
        st.success("Saved. Nothing was sent.")
        for name in r["saved"]:
            st.code(str(settings.outbox_path / name), language=None)
    else:
        st.info("Every draft was rejected. Nothing was saved.")
