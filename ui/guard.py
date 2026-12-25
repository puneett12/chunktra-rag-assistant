"""What a page shows when something breaks: a sentence, never a raw error."""

from __future__ import annotations

from contextlib import contextmanager

import streamlit as st

from app import errors
from app.retrieval.store import IndexMissing


@contextmanager
def guard():
    # Streamlit's own stop and rerun signals are not Exceptions, so they pass through
    try:
        yield
    except IndexMissing as e:
        st.error(str(e))
        st.stop()
    except Exception as e:
        st.error(errors.report(e))
        st.stop()
