"""Chunker on a real Document Intelligence AnalyzeResult (prebuilt-layout, 2024-11-30) of the sample PDF.

`tests/fixtures/di_layout_real.json` is trimmed to the fields the ingest reads. Real DI output differs from the
hand-made mock layout: heading roles vary (sectionHeading/title/none), the middle dot is read as "." or "·",
bullets come back as "." or "·", `Section:` and `Speaker:` can share a paragraph, placemat titles use a hyphen
and carry the subtitle, and several placemat links share one paragraph. Text may also carry OCR slips ("AI" as
"Al"), so text is compared by similarity while structure is compared exactly.
"""

import json
from difflib import SequenceMatcher
from pathlib import Path

import pytest

from app.ingest.chunker import chunk_layout
from app.ingest.redact import detect_internal

FIXTURE = Path(__file__).parent / "fixtures" / "di_layout_real.json"
MISSING_BEFORE_FIX = {
    "FQ-012",
    "FQ-014",
    "FQ-015",
    "FQ-017",
    "FQ-018",
    "FQ-019",
    "FQ-022",
    "FQ-024",
    "FQ-025",
}


@pytest.fixture(scope="module")
def real_layout():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def chunked(real_layout, executives):
    return chunk_layout(real_layout, detect_internal(real_layout), executives)


@pytest.fixture(scope="module")
def blocks(chunked):
    return {b["id"]: b for b in chunked.blocks}


def _similar(a, b):
    return SequenceMatcher(None, a or "", b or "").ratio() >= 0.9


def test_block_counts_and_ids(reference, blocks):
    kinds = [b["kind"] for b in blocks.values()]
    assert kinds.count("focus_question") == 26
    assert kinds.count("redirect") == 6
    assert kinds.count("if_pressed") == 30
    assert kinds.count("placemat") == 5
    assert len(blocks) == 67
    assert MISSING_BEFORE_FIX <= set(blocks)
    assert "FQ-R05" in blocks
    assert {i for i, b in blocks.items() if b["kind"] == "placemat"} == {
        "PM-CEO",
        "PM-CFO",
        "PM-HB",
        "PM-PS",
        "PM-CD",
    }
    expected = {fq["id"] for fq in reference["focus_questions"]}
    expected |= {c["id"] for fq in reference["focus_questions"] for c in fq["if_pressed"]}
    expected |= {pm["id"] for pm in reference["placemats"]}
    assert set(blocks) == expected


def test_focus_questions_structure_matches_reference(reference, blocks):
    for fq in reference["focus_questions"]:
        b = blocks[fq["id"]]
        assert b["kind"] == ("redirect" if fq["type"] == "redirect" else "focus_question"), fq["id"]
        assert b["section"] == fq["section"], fq["id"]
        assert b["speaker"] == fq["speaker"], fq["id"]
        assert b["executive_id"] == fq["executive_id"], fq["id"]
        assert b["placemat_ref"] == fq["placemat_ref"], fq["id"]
        assert b["pages"] == fq["pages"], fq["id"]
        assert _similar(b["topic"], fq["topic"]), fq["id"]
        assert _similar(b["question"], fq["canonical_question"]), fq["id"]
        assert len(b["answer_bullets"]) == len(fq["approved_answer"]), fq["id"]
        for got, want in zip(b["answer_bullets"], fq["approved_answer"], strict=True):
            assert _similar(got, want), fq["id"]


def test_if_pressed_children_match_reference(reference, blocks):
    for fq in reference["focus_questions"]:
        for child in fq["if_pressed"]:
            b = blocks[child["id"]]
            assert b["parent_id"] == fq["id"] and b["kind"] == "if_pressed"
            assert b["pages"] == child["pages"], child["id"]
            assert _similar(b["trigger"], child["trigger"]), child["id"]
            assert len(b["answer_bullets"]) == len(child["answer"]), child["id"]


def test_placemats_match_reference(reference, blocks):
    for pm in reference["placemats"]:
        b = blocks[pm["id"]]
        assert b["executive_id"] == pm["executive_id"]
        assert b["pages"] == [pm["page"]]
        assert _similar(b["topic"], pm["title"]), pm["id"]
        assert len(b["answer_bullets"]) == len(pm["key_messages"]), pm["id"]
        assert [lk["focus_question_id"] for lk in b["links"]] == pm["focus_question_ids"], pm["id"]


def test_internal_detection_counts_hold_on_real_layout(real_layout, chunked):
    assert detect_internal(real_layout).method == "style"
    assert len(chunked.internal_spans) == 12
    assert sum(1 for s in chunked.internal_spans if s["block_id"]) == 11
    internal = [s["text"] for s in chunked.internal_spans if s["text"]]
    for b in chunked.blocks:
        flat = repr(b)
        assert all(t not in flat for t in internal), b["id"]
