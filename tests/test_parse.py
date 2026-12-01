import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ingestion.parse import _clean, _strip_furniture

FOOTER = "Source: 2THEMART COM INC, 10-12G, 8/26/1999"


def test_footer_is_removed_and_text_kept():
    text = f"12. Governing Law. This Agreement is governed by Delaware law.\n\n{FOOTER}\n\n13. Notices."
    out = _clean(text)
    assert "Source:" not in out
    assert "governed by Delaware law" in out
    assert "13. Notices." in out


def test_company_name_with_a_comma():
    text = "end of page one\nSource: NETGEAR, INC, 10-Q, 4/21/2003\nstart of page two"
    assert "Source:" not in _clean(text)
    assert "NETGEAR" not in _clean(text)


def test_page_number_before_the_footer():
    text = "the Client agrees to pay\n10 │ Page Source: CLICKSTREAM CORP, 1-A, 3/30/2020\nthe fees"
    out = _clean(text)
    assert "Source:" not in out and "│" not in out and "Page" not in out


def test_footer_mid_sentence_does_not_split_the_sentence():
    """A page break inside a clause must not leave a paragraph break behind,
    or the chunker would treat the two halves as separate units."""
    text = f"This Agreement shall be governed by\n{FOOTER}\nthe laws of the State of New York."
    out = _clean(text)
    assert "\n\n" not in out
    assert " ".join(out.split()) == "This Agreement shall be governed by the laws of the State of New York."


def test_ordinary_text_mentioning_a_source_is_untouched():
    text = "Source of funds: the Licensee shall pay from operating revenue."
    assert _strip_furniture(text) == text


def test_furniture_stripping_can_be_disabled(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "strip_page_furniture", False)
    assert FOOTER in _clean(f"text\n{FOOTER}\nmore")
