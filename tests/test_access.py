"""Phase 4.1: documents are labelled at ingest from data/access.yaml.

Properties under test:
- first matching rule wins (order is the policy)
- unmatched files are "unlabelled" (fail closed)
- a broken rules file is an error, never a silent default
- every chunk of a document carries that document's tags
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ingestion.access import (  # noqa: E402
    UNLABELLED, AccessConfigError, Rule, labels_for, load_rules)
from app.ingestion.chunk import chunk_document  # noqa: E402
from app.ingestion.parse import ParsedDoc, _clean  # noqa: E402

RULES = [
    Rule("hr-*", ("hr",)),
    Rule("*.txt", ("public",)),
]


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "access.yaml"
    p.write_text(text, encoding="utf-8")
    return p


# --- labels_for --------------------------------------------------------------

def test_first_match_wins():
    # hr-pay.txt matches both rules; the earlier, more specific one decides
    assert labels_for("hr-pay.txt", RULES) == ["hr"]


def test_rule_order_is_the_policy():
    assert labels_for("hr-pay.txt", list(reversed(RULES))) == ["public"]


def test_unmatched_file_is_unlabelled():
    assert labels_for("board-minutes.pdf", RULES) == [UNLABELLED]


def test_no_rules_means_everything_unlabelled():
    assert labels_for("anything.txt", []) == [UNLABELLED]


def test_match_ignores_case():
    assert labels_for("HR-Pay.TXT", RULES) == ["hr"]


def test_match_uses_file_name_not_folder():
    # a folder called hr-archive must not make every file inside it "hr"
    assert labels_for(Path("data/raw/hr-archive/report.pdf"), RULES) == [UNLABELLED]
    assert labels_for(Path("data/raw/sub/hr-pay.txt"), RULES) == ["hr"]


def test_returned_tags_are_a_fresh_list():
    tags = labels_for("hr-pay.txt", RULES)
    tags.append("public")
    assert labels_for("hr-pay.txt", RULES) == ["hr"]


# --- load_rules --------------------------------------------------------------

def test_load_rules_reads_and_normalises(tmp_path):
    p = _write(tmp_path, 'rules:\n  - match: " HR-* "\n    tags: [" HR ", Finance]\n')
    assert load_rules(p) == [Rule("hr-*", ("hr", "finance"))]


def test_missing_rules_file_is_an_error(tmp_path):
    with pytest.raises(AccessConfigError, match="not found"):
        load_rules(tmp_path / "nope.yaml")


@pytest.mark.parametrize("text", [
    "rules: [unclosed",                          # not valid YAML
    "",                                          # empty file
    "rule:\n  - match: 'a'\n    tags: [x]\n",    # misspelt top-level key
    "rules:\n  - just-a-string\n",               # rule is not a mapping
    "rules:\n  - tags: [hr]\n",                  # no match
    "rules:\n  - match: '  '\n    tags: [hr]\n", # blank match
    "rules:\n  - match: 'hr-*'\n",               # no tags
    "rules:\n  - match: 'hr-*'\n    tags: []\n", # empty tags
    "rules:\n  - match: 'hr-*'\n    tags: hr\n", # tags not a list
    "rules:\n  - match: 'hr-*'\n    tags: ['hr,board']\n",  # comma breaks storage
])
def test_malformed_rules_file_is_an_error(tmp_path, text):
    with pytest.raises(AccessConfigError):
        load_rules(_write(tmp_path, text))


def test_real_access_file_labels_the_samples():
    rules = load_rules(ROOT / "data" / "access.yaml")
    assert labels_for("hr-salary-bands-2026.txt", rules) == ["hr"]
    assert labels_for("board-minutes-2026-q3.txt", rules) == ["board"]
    assert labels_for("abc-company-master-services-agreement.txt", rules) == ["public"]
    assert labels_for("EbixInc_20010515_10-Q_EX-10.3_Co-Branding Agreement.pdf", rules) == ["public"]
    assert labels_for("requirements.txt", rules) == [UNLABELLED]


# --- chunk_document carries the tags -----------------------------------------

SAMPLE = """1. Pay. Band M1 is 54,000 to 68,500 USD.

2. Review. The merit budget is 3.8 percent of base payroll for the year.

3. Offers. Offers above the band midpoint need written approval.
"""


def _doc():
    return ParsedDoc("hr_doc", "HR Doc", _clean(SAMPLE), "data/raw/hr-doc.txt")


def test_every_chunk_gets_the_document_tags():
    chunks = chunk_document(_doc(), size=80, overlap=10, access_tags=["hr"])
    assert len(chunks) > 1
    assert all(c.access_tags == ["hr"] for c in chunks)


def test_chunks_without_tags_fail_closed():
    chunks = chunk_document(_doc())
    assert chunks and all(c.access_tags == [UNLABELLED] for c in chunks)


def test_chunks_do_not_share_one_tag_list():
    tags = ["hr"]
    chunks = chunk_document(_doc(), size=80, overlap=10, access_tags=tags)
    chunks[0].access_tags.append("public")
    tags.append("board")
    assert all(c.access_tags == ["hr"] for c in chunks[1:])
