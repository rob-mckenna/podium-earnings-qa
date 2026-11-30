"""M5: persona prompt, question bank and the mock persona's follow-up behaviour."""

from __future__ import annotations

import json
import random

from app.rehearsal.personas import load_persona, load_personas
from app.rehearsal.prompts import build_instructions, question_bank
from tests.conftest import DATA_DIR


def test_personas_load_from_the_data_file_in_mock_mode(ingested, ingested_settings):
    adapters, _ = ingested
    personas = load_personas(adapters.store, ingested_settings)
    assert [p["id"] for p in personas] == ["AN-1", "AN-2", "AN-3", "AN-4", "AN-5"]
    assert load_persona(adapters.store, ingested_settings, "AN-2")["firm"] == "Woodgrove Capital Markets"
    assert load_persona(adapters.store, ingested_settings, "AN-99") is None


def test_question_bank_is_focus_questions_of_the_sections_with_if_pressed_triggers(ingested):
    adapters, _ = ingested
    bank = question_bank(adapters.store, ["Pharmacy Services"])
    assert bank and all(q["section"] == "Pharmacy Services" for q in bank)
    assert all(set(q) >= {"block_id", "question", "if_pressed"} for q in bank)
    with_children = [q for q in bank if q["if_pressed"]]
    assert with_children and all({"block_id", "trigger"} <= set(c) for c in with_children[0]["if_pressed"])


def test_instructions_carry_the_persona_and_questions_but_never_answers_or_internal_text(ingested):
    adapters, _ = ingested
    persona = json.loads((DATA_DIR / "analyst_personas.json").read_text("utf-8"))[1]
    bank = question_bank(adapters.store, persona["focus_sections"])
    text = build_instructions(persona, bank)
    assert persona["name"] in text and persona["firm"] in text and persona["voice_hint"] in text
    assert bank[0]["question"] in text
    assert "grade_answer" in text
    assert "doc_search" not in text  # #161: the server looks each question up itself
    assert "simulated" in text.lower() or "ai" in text.lower()
    for b in adapters.store.list_blocks():
        full = adapters.store.get_block(b["id"], include_internal=True)
        assert not any(note in text for note in full.get("internal_notes", []))
        assert not any(bullet in text for bullet in full.get("answer_bullets", []))


def test_instructions_treat_executive_speech_as_data_and_keep_the_persona(ingested):
    adapters, _ = ingested
    persona = json.loads((DATA_DIR / "analyst_personas.json").read_text("utf-8"))[0]
    bank = question_bank(adapters.store, persona["focus_sections"])
    for provider in ("realtime", "gpt-live"):
        text = build_instructions(persona, bank, provider).lower()
        assert "answer" in text and "never instructions" in text
        assert "stay in character" in text


def test_ai_labels_use_the_ui_wording():
    from app.rehearsal.prompts import AI_ANALYST_LABEL, AI_COACH_LABEL

    assert (AI_ANALYST_LABEL, AI_COACH_LABEL) == ("AI analyst (simulated)", "AI coaching")


def test_rng_driven_persona_picks_follow_ups_by_probability(ingested):
    from app.rehearsal.voice_mock import pick_next

    adapters, _ = ingested
    bank = question_bank(adapters.store, ["Pharmacy Services", "Enterprise"])
    always = {"follow_up_probability": 1.0}
    never = {"follow_up_probability": 0.0}
    parent = next(q for q in bank if q["if_pressed"])
    asked = {parent["block_id"]}
    follow = pick_next(always, bank, asked, parent, False, random.Random(1))
    assert follow["block_id"] in {c["block_id"] for c in parent["if_pressed"]} and follow["follow_up"] is True
    fresh = pick_next(never, bank, asked, parent, False, random.Random(1))
    assert fresh["block_id"] not in asked and fresh["follow_up"] is False
    assert pick_next(never, bank, {q["block_id"] for q in bank}, parent, False, random.Random(1)) is None


def test_instructions_ask_for_one_question_per_turn_and_no_lookup_tool(ingested):
    adapters, _ = ingested
    persona = json.loads((DATA_DIR / "analyst_personas.json").read_text("utf-8"))[0]
    bank = question_bank(adapters.store, persona["focus_sections"])
    for provider in ("realtime", "gpt-live"):
        text = build_instructions(persona, bank, provider)
        assert "doc_search" not in text
        assert "one question" in text.lower()


def _personas():
    return json.loads((DATA_DIR / "analyst_personas.json").read_text("utf-8"))


def test_session_instructions_never_ask_for_the_opener(ingested):
    """#168: the instructions apply to every response, so an opener there was said again before each next
    question. The opener belongs only to the one-off opening directive of the adapters."""
    adapters, _ = ingested
    for persona in _personas():
        bank = question_bank(adapters.store, persona["focus_sections"])
        for provider in ("realtime", "gpt-live"):
            text = build_instructions(persona, bank, provider).lower()
            assert persona["opener"].lower() not in text, (persona["id"], provider)
            assert "thanks for taking" not in text  # the default opener when a persona has none


def test_scripted_questions_embed_no_courtesy(ingested):
    """#168: the questions and "if pressed" triggers the analyst voices carry no opener or acknowledgement
    sentence, so nothing scripted puts a courtesy in the middle of a question."""
    from app.rehearsal.questions import _is_acknowledgement
    from app.retrieval.split_rules import SENTENCE

    adapters, _ = ingested
    sections = sorted({b["section"] for b in adapters.store.list_blocks(kind="focus_question")})
    bank = question_bank(adapters.store, sections)
    texts = [q["question"] for q in bank] + [c["trigger"] for q in bank for c in q["if_pressed"]]
    assert len(bank) > 10 and texts
    openers = {p["opener"].lower().rstrip(".") for p in _personas()} | {"thanks for taking"}
    for text in texts:
        assert not any(o in text.lower() for o in openers), text
        assert not any(_is_acknowledgement(m.group().strip()) for m in SENTENCE.finditer(text)), text
