"""M4 hardening after the Azure eval: ingest robustness, CLI errors, eval modes, missing vs partial."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from app.adapters.azure_grading import AzureKeyPointExtractor
from app.adapters.factory import build_adapters
from app.adapters.postgres import Database, PostgresStore
from app.ingest.pipeline import ingest_collateral
from app.models import KeyPoint, PointVerdict
from app.practice import grading_eval
from app.practice.grading import apply_guards
from tests.conftest import make_settings
from tests.test_azure_adapters import _FakePool, az_settings

GOOD = json.dumps({"key_points": [{"text": "Leverage was 3.1 times", "required": True}]})


class _SeqChat:
    def __init__(self, *contents, finish="stop"):
        self.contents, self.calls, self.finish = list(contents), 0, finish
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        content = self.contents[min(self.calls, len(self.contents) - 1)]
        self.calls += 1
        message = SimpleNamespace(content=content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=self.finish)])


def _extractor(chat):
    return AzureKeyPointExtractor(az_settings(), chat)


def test_extractor_retries_invalid_output_within_the_retry_budget():
    chat = _SeqChat("not json", "", GOOD)
    assert [k.text for k in _extractor(chat).extract("FQ-9", ["x"])] == ["Leverage was 3.1 times"]
    assert chat.calls == 3


def test_extractor_gives_up_after_two_retries():
    chat = _SeqChat("not json")
    with pytest.raises(ValueError):
        _extractor(chat).extract("FQ-9", ["x"])
    assert chat.calls == 3


def test_truncated_reasoning_response_is_retried_not_parsed():
    chat = _SeqChat(GOOD[:10], GOOD, finish="length")
    with pytest.raises(ValueError):
        _extractor(chat).extract("FQ-9", ["x"])
    assert chat.calls == 3


class _FailsFor:
    def __init__(self, inner, failing):
        self.inner, self.failing = inner, failing

    def extract(self, block_id, answer_bullets):
        if block_id == self.failing:
            raise ValueError("secret answer text")
        return self.inner.extract(block_id, answer_bullets)


def test_failed_extraction_skips_that_block_and_keeps_ingesting(pdf_bytes, caplog):
    settings = make_settings()
    adapters = build_adapters(settings)
    adapters.keypoints = _FailsFor(adapters.keypoints, "FQ-003")
    with caplog.at_level(logging.WARNING):
        report = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    assert report.status == "ingested"
    assert adapters.store.list_key_points("FQ-003") == []
    assert adapters.store.list_key_points("FQ-001")
    warnings = " ".join(r.getMessage() for r in caplog.records)
    assert "FQ-003" in warnings and "secret" not in warnings


def test_ingest_cli_error_names_class_and_stage_without_content(monkeypatch, capsys):
    from app.adapters.azure_grading import parse_extract
    from app.config import get_settings
    from app.ingest import __main__ as cli

    def boom(*_a, **_k):
        parse_extract("secret answer text", "FQ-1")

    monkeypatch.setenv("MOCK_AZURE", "true")
    monkeypatch.setattr(cli, "ingest_collateral", boom)
    get_settings.cache_clear()
    assert cli.main([]) == 1
    err = capsys.readouterr().err
    assert "ValueError" in err and "parse_extract" in err and "secret" not in err
    get_settings.cache_clear()


def _kp(text, figures=()):
    return KeyPoint("B-KP1", text, True, tuple(figures))


def test_partial_without_a_shared_content_word_is_missing():
    answer = "Our outlook and pricing already reflect that trend."
    kp = _kp("No moderation in utilization assumed")
    verdict = PointVerdict("B-KP1", "partial", "Our outlook and pricing already reflect that trend.")
    assert apply_guards([kp], [verdict], answer)[0].verdict == "missing"


def test_partial_sharing_a_content_word_stays_partial():
    answer = "We expect utilization to stay elevated."
    verdict = PointVerdict("B-KP1", "partial", "utilization to stay elevated")
    assert (
        apply_guards([_kp("No moderation in utilization assumed")], [verdict], answer)[0].verdict == "partial"
    )


def test_shared_number_or_year_alone_is_not_overlap():
    answer = "That is a payment year 2027 number."
    verdict = PointVerdict("B-KP1", "partial", "payment year 2027")
    assert apply_guards([_kp("Improvement fully reflected in 2027 guidance")], [verdict], answer)[
        0
    ].verdict == ("missing")


def test_covered_paraphrase_without_a_shared_content_word_is_capped_at_partial():
    # #34 L1 (Rob): a `covered` on a point without figures needs content-word overlap, like `partial` does.
    # A paraphrase with no shared word is the accepted cost: it is partial, never missing.
    answer = "We make money at a healthy clip."
    verdict = PointVerdict("B-KP1", "covered", answer)
    assert apply_guards([_kp("Margin expansion continues")], [verdict], answer)[0].verdict == "partial"


class _CountingGrader:
    def __init__(self):
        self.calls = 0

    def grade(self, key_points, answer_text):
        self.calls += 1
        return [PointVerdict(kp.id, "missing") for kp in key_points]


def test_eval_azure_mode_is_serial_and_reports_grader(monkeypatch, capsys, tmp_path):
    grader = _CountingGrader()
    monkeypatch.setattr(grading_eval, "_azure_grader", lambda: grader)
    out = tmp_path / "eval.json"
    assert grading_eval.main(["--azure", "--out", str(out)]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["grader"] == "_CountingGrader" and summary["answers"] == grader.calls == 60
    saved = json.loads(out.read_text("utf-8"))
    assert saved["rows"] and "elapsed_s" in saved


def test_eval_defaults_to_mock_and_passes(capsys):
    assert grading_eval.main([]) == 0
    assert json.loads(capsys.readouterr().out)["grader"] == "MockGrader"


def test_review_column_is_ensured_once_before_key_point_reads():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    store.list_key_points("FQ-1")
    store.list_key_points("FQ-1")
    alters = [s for s, _ in pool.conn.statements if "ADD COLUMN IF NOT EXISTS reviewed_at" in s]
    assert len(alters) == 1
    sql = [s for s, _ in pool.conn.statements]
    alter = next(i for i, s in enumerate(sql) if "ADD COLUMN IF NOT EXISTS reviewed_at" in s)
    assert alter < next(i for i, s in enumerate(sql) if "FROM key_point" in s)
