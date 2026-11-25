import asyncio
import random

import pytest

from app.adapters.factory import Adapters, build_adapters
from app.adapters.protocols import (
    Coach,
    DocumentIntelligence,
    Embedder,
    Grader,
    KeyPointExtractor,
    Picker,
    Retriever,
    Splitter,
    Store,
    Transcriber,
    VoiceProvider,
    VoiceSession,
)
from app.models import Candidate, KeyPoint, PointVerdict, SearchContext
from app.practice.figures import extract_figures
from tests.conftest import make_settings


@pytest.fixture(scope="module")
def mock():
    return build_adapters(make_settings())


def test_factory_returns_mock_adapters_satisfying_protocols(mock: Adapters):
    assert isinstance(mock.picker, Picker)
    assert isinstance(mock.splitter, Splitter)
    assert isinstance(mock.grader, Grader)
    assert isinstance(mock.coach, Coach)
    assert isinstance(mock.keypoints, KeyPointExtractor)
    assert isinstance(mock.embedder, Embedder)
    assert isinstance(mock.di, DocumentIntelligence)
    assert isinstance(mock.store, Store)
    assert isinstance(mock.transcriber, Transcriber)
    assert isinstance(mock.voice, VoiceProvider)
    assert isinstance(mock.voice.open_session(), VoiceSession)
    for r in mock.retrievers.values():
        assert isinstance(r, Retriever)


def test_factory_azure_adapters_satisfy_protocols_and_fail_fast_when_unconfigured():
    a = build_adapters(make_settings(mock_azure=False, auth_mode="easyauth"))
    assert isinstance(a.embedder, Embedder) and isinstance(a.store, Store)
    assert all(isinstance(r, Retriever) for r in a.retrievers.values())
    with pytest.raises(RuntimeError, match="SEARCH_ENDPOINT"):
        a.retriever("search").search("q", 5)
    with pytest.raises(RuntimeError, match="FOUNDRY_ACCOUNT_ENDPOINT"):
        a.di.analyze_layout(b"")


def test_azure_modules_not_imported_in_mock_mode():
    import subprocess
    import sys

    code = (
        "import sys\n"
        "from app.adapters.factory import build_adapters\n"
        "from app.config import Settings\n"
        "build_adapters(Settings(_env_file=None, mock_azure=True, auth_mode='mock'))\n"
        "bad = [m for m in sys.modules if m.startswith(('azure.', 'openai', 'psycopg'))]\n"
        "sys.exit(1 if bad else 0)\n"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_embedder_is_deterministic_normalised_and_discriminative(mock: Adapters):
    e = mock.embedder
    a1, a2, b = e.embed(["medical cost ratio guidance", "medical cost ratio guidance", "store closures plan"])
    assert a1 == a2 and len(a1) == e.dimensions == 1536
    assert sum(x * x for x in a1) == pytest.approx(1.0)
    dot = lambda u, v: sum(x * y for x, y in zip(u, v, strict=True))  # noqa: E731
    assert dot(a1, b) < 0.5


def test_di_mock_reads_layout(mock: Adapters):
    layout = mock.di.analyze_layout(b"%PDF")
    assert len(layout["paragraphs"]) == 584
    assert sum(1 for s in layout["styles"] if s.get("backgroundColor")) == 12


def test_search_exact_synonym_and_determinism(mock: Adapters):
    r = mock.retriever("search")
    q = "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?"
    top = r.search(q, 5)
    assert top[0].block_id == "FQ-001" and top[0].score > 0.9
    assert top == r.search(q, 5) and len(top) <= 5
    assert len({c.block_id for c in top}) == len(top)
    assert all(0 < c.score <= 1 for c in top)
    syn = r.search("Was the fourth-quarter MCR in line with expectations?", 5)
    assert "FQ-003" in {c.block_id for c in syn}


def test_search_context_boosts_children(mock: Adapters):
    r = mock.retriever("search")
    q = "What would put you at the low end of the EPS guide?"
    plain = {c.block_id: c.score for c in r.search(q, 10)}
    ctx = {c.block_id: c.score for c in r.search(q, 10, SearchContext("FQ-001"))}
    child = next(b for b in ctx if b.startswith("FQ-001-P"))
    assert ctx[child] >= plain.get(child, 0)


def test_picker_takes_top_candidate_with_score_as_confidence(mock: Adapters):
    cands = [Candidate("FQ-002", 0.4), Candidate("FQ-001", 0.8)]
    res = mock.picker.pick("q", cands)
    assert (res.block_id, res.confidence) == ("FQ-001", 1.0)  # clear winner is lifted by 0.2
    assert mock.picker.pick("q", [Candidate("FQ-002", 0.75), Candidate("FQ-001", 0.8)]).confidence == 0.8
    assert mock.picker.pick("q", []).block_id is None


def test_splitter_multi_part_spans_are_substrings(mock: Adapters):
    text = (
        "Thanks for taking the question. What drove the MBR, and how should we think about DCP? "
        "Also, any update on 340B?"
    )
    parts = mock.splitter.split(text)
    assert len(parts) == 3
    for p in parts:
        assert text[p.start : p.end] == p.text
    assert mock.splitter.split("Tell me about guidance")[0].text == "Tell me about guidance"
    assert mock.splitter.split("   ") == []


def test_grader_verdicts_and_quotes_are_verbatim(mock: Adapters):
    kps = [
        KeyPoint("K1", "Adjusted EPS guidance of 7.40 to 7.60"),
        KeyPoint("K2", "Share repurchases of 2.0 billion"),
    ]
    answer = "We guide adjusted EPS to 7.40 to 7.60 for next year. Nothing else."
    v = {x.key_point_id: x for x in mock.grader.grade(kps, answer)}
    assert v["K1"].verdict == "covered" and v["K1"].evidence_quote in answer
    assert v["K2"].verdict == "missing" and v["K2"].evidence_quote == ""
    assert mock.grader.grade(kps, answer) == mock.grader.grade(kps, answer)
    tips = mock.coach.coach("FQ-001", list(v.values()))
    assert len(tips) == 1 and tips[0].generated and tips[0].cites[0]["block_id"] == "FQ-001"


def test_mock_coach_tips_name_topic_and_page_but_never_key_point_text_or_figures(mock: Adapters):
    kps = [
        KeyPoint("K1", "Adjusted EPS guidance of $7.40 to $7.60", figures=("$7.40", "$7.60")),
        KeyPoint("K2", "Share repurchases of $2.0 billion", figures=("$2.0 billion",)),
        KeyPoint("K3", "Medical benefit ratio of 87.0% to 87.5%", figures=("87.0%", "87.5%")),
    ]
    verdicts = [
        PointVerdict("K1", "missing", ""),
        PointVerdict("K2", "partial", "repurchases"),
        PointVerdict("K3", "incorrect", "ratio of 90%"),
    ]
    tips = mock.coach.coach("FQ-001", verdicts, kps, [34, 35], topic="FY2027 EPS guidance")
    assert len(tips) == 3
    for tip in tips:
        assert "FY2027 EPS guidance" in tip.tip and "page 34" in tip.tip
        assert tip.cites == ({"block_id": "FQ-001", "page": 34},)
        assert not extract_figures(tip.tip.replace("page 34", ""))
        for kp in kps:
            assert kp.text.lower() not in tip.tip.lower()
            assert not any(f in tip.tip for f in kp.figures)
    no_topic = mock.coach.coach("FQ-001", verdicts[:1], kps, [8])
    assert no_topic and not extract_figures(no_topic[0].tip) and kps[0].text not in no_topic[0].tip


def test_keypoints_use_reference_and_fall_back(mock: Adapters):
    ref = mock.keypoints.extract("FQ-001", [])
    assert ref[0].id == "FQ-001-KP1" and ref[0].source == "reference"
    fb = mock.keypoints.extract("NOPE", ["a", "b"])
    assert [k.id for k in fb] == ["NOPE-KP1", "NOPE-KP2"]


def test_store_hides_internal_text_unless_requested(mock: Adapters):
    s = build_adapters(make_settings()).store
    s.put_blocks([{"id": "B1", "kind": "focus_question", "section": "S"}], {"B1": ["[Internal] secret"]})
    assert "internal_notes" not in s.get_block("B1")
    assert s.get_block("B1", include_internal=True)["internal_notes"] == ["[Internal] secret"]
    assert s.get_block("missing") is None
    assert [b["id"] for b in s.list_blocks(section="S")] == ["B1"]
    assert s.list_blocks(kind="redirect") == []


def test_transcriber_returns_typed_text(mock: Adapters):
    assert mock.transcriber.transcribe(b"", "audio/wav", hint_text="hello") == "hello"
    assert mock.transcriber.transcribe(b" typed question ", "text/plain") == "typed question"


def test_mock_voice_session_round_trip(mock: Adapters):
    async def run():
        s = mock.voice.open_session()
        await s.start("AN-1")
        await s.send_audio(b"\x00\x01")
        await s.send_text("hi")
        await s.close()
        return [e.type async for e in s.events()]

    assert asyncio.run(run()) == ["session.started", "transcript.final"]


def test_retry_helper_caps_retries_and_passes_timeout():
    from app.resilience import retry_call

    calls = []

    def flaky(timeout):
        calls.append(timeout)
        raise ConnectionError("boom")

    sleeps = []
    with pytest.raises(ConnectionError):
        retry_call(flaky, name="t", timeout_s=3, retries=10, sleep=sleeps.append, rng=random.Random(1))
    assert calls == [3, 3, 3] and len(sleeps) == 2

    ok = iter([ConnectionError(), "fine"])

    def recovers(timeout):
        v = next(ok)
        if isinstance(v, Exception):
            raise v
        return v

    assert retry_call(recovers, name="t", sleep=lambda s: None) == "fine"


class _Busy(Exception):
    status_code = 503
    response = type("R", (), {"status_code": 503, "headers": {"retry-after": "10"}})()


@pytest.mark.parametrize(("name", "timeout"), [("search.query", 2.5), ("openai.chat.pick", 6.0)])
def test_live_budget_caps_attempt_timeout_retries_and_retry_after(name, timeout):
    from app.resilience import LIVE_BUDGET, call_budget, retry_call

    def busy(t):
        calls.append(t)
        raise _Busy()

    calls, sleeps = [], []
    with call_budget(LIVE_BUDGET), pytest.raises(_Busy):
        retry_call(busy, name=name, timeout_s=30, sleep=sleeps.append)
    assert calls == [timeout, timeout] and len(sleeps) == 1 and 0 <= sleeps[0] <= 1.0

    calls, sleeps = [], []
    with pytest.raises(_Busy):
        retry_call(busy, name=name, timeout_s=30, sleep=sleeps.append)
    assert calls == [30, 30, 30] and sleeps == [10.0, 10.0]  # outside live: unchanged


def test_async_retry_helper_times_out_and_retries():
    from app.resilience import aretry_call

    attempts = []

    async def slow():
        attempts.append(1)
        await asyncio.sleep(1)

    async def no_sleep(_):
        return None

    with pytest.raises(TimeoutError):
        asyncio.run(aretry_call(slow, name="t", timeout_s=0.01, sleep=no_sleep))
    assert len(attempts) == 3
