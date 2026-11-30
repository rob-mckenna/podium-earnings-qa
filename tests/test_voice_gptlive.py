"""M5: gpt-live adapter (OQ-03) against a fake socket: turn inference, delegation, silence padding."""

from __future__ import annotations

import asyncio
import json
import random

import pytest

from app.models import VoiceConfig
from app.practice.figures import extract_figures
from app.rehearsal.tools import RehearsalTools
from app.rehearsal.voice_gptlive import GptLiveVoiceSession, TurnDetector
from app.retrieval.core import RetrievalCore
from tests.conftest import make_settings
from tests.rehearsal_fakes import FakeConnector, FakeSocket, drain, no_sleep, settle
from tests.test_flashcards import CORRECT
from tests.test_rehearsal_tools import Q

ENDPOINT = "https://res.openai.azure.com/openai/v1/"


# ----------------------------------------------------------------------------- turn inference


def test_without_delegation_the_turn_ends_after_1200_ms_of_input_silence():
    d = TurnDetector()
    d.on_input("What is", 1000)
    d.on_input(" the", 1300)
    assert d.poll(2499) is None
    end = d.poll(2500)
    assert end.text == "What is the" and end.delegation_id is None
    assert d.poll(9000) is None


def test_with_delegation_the_turn_ends_after_600_ms_of_input_silence():
    d = TurnDetector()
    d.on_input("Our guidance", 1000)
    d.on_delegation("item_d1", 1100)
    assert d.poll(1599) is None
    end = d.poll(1600)
    assert end.text == "Our guidance" and end.delegation_id == "item_d1"


def test_a_delegation_caps_the_wait_at_3_s_even_while_input_keeps_arriving():
    d = TurnDetector()
    d.on_delegation("item_d2", 1000)
    for t in range(1000, 3900, 200):
        d.on_input(" word", t)
    assert d.poll(3999) is None
    end = d.poll(4000)
    assert end is not None and end.delegation_id == "item_d2"


def test_no_turn_end_while_the_assistant_is_speaking():
    d = TurnDetector()
    d.on_input("Answer", 1000)
    d.on_delegation("item_d3", 1000)
    d.on_output(1550)
    assert d.poll(1700) is None
    assert d.poll(1850).text == "Answer"


def test_silence_alone_is_not_a_turn():
    d = TurnDetector()
    assert d.poll(10_000) is None
    d.on_delegation("item_d4", 0)
    assert d.poll(10_000) is None


# ----------------------------------------------------------------------------- adapter


@pytest.fixture
def setup(ingested):
    adapters, _ = ingested
    settings = make_settings(azure_openai_endpoint=ENDPOINT, gpt_live_deployment="gpt-live-1")
    tools = RehearsalTools(RetrievalCore(adapters, settings), adapters, "s1")
    persona = {"id": "AN-1", "name": "Avery Chen", "firm": "Fabrikam Securities", "opener": "Hello."}
    config = VoiceConfig(persona=persona, instructions="PERSONA PROMPT", tools=tools, provider="gpt-live")
    return adapters, settings, tools, config


class Clock:
    def __init__(self) -> None:
        self.ms = 0.0

    def __call__(self) -> float:
        return self.ms


def make(setup, sock=None, clock=None, **kw):
    _, settings, _, config = setup
    sock = sock or FakeSocket()
    connector = kw.pop("connector", None) or FakeConnector(sock)
    kw.setdefault("auto_tick", False)
    kw.setdefault("pad_silence", False)
    session = GptLiveVoiceSession(
        settings,
        config,
        connect=connector,
        token_provider=lambda: "TOKEN",
        sleep=no_sleep,
        rng=random.Random(1),
        clock=clock or Clock(),
        **kw,
    )
    return session, sock, connector


def run(coro):
    return asyncio.run(coro)


def test_starts_a_live_session_with_client_delegation(setup):
    async def go():
        session, sock, connector = make(setup)
        await session.start("AN-1")
        url, headers = connector.calls[0]
        assert url == "wss://res.openai.azure.com/openai/v1/live/sessions"
        assert headers == {"Authorization": "Bearer TOKEN"}
        [start] = sock.of_type("session.start")
        s = start["session"]
        assert s["model"] == "gpt-live-1" and s["instructions"] == "PERSONA PROMPT"
        assert s["delegation"] == {"type": "client"} and "voice" in s["audio"]["output"]
        sock.push({"type": "session.started", "session": {"id": "sess_1"}})
        [ev] = await drain(session, 1)
        assert ev.type == "session.started"
        await session.close()
        assert sock.of_type("session.close")

    run(go())


def test_browser_audio_is_forwarded_as_raw_pcm_append(setup):
    async def go():
        session, sock, _ = make(setup)
        await session.start("AN-1")
        await session.send_audio(b"\x01\x00" * 100)
        [ev] = sock.of_type("session.input_audio.append")
        import base64

        assert base64.b64decode(ev["audio"]) == b"\x01\x00" * 100
        await session.close()

    run(go())


def test_silence_is_padded_when_the_browser_sends_nothing(setup):
    async def go():
        session, sock, _ = make(setup, pad_silence=True, pad_ms=20)
        await session.start("AN-1")
        await settle(0.25)
        await session.close()
        import base64

        frames = [base64.b64decode(e["audio"]) for e in sock.of_type("session.input_audio.append")]
        assert len(frames) >= 3
        assert all(f == bytes(960) for f in frames)

    run(go())


def test_no_silence_is_padded_while_real_audio_flows(setup):
    async def go():
        session, sock, _ = make(setup, pad_silence=True, pad_ms=60)
        await session.start("AN-1")
        for _ in range(10):
            await session.send_audio(b"\x05\x00" * 480)
            await asyncio.sleep(0.02)
        await session.close()
        import base64

        frames = [base64.b64decode(e["audio"]) for e in sock.of_type("session.input_audio.append")]
        assert frames and all(f == b"\x05\x00" * 480 for f in frames)

    run(go())


def test_analyst_question_sets_the_panel_and_quiet_context_without_figure_only_commentary(setup):
    async def go():
        _, _, tools, _ = setup
        clock = Clock()
        session, sock, _ = make(setup, clock=clock)
        await session.start("AN-1")
        clock.ms = 100
        sock.push({"type": "session.output_transcript.delta", "delta": Q, "start_ms": 0, "end_ms": 500})
        await settle()
        clock.ms = 1500
        await session.tick()
        events = await drain(session, 2)
        assert [e.type for e in events] == ["transcript.final", "figures.panel"]
        assert events[0].data == {"speaker": "analyst", "text": Q}
        assert events[1].data["block_id"] == "FQ-001"
        [thinking] = sock.of_type("session.thinking.append")
        assert thinking["delegation_id"] is None and "FQ-001" in thinking["content"]
        assert len(thinking["content"]) <= 1800
        assert sock.of_type("session.commentary.append") == []
        assert tools.current_block == "FQ-001"
        await session.close()

    run(go())


def test_delegation_round_trip_grades_the_turn_and_feeds_results_back(setup):
    async def go():
        clock = Clock()
        session, sock, _ = make(setup, clock=clock)
        await session.start("AN-1")
        clock.ms = 100
        sock.push({"type": "session.output_transcript.delta", "delta": Q, "start_ms": 0, "end_ms": 500})
        await settle()
        clock.ms = 1500
        await session.tick()
        await drain(session, 2)
        clock.ms = 2000
        for i in range(0, len(CORRECT), 40):
            sock.push(
                {
                    "type": "session.input_transcript.delta",
                    "delta": CORRECT[i : i + 40],
                    "start_ms": 0,
                    "end_ms": 1,
                }
            )
        sock.push(
            {
                "type": "session.delegation.created",
                "offset_ms": 0,
                "delegation": {"id": "item_d1", "type": "delegation", "target": "client"},
            }
        )
        await settle()
        clock.ms = 2300
        await session.tick()
        assert not sock.of_type("session.commentary.append")
        clock.ms = 2700
        await session.tick()
        events = await drain(session, 2)
        assert [e.type for e in events] == ["transcript.final", "scorecard"]
        assert events[0].data == {"speaker": "executive", "text": CORRECT}
        assert events[1].data["score"] == 1.0
        [commentary] = sock.of_type("session.commentary.append")
        thinking = sock.of_type("session.thinking.append")[-1]
        assert commentary["delegation_id"] == "item_d1" and thinking["delegation_id"] == "item_d1"
        for text in (commentary["content"], thinking["content"]):
            assert len(text) <= 1800
        panel_figures = {f["text"] for f in setup[2].panel("FQ-001").data["figures"]}
        assert {f.text for f in extract_figures(commentary["content"])} <= panel_figures
        await session.close()

    run(go())


def test_an_answer_before_any_question_is_transcribed_but_not_graded(setup):
    async def go():
        clock = Clock()
        session, sock, _ = make(setup, clock=clock)
        await session.start("AN-1")
        clock.ms = 100
        sock.push(
            {"type": "session.input_transcript.delta", "delta": "Hello there", "start_ms": 0, "end_ms": 1}
        )
        await settle()
        clock.ms = 2000
        await session.tick()
        [ev] = await drain(session, 1)
        assert ev.type == "transcript.final" and ev.data["speaker"] == "executive"
        assert not sock.of_type("session.commentary.append")
        await session.close()

    run(go())


def test_history_is_replayed_as_quiet_context_after_the_session_start(setup):
    import dataclasses

    adapters, settings, tools, config = setup
    history = [
        {"role": "analyst", "text": "Thanks for taking my question on guidance.", "block_id": "FQ-001"},
        {"role": "executive", "text": "We reaffirm our range.", "block_id": "FQ-001"},
    ]

    async def go():
        session, sock, _ = make((adapters, settings, tools, dataclasses.replace(config, history=history)))
        await session.start("AN-1")
        [thinking] = sock.of_type("session.thinking.append")
        assert thinking["delegation_id"] is None and len(thinking["content"]) <= 1800
        assert "Thanks for taking my question on guidance." in thinking["content"]
        assert "We reaffirm our range." in thinking["content"]
        assert [e["type"] for e in sock.sent][:2] == ["session.start", "session.thinking.append"]
        await session.close()

    run(go())


def test_the_analyst_opens_the_call_after_session_started(setup):
    import dataclasses

    adapters, settings, tools, config = setup
    bank = [
        {
            "block_id": "FQ-001",
            "question": "Can you walk us through guidance?",
            "section": "Enterprise",
            "if_pressed": [],
        }
    ]

    async def go():
        session, sock, _ = make((adapters, settings, tools, dataclasses.replace(config, bank=bank)))
        await session.start("AN-1")
        assert not sock.of_type("session.commentary.append")
        sock.push({"type": "session.started", "session": {"id": "sess_1"}})
        await settle()
        [say] = sock.of_type("session.commentary.append")
        assert say["delegation_id"] is None
        assert "Hello." in say["content"] and "Can you walk us through guidance?" in say["content"]
        await session.close()

    run(go())


def test_the_opener_reaches_the_model_once_only_in_the_opening_commentary(setup, ingested):
    """#168: over an opening, a question, an answer and its graded commentary, only the opening commentary may
    carry the persona's opener; the session instructions and per-turn context never ask for it again."""
    import dataclasses

    from app.rehearsal.prompts import build_instructions, question_bank
    from tests.conftest import DATA_DIR

    adapters, settings, tools, config = setup
    persona = json.loads((DATA_DIR / "analyst_personas.json").read_text("utf-8"))[0]
    opener = persona["opener"]
    bank = question_bank(adapters.store, persona["focus_sections"])
    cfg = dataclasses.replace(
        config, persona=persona, bank=bank, instructions=build_instructions(persona, bank, "gpt-live")
    )

    async def go():
        clock = Clock()
        session, sock, _ = make((adapters, settings, tools, cfg), clock=clock)
        await session.start("AN-1")
        sock.push({"type": "session.started", "session": {"id": "sess_1"}})
        await settle()
        await _analyst_says(session, sock, clock, f"{opener} {Q}")
        clock.ms += 500
        sock.push({"type": "session.input_transcript.delta", "delta": CORRECT, "start_ms": 0, "end_ms": 1})
        sock.push(
            {
                "type": "session.delegation.created",
                "offset_ms": 0,
                "delegation": {"id": "item_d1", "type": "delegation", "target": "client"},
            }
        )
        await settle()
        clock.ms += 1000
        await session.tick()
        await settle()
        graded = [c for c in sock.of_type("session.commentary.append") if c["delegation_id"] == "item_d1"]
        assert graded and "next question" in graded[0]["content"]
        with_opener = [e for e in sock.sent if opener.lower() in json.dumps(e).lower()]
        assert [e["type"] for e in with_opener] == ["session.commentary.append"]
        [opening] = with_opener
        assert opening["delegation_id"] is None
        assert opening["content"].index(opener) < opening["content"].index(bank[0]["question"])
        await session.close()

    run(go())


def test_a_resumed_live_session_does_not_open_again(setup):
    import dataclasses

    adapters, settings, tools, config = setup
    history = [{"role": "analyst", "text": "Guidance?", "block_id": "FQ-001"}]

    async def go():
        session, sock, _ = make((adapters, settings, tools, dataclasses.replace(config, history=history)))
        await session.start("AN-1")
        sock.push({"type": "session.started", "session": {"id": "sess_1"}})
        await settle()
        assert not sock.of_type("session.commentary.append")
        await session.close()

    run(go())


def test_append_acks_are_not_shown_as_coach_speech(setup):
    async def go():
        session, sock, _ = make(setup)
        await session.start("AN-1")
        sock.push({"type": "session.thinking.appended"})
        sock.push({"type": "session.commentary.appended"})
        sock.push({"type": "session.usage.updated", "usage": {"seconds": 5}})
        sock.push({"type": "session.output_audio.delta", "delta": "AAAA", "start_ms": 0, "end_ms": 10})
        events = await drain(session, 1)
        assert [e.type for e in events] == ["audio"]
        await session.close()

    run(go())


def test_closed_reasons_end_the_session_or_trigger_a_reconnect(setup):
    async def expired():
        session, sock, _ = make(setup)
        await session.start("AN-1")
        sock.push({"type": "session.closed", "reason": "expired", "usage": {"seconds": 1}})
        [ev] = await drain(session, 1)
        assert ev.type == "session.closed" and ev.data["reason"] == "expired"

    async def lost():
        s1, s2 = FakeSocket(), FakeSocket()
        session, _, connector = make(setup, connector=FakeConnector(s1, s2))
        await session.start("AN-1")
        s1.push({"type": "session.closed", "reason": "connection_lost"})
        events = await drain(session, 2)
        assert [e.data.get("state") for e in events] == ["reconnecting", "reconnected"]
        assert len(s2.of_type("session.start")) == 1
        await session.close()

    run(expired())
    run(lost())


def test_maximum_duration_closes_the_session_gracefully(setup):
    async def go():
        session, sock, _ = make(setup, max_session_s=0.1)
        await session.start("AN-1")
        events = await drain(session, 1, timeout=2)
        assert events[-1].type == "session.closed" and events[-1].data["reason"] == "max_duration"
        assert sock.of_type("session.close")

    run(go())


def test_upstream_error_events_expose_only_the_code(setup):
    async def go():
        session, sock, _ = make(setup)
        await session.start("AN-1")
        sock.push(
            {
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "code": "invalid_audio",
                    "message": "secret detail 12345",
                },
            }
        )
        [ev] = await drain(session, 1)
        assert ev.type == "error" and ev.data == {"code": "invalid_audio"}
        await session.close()

    run(go())


def test_no_outbound_frame_contains_internal_only_text(setup, ingested):
    adapters, _ = ingested
    internal = []
    for b in adapters.store.list_blocks():
        internal += adapters.store.get_block(b["id"], include_internal=True).get("internal_notes", [])

    async def go():
        clock = Clock()
        session, sock, _ = make(setup, clock=clock)
        await session.start("AN-1")
        for fq in adapters.store.list_blocks(kind="focus_question"):
            clock.ms += 5000
            sock.push(
                {
                    "type": "session.output_transcript.delta",
                    "delta": fq["question"],
                    "start_ms": 0,
                    "end_ms": 1,
                }
            )
            await settle(0.01)
            clock.ms += 2000
            await session.tick()
            clock.ms += 5000
            sock.push(
                {
                    "type": "session.input_transcript.delta",
                    "delta": "We will cover that.",
                    "start_ms": 0,
                    "end_ms": 1,
                }
            )
            await settle(0.01)
            clock.ms += 2000
            await session.tick()
        await session.close()
        return json.dumps(sock.sent)

    dump = run(go())
    assert internal and not any(t in dump for t in internal)


# ----------------------------------------------------------------------------- #161 questions vs feedback


async def _analyst_says(session, sock, clock, text):
    clock.ms += 100
    sock.push({"type": "session.output_transcript.delta", "delta": text, "start_ms": 0, "end_ms": 500})
    await settle()
    clock.ms += 1500
    await session.tick()


def test_feedback_without_a_question_keeps_the_panel_and_adds_no_context(setup):
    async def go():
        _, _, tools, _ = setup
        clock = Clock()
        session, sock, _ = make(setup, clock=clock)
        await session.start("AN-1")
        await _analyst_says(session, sock, clock, Q)
        await drain(session, 2)
        thinking_before = len(sock.of_type("session.thinking.append"))
        await _analyst_says(session, sock, clock, "Thanks, that's helpful.")
        [ev] = await drain(session, 1)
        assert ev.type == "transcript.final"
        await settle()
        assert len(sock.of_type("session.thinking.append")) == thinking_before
        assert tools.current_block == "FQ-001"
        await session.close()
        assert not [e for e in [x async for x in session.events()] if e.type == "figures.panel"]

    run(go())


def test_a_reaction_then_a_follow_up_moves_the_panel_to_the_follow_up(setup):
    async def go():
        clock = Clock()
        session, sock, _ = make(setup, clock=clock)
        await session.start("AN-1")
        await _analyst_says(session, sock, clock, Q)
        await drain(session, 2)
        await _analyst_says(
            session, sock, clock, "Thanks. And what about the top versus the bottom of the range?"
        )
        events = await drain(session, 2)
        assert [e.type for e in events] == ["transcript.final", "figures.panel"]
        assert events[1].data["block_id"] == "FQ-001-P1"
        await session.close()

    run(go())
