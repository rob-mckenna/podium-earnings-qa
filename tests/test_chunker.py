"""Chunker vs the ground truth (SQUAD_BOOTSTRAP.md 3.2): `podium_ground_truth` in the layout
file and the reference output `data/focus_questions.json`. The chunker must not read `podium` labels."""

import copy

import pytest

from app.ingest.chunker import chunk_layout
from app.ingest.redact import detect_internal

PLACEMAT_IDS = ["PM-CEO", "PM-CFO", "PM-HB", "PM-PS", "PM-CD"]


@pytest.fixture(scope="module")
def chunked(layout_json, executives):
    layout = copy.deepcopy(layout_json)
    return chunk_layout(layout, detect_internal(layout), executives)


@pytest.fixture(scope="module")
def blocks(chunked):
    return {b["id"]: b for b in chunked.blocks}


def _bbox_by_page(layout, indexes):
    pages: dict[int, list[float]] = {}
    for i in indexes:
        region = layout["paragraphs"][i]["boundingRegions"][0]
        xs, ys = region["polygon"][0::2], region["polygon"][1::2]
        box = pages.setdefault(region["pageNumber"], [min(xs), min(ys), max(xs), max(ys)])
        box[:] = [min(box[0], *xs), min(box[1], *ys), max(box[2], *xs), max(box[3], *ys)]
    return [
        {"page": p, "polygon": [x0, y0, x1, y0, x1, y1, x0, y1]}
        for p, (x0, y0, x1, y1) in sorted(pages.items())
    ]


def test_block_counts(blocks):
    kinds = [b["kind"] for b in blocks.values()]
    assert kinds.count("focus_question") == 26
    assert kinds.count("redirect") == 6
    assert kinds.count("if_pressed") == 30
    assert kinds.count("placemat") == 5
    assert len(blocks) == 67
    assert sorted(i for i, b in blocks.items() if b["kind"] == "placemat") == sorted(PLACEMAT_IDS)


def test_matches_layout_ground_truth_structure(layout_json, chunked, blocks):
    truth = layout_json["podium_ground_truth"]["blocks"]
    assert {b["block_id"] for b in truth} == set(blocks)
    for t in truth:
        b = blocks[t["block_id"]]
        assert b["kind"] == t["kind"], t["block_id"]
        assert b["pages"] == t["pages"], t["block_id"]
        assert b.get("parent_id") == t.get("parent_id"), t["block_id"]
        assert chunked.provenance[t["block_id"]] == t["paragraph_indexes"], t["block_id"]
        if t["kind"] in ("focus_question", "redirect"):
            assert b["placemat_ref"] == t["placemat_ref"], t["block_id"]
        if t["kind"] == "placemat":
            assert b["executive_id"] == t["executive_id"]
            assert b["links"] == t["links"], t["block_id"]


def test_internal_paragraph_attribution_matches_ground_truth(layout_json, chunked):
    truth = layout_json["podium_ground_truth"]["blocks"]
    expected = {
        t["block_id"]: t["internal_paragraph_indexes"] for t in truth if t.get("internal_paragraph_indexes")
    }
    actual: dict[str, list[int]] = {}
    for span in chunked.internal_spans:
        if span["block_id"]:
            actual.setdefault(span["block_id"], []).append(span["paragraph_index"])
    assert actual == expected
    assert sum(len(v) for v in actual.values()) == 11


def test_cover_example_is_a_document_level_internal_span(layout_json, chunked):
    unattached = [s for s in chunked.internal_spans if s["block_id"] is None]
    assert len(unattached) == 1
    cover = unattached[0]
    assert [r["page"] for r in cover["regions"]] == [1]
    assert cover["text"].startswith("Example: internal-only text looks like this.")
    assert not cover["text"].startswith("[Internal]")
    assert len(chunked.internal_spans) == 12


def test_focus_questions_match_reference_output(reference, blocks):
    for fq in reference["focus_questions"]:
        b = blocks[fq["id"]]
        assert b["kind"] == ("redirect" if fq["type"] == "redirect" else "focus_question"), fq["id"]
        assert b["parent_id"] is None
        assert b["topic"] == fq["topic"]
        assert b["section"] == fq["section"]
        assert b["pages"] == fq["pages"], fq["id"]
        assert b["speaker"] == fq["speaker"]
        assert b["executive_id"] == fq["executive_id"]
        assert b["question"] == fq["canonical_question"]
        assert b["answer_bullets"] == fq["approved_answer"], fq["id"]
        assert b["placemat_ref"] == fq["placemat_ref"]
        assert b["regions"] and all(r["page"] in fq["pages"] for r in b["regions"])


def test_if_pressed_children_match_reference_output(reference, blocks):
    seen = 0
    for fq in reference["focus_questions"]:
        for child in fq["if_pressed"]:
            seen += 1
            b = blocks[child["id"]]
            assert child["id"] == f"{fq['id']}-P{int(child['id'].rsplit('-P', 1)[1])}"
            assert b["kind"] == "if_pressed" and b["parent_id"] == fq["id"]
            assert b["trigger"] == child["trigger"]
            assert b["answer_bullets"] == child["answer"], child["id"]
            assert b["pages"] == child["pages"], child["id"]
            assert b["section"] == fq["section"] and b["speaker"] == fq["speaker"]
    assert seen == 30
    # Children are numbered in document order, 1..n, with no gaps.
    for fq in reference["focus_questions"]:
        assert [c["id"] for c in fq["if_pressed"]] == [
            f"{fq['id']}-P{n}" for n in range(1, len(fq["if_pressed"]) + 1)
        ]


def test_two_page_topics_span_both_pages(reference, blocks):
    two_page = [fq for fq in reference["focus_questions"] if len(fq["pages"]) == 2]
    assert len(two_page) == 4
    for fq in two_page:
        assert blocks[fq["id"]]["pages"] == fq["pages"]
        assert {r["page"] for r in blocks[fq["id"]]["regions"]} == set(fq["pages"])


def test_internal_notes_match_reference_output(reference, chunked):
    by_block: dict[str, list[str]] = {}
    for span in chunked.internal_spans:
        if span["block_id"]:
            by_block.setdefault(span["block_id"], []).append(span["text"])
    for fq in reference["focus_questions"]:
        assert by_block.get(fq["id"], []) == fq["internal_notes"], fq["id"]


def test_internal_text_is_never_in_any_block(chunked):
    internal = [s["text"] for s in chunked.internal_spans]
    assert len(internal) == 12
    for b in chunked.blocks:
        flat = repr(b)
        for text in internal:
            assert text not in flat, b["id"]
        assert "[Internal]" not in flat and "internal_notes" not in b


def test_placemats_match_reference_output(reference, blocks):
    for pm in reference["placemats"]:
        b = blocks[pm["id"]]
        assert b["kind"] == "placemat"
        assert b["executive_id"] == pm["executive_id"]
        assert b["topic"] == pm["title"]
        assert b["pages"] == [pm["page"]]
        assert b["answer_bullets"] == pm["key_messages"]
        assert [link["focus_question_id"] for link in b["links"]] == pm["focus_question_ids"]
        assert b["question"] is None and b["parent_id"] is None


def test_placemat_links_point_at_the_detail_pages(blocks):
    for pm_id in PLACEMAT_IDS:
        for link in blocks[pm_id]["links"]:
            assert set(link) == {"focus_question_id", "page"}
            assert blocks[link["focus_question_id"]]["pages"][0] == link["page"]


def test_every_focus_question_links_back_to_its_placemat(blocks):
    for b in blocks.values():
        if b["kind"] in ("focus_question", "redirect"):
            assert b["id"] in {link["focus_question_id"] for link in blocks[b["placemat_ref"]]["links"]}


def test_header_footer_and_page_furniture_are_dropped(chunked, layout_json):
    dropped = {"Return to Index", "Continued on next page"}
    for b in chunked.blocks:
        flat = repr(b)
        for text in dropped:
            assert text not in flat
        assert "Contoso Health (fictional)" not in flat and "Synthetic demo data" not in flat
    kept = {i for idxs in chunked.provenance.values() for i in idxs}
    for i, p in enumerate(layout_json["paragraphs"]):
        if (
            p.get("role") in ("pageHeader", "pageFooter", "pageNumber")
            or p["content"] == "Continued on next page"
        ):
            assert i not in kept


def test_regions_are_per_page_bounding_boxes_in_inches(layout_json, chunked, blocks):
    for t in layout_json["podium_ground_truth"]["blocks"]:
        expected = _bbox_by_page(layout_json, t["paragraph_indexes"])
        assert blocks[t["block_id"]]["regions"] == expected, t["block_id"]


def test_content_hash_is_stable_and_depends_on_approved_text(layout_json, executives):
    a = chunk_layout(copy.deepcopy(layout_json), detect_internal(layout_json), executives)
    b = chunk_layout(copy.deepcopy(layout_json), detect_internal(layout_json), executives)
    assert [x["content_hash"] for x in a.blocks] == [x["content_hash"] for x in b.blocks]
    edited = copy.deepcopy(layout_json)
    para = next(
        p for p in edited["paragraphs"] if p["content"].startswith("\u2022 We are guiding fiscal 2027")
    )
    para["content"] = para["content"].replace("$7.40", "$7.41")
    c = chunk_layout(edited, detect_internal(edited), executives)
    changed = [
        x["id"] for x, y in zip(a.blocks, c.blocks, strict=True) if x["content_hash"] != y["content_hash"]
    ]
    assert changed == ["FQ-001"]


def test_chunker_does_not_read_podium_labels(layout_json, executives, chunked):
    poisoned = copy.deepcopy(layout_json)
    poisoned.pop("podium_ground_truth")
    for page in poisoned["pages"]:
        page.pop("podium_kind", None)
    for i, p in enumerate(poisoned["paragraphs"]):
        p["podium"] = {"block_id": f"WRONG-{i}", "kind": "placemat", "internal": i % 2 == 0}
    again = chunk_layout(poisoned, detect_internal(poisoned), executives)
    assert again.blocks == chunked.blocks
    assert again.provenance == chunked.provenance
    assert again.internal_spans == chunked.internal_spans
    stripped = copy.deepcopy(poisoned)
    for p in stripped["paragraphs"]:
        p.pop("podium")
    assert chunk_layout(stripped, detect_internal(stripped), executives).blocks == chunked.blocks


@pytest.mark.parametrize("separator", [" \u00b7 ", ". ", " \u2022 "])
def test_placemat_link_written_with_a_heading_separator_stays_a_link(
    layout_json, executives, blocks, separator
):
    """#30 N7: a placemat topic line such as `FQ-001 · EPS guidance ... (p. 8)` is a link, not a heading."""
    import re

    layout = copy.deepcopy(layout_json)
    changed = 0
    for p in layout["paragraphs"]:
        new = re.sub(
            r"^(FQ-[A-Z0-9]+(?:-[A-Z0-9]+)*)\s{2,}(?=.*\(p\.\s*\d+\))", rf"\1{separator}", p["content"]
        )
        changed += new != p["content"]
        p["content"] = new
    assert changed >= 10
    again = {b["id"]: b for b in chunk_layout(layout, detect_internal(layout), executives).blocks}
    assert set(again) == set(blocks)
    for pm in PLACEMAT_IDS:
        assert again[pm]["links"] == blocks[pm]["links"], pm
        assert again[pm]["answer_bullets"] == blocks[pm]["answer_bullets"], pm
