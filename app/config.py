"""Runtime configuration (SQUAD_BOOTSTRAP.md section 8). All values come from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Role = Literal["Executive", "IR", "Admin"]
ROLES: tuple[str, ...] = ("Executive", "IR", "Admin")

REPO_ROOT = Path(__file__).resolve().parent.parent

MAX_RETENTION_DAYS = 36500
PICK_REASONING_EFFORTS: tuple[str, ...] = ("", "low", "medium", "high")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    mock_azure: bool = False
    auth_mode: Literal["easyauth", "mock"] = "easyauth"
    mock_role: Role = "Executive"

    azure_tenant_id: str = ""
    foundry_account_endpoint: str = ""
    azure_openai_endpoint: str = ""
    foundry_project_endpoint: str = ""

    chat_deployment: str = "gpt-5.6-luna"
    embedding_deployment: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    voice_deployment: str = ""
    transcribe_deployment: str = ""
    realtime_transcribe_deployment: str = ""
    gpt_live_deployment: str = ""
    voice_provider: Literal["realtime", "gpt-live"] = "realtime"
    # Entra scope for the voice WebSockets. Defaults to the scope the app's other Foundry calls use; the docs
    # are split between this and https://ai.azure.com/.default (see the M5 decision note).
    voice_token_scope: str = "https://cognitiveservices.azure.com/.default"
    rehearsal_max_session_s: float = 1800.0
    rehearsal_resume_grace_s: float = 60.0
    # practice_attempt, rehearsal_session, rehearsal_turn and non-eval match_log rows older than this are
    # purged (app.retention). 30 days for the demo; production retention is set by the customer's IR/Legal.
    attempt_retention_days: int = 30
    # WebSocket guard (app.ws_guard), applied to every app WebSocket: per-frame cap (close 1009), frame and
    # byte rate caps (close 1013), application heartbeat interval (0 = off) and extra allowed Origins
    # (comma-separated; WEBSITE_HOSTNAME, or the request host when that is unset, is always allowed).
    ws_max_frame_bytes: int = 1 << 20
    ws_max_frames_per_s: float = 50.0
    ws_frame_burst: int = 100
    ws_max_bytes_per_s: int = 512 * 1024
    ws_heartbeat_s: float = 20.0
    ws_allowed_origins: str = ""
    # Live call assist (M6 S2, app.live): silence that closes an analyst question, the per-segment partial
    # rate limit, and the session cap (then `ended`).
    live_question_end_silence_ms: int = 700
    live_partial_min_interval_ms: int = 250
    live_max_session_s: int = 7200
    # Live transport (M6 S3, app.live.api): `/ws/live/{id}` socket caps per session (both streams; the last
    # LIVE_IR_RESERVED_VIEWERS slots are kept for role=ir) and per user, the viewers.updated merge window, and
    # the per-endpoint inbound caps passed to the WebSocket guard (they can only lower the WS_* values).
    live_max_viewers: int = 10
    live_ir_reserved_viewers: int = 2
    live_max_sockets_per_user: int = 3
    live_viewers_coalesce_ms: int = 1000
    live_ws_max_frame_bytes: int = 4096
    live_ws_max_frames_per_s: float = 10.0
    # `/select` requests per second per user (OID) per session, burst twice that; over it is 429 (§7).
    live_select_max_per_s: float = 5.0
    # Microphone mode (M6 S4, app.live.mic): `/ws/live/{id}/audio` inbound caps passed to the guard (they can
    # only lower the WS_* values), and the app's own commits (gpt-realtime-whisper has no server VAD): at each
    # pause of at least LIVE_MIC_COMMIT_SILENCE_MS, and forced after LIVE_MIC_FORCE_COMMIT_MS without one.
    live_audio_max_frame_bytes: int = 65536
    live_audio_max_frames_per_s: float = 50.0
    live_mic_commit_silence_ms: int = 700
    live_mic_force_commit_ms: int = 3000
    # M6 option D (Rob): while the model splitter runs on a live question, answer part 0 on guesses of its
    # text; a guess's answer is used only if the split's part 0 has the same words (app.retrieval.speculate).
    # Off by default since the M6 Azure re-run 2 (J + D missed the gate and D added a confident wrong answer).
    live_speculative_part0: bool = False
    # M7 eval (D2, app.eval.core): chat calls per minute an eval run may make (retrieval and grading suites
    # only, paced outside the timed region; the live suite is never paced), the run timeout (then
    # `interrupted`) and the repeats POST /api/eval/run uses when it omits them (1-10).
    eval_max_chat_per_min: int = 40
    eval_run_timeout_s: int = 14400
    eval_default_repeats: int = 1
    speech_diarization_enabled: bool = False
    speech_resource_id: str = ""

    search_endpoint: str = ""
    search_index: str = "podium-collateral"
    search_synonym_map: str = "podium-synonyms"

    pghost: str = ""
    pgdatabase: str = "podium"
    pguser: str = ""
    pgport: int = 5432
    pgsslmode: str = "require"

    retriever: Literal["search", "pgvector"] = "search"
    match_confidence_threshold: float = 0.70
    candidate_top_k: int = 5
    # reasoning_effort sent on the candidate pick call only (M6 PR F, Rob); empty = not sent (deployment
    # default). The splitter never sends it. App Service and .env.example set it empty; `low` is suspended
    # (E-114 confident wrong 4/7 with `low` in the 7-run cause check, 0/7 unset; SQUAD_BOOTSTRAP.md 8).
    pick_reasoning_effort: str = ""
    # E-116 (Rob option A, exception to #76 R2b; approved by Rob): the first part of a multi-part
    # question that names no topic of its own is SEARCHED with the topic words of a preamble the splitter
    # dropped ("On medical cost, was the 88.9 in line with plan?"). Its text and picker are unchanged; guard 1
    # does not swap to a parent that only the carry brought into the candidates (Rob option 1).
    # false = R2b: the first part is never carried.
    topic_carry_part0: bool = True
    # Guard 1: an if-pressed child must beat its own parent by this retrieval score when no context block.
    # Per retriever, in each retriever's own score units. search = semantic reranker score / 4, so 0.25 is one
    # documented relevance band (learn.microsoft.com/azure/search/semantic-search-overview); pgvector scores
    # sit within a few hundredths of each other, so 0.10 already covers its spread (#47).
    child_over_parent_margin_search: float = 0.25
    child_over_parent_margin_pgvector: float = 0.10
    # Guard 2: abstain when another family is within the margin (0 = off); min score 0 = off.
    min_retrieval_score: float = 0.0
    family_margin_search: float = 0.0
    # pgvector 0.005 (M6, Rob): below SIM-A Q1's 0.0095 family gap; still abstains when another family leads.
    family_margin_pgvector: float = 0.005
    # #65 (D3): label an answer "low retrieval support" (IR/Admin only) when its block's retrieval score is
    # below this floor. No effect on confidence or abstain. search: 0.50 = semantic reranker score 2.0, the
    # documented "somewhat relevant" band (learn.microsoft.com/azure/search/semantic-search-overview). It is
    # a "check before confirming" hint, not a right/wrong split: in the #76 R2 Azure eval one wrong answer
    # scored 0.448 (flagged) and another 0.548 (not flagged), and 17 of 125 correct answers scored below 0.50.
    # pgvector (RRF, 1.0 = first in both legs): when both legs return results, a block only one of them found
    # scores at most 0.5, so below 0.60 means one leg only or ranked ~40th or lower in both (R2: lowest
    # correct 0.650). Tester re-derives both floors from labelled data in M7.
    low_retrieval_floor_search: float = 0.50
    low_retrieval_floor_pgvector: float = 0.60
    # Topic tiebreak: a topic-matching candidate this close in score replaces a non-matching pick.
    topic_score_window: float = 0.15
    # AI coaching tips: approved_only drops tips with figures not in the block; drop_all drops any figure tip.
    coaching_figure_policy: Literal["approved_only", "drop_all"] = "approved_only"
    collateral_pdf: str = "data/focus_questions.pdf"
    ingest_on_startup: bool = False
    page_image_dpi: int = 110

    applicationinsights_connection_string: str = ""
    otel_service_name: str = "podium"

    # true sends the CSP as Content-Security-Policy-Report-Only (browser logs violations, blocks nothing).
    csp_report_only: bool = False
    # Set by App Service; when present it names the CSP `wss://` host instead of the request Host header.
    website_hostname: str = ""

    scm_do_build_during_deployment: bool = True
    pip_index_url: str = ""

    # Not in section 8: where the synthetic data lives (mock DI, mock search, key-point reference).
    data_dir: str = "data"

    @field_validator("attempt_retention_days", mode="before")
    @classmethod
    def _retention_days(cls, value: object) -> int:
        """Whole days only: no silent fallback, rounding or bool-as-int."""
        whole = (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, str) and value.strip().isdigit()
        )
        if not whole or not 1 <= int(value) <= MAX_RETENTION_DAYS:  # type: ignore[arg-type]
            raise ValueError(
                f"ATTEMPT_RETENTION_DAYS must be a whole number of days from 1 to {MAX_RETENTION_DAYS}"
            )
        return int(value)  # type: ignore[arg-type]

    @field_validator("pick_reasoning_effort", mode="before")
    @classmethod
    def _pick_reasoning_effort(cls, value: object) -> str:
        """'none' and 'minimal' are refused: 'none' gave confident wrong picks in the M6 A/B."""
        effort = value.strip().lower() if isinstance(value, str) else value
        if effort not in PICK_REASONING_EFFORTS:
            raise ValueError("PICK_REASONING_EFFORT must be low, medium, high or empty (not none or minimal)")
        return effort  # type: ignore[return-value]

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        if self.auth_mode == "mock" and not self.mock_azure:
            raise ValueError("AUTH_MODE=mock is only allowed when MOCK_AZURE=true")
        if not 0.0 <= self.match_confidence_threshold <= 1.0:
            raise ValueError("MATCH_CONFIDENCE_THRESHOLD must be between 0 and 1")
        if self.candidate_top_k < 1:
            raise ValueError("CANDIDATE_TOP_K must be >= 1")
        for name in ("ws_max_frame_bytes", "ws_max_frames_per_s", "ws_frame_burst", "ws_max_bytes_per_s"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name.upper()} must be > 0")
        if self.ws_heartbeat_s < 0:
            raise ValueError("WS_HEARTBEAT_S must be >= 0")
        for name in ("live_question_end_silence_ms", "live_max_session_s"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name.upper()} must be > 0")
        if self.live_partial_min_interval_ms < 0:
            raise ValueError("LIVE_PARTIAL_MIN_INTERVAL_MS must be >= 0")
        for name in (
            "live_max_viewers",
            "live_max_sockets_per_user",
            "live_ws_max_frame_bytes",
            "live_ws_max_frames_per_s",
            "live_select_max_per_s",
            "live_audio_max_frame_bytes",
            "live_audio_max_frames_per_s",
            "live_mic_commit_silence_ms",
            "live_mic_force_commit_ms",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name.upper()} must be > 0")
        if self.live_mic_force_commit_ms < self.live_mic_commit_silence_ms:
            raise ValueError("LIVE_MIC_FORCE_COMMIT_MS must be >= LIVE_MIC_COMMIT_SILENCE_MS")
        if not 0 <= self.live_ir_reserved_viewers < self.live_max_viewers:
            raise ValueError("LIVE_IR_RESERVED_VIEWERS must be >= 0 and below LIVE_MAX_VIEWERS")
        if self.live_viewers_coalesce_ms < 0:
            raise ValueError("LIVE_VIEWERS_COALESCE_MS must be >= 0")
        for name in ("eval_max_chat_per_min", "eval_run_timeout_s"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name.upper()} must be >= 1")
        if not 1 <= self.eval_default_repeats <= 10:
            raise ValueError("EVAL_DEFAULT_REPEATS must be between 1 and 10")
        return self

    @property
    def mock_auth_active(self) -> bool:
        return self.auth_mode == "mock" and self.mock_azure

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else REPO_ROOT / p


@lru_cache
def get_settings() -> Settings:
    return Settings()
