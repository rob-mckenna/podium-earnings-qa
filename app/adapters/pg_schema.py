"""PostgreSQL schema (SQUAD_BOOTSTRAP.md section 6). Idempotent: safe to run on every seed/ingest/startup.

Reference tables loaded from `data/` keep the whole record in `data` jsonb under a stable `id`. Internal-only
text lives only in `block_internal`; it is never copied to `retrieval_doc`, so it cannot reach the index,
embeddings or prompts.
"""

from __future__ import annotations

REFERENCE_TABLES = ("ir_rule", "reminder", "executive", "analyst_persona", "synonym_group")

# `match_log.mode` of evaluation-suite rows (synthetic `data/` questions, M7). They are exempt from retention
# (#53); every other mode (`ask`, `flashcard`, `rehearsal`, `live`) is purged after ATTEMPT_RETENTION_DAYS.
MATCH_LOG_EVAL_MODE = "eval"

# Also created on first use of rehearsal (PostgresStore._ensure_rehearsal_tables), so a database that was
# deployed without an ingest, seed or upload still works.
REHEARSAL_DDL = [
    """CREATE TABLE IF NOT EXISTS rehearsal_session (
        id text PRIMARY KEY,
        user_oid text NOT NULL,
        persona_id text NOT NULL,
        provider text NOT NULL,
        sections jsonb NOT NULL DEFAULT '[]',
        started_at timestamptz NOT NULL DEFAULT now(),
        ended_at timestamptz
    )""",
    "CREATE INDEX IF NOT EXISTS rehearsal_session_user_idx ON rehearsal_session (user_oid, started_at)",
    """CREATE TABLE IF NOT EXISTS rehearsal_turn (
        id bigserial PRIMARY KEY,
        session_id text NOT NULL REFERENCES rehearsal_session (id) ON DELETE CASCADE,
        idx int NOT NULL,
        role text NOT NULL CHECK (role IN ('analyst', 'executive', 'coach')),
        text text NOT NULL,
        block_id text,
        scorecard jsonb,
        ts timestamptz NOT NULL DEFAULT now(),
        UNIQUE (session_id, idx)
    )""",
]

# Live call assist (M6 S2, SQUAD_BOOTSTRAP.md §6): created on first live use, like the rehearsal tables.
LIVE_DDL = [
    """CREATE TABLE IF NOT EXISTS live_session (
        id text PRIMARY KEY,
        created_at timestamptz NOT NULL DEFAULT now(),
        started_at timestamptz,
        ended_at timestamptz,
        status text NOT NULL CHECK (status IN ('created', 'running', 'stopped', 'ended')),
        ended_reason text CHECK (ended_reason IN ('stopped', 'max_duration', 'error')),
        source text NOT NULL CHECK (source IN ('script', 'microphone')),
        script_id text,
        speed int NOT NULL DEFAULT 1,
        gate text NOT NULL CHECK (gate IN ('ir', 'exec')),
        retriever text NOT NULL,
        created_by_oid text NOT NULL,
        created_by_role text NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS live_session_created_idx ON live_session (created_at)",
    """CREATE TABLE IF NOT EXISTS live_event (
        id bigserial PRIMARY KEY,
        session_id text NOT NULL REFERENCES live_session (id) ON DELETE CASCADE,
        seq int NOT NULL,
        exec_seq int,
        ts timestamptz NOT NULL,
        type text NOT NULL,
        data jsonb NOT NULL,
        UNIQUE (session_id, seq)
    )""",
    """CREATE TABLE IF NOT EXISTS selection_audit (
        id bigserial PRIMARY KEY,
        ts timestamptz NOT NULL,
        session_id text NOT NULL REFERENCES live_session (id) ON DELETE CASCADE,
        question_id text NOT NULL,
        part int NOT NULL,
        proposed_block_id text,
        proposed_confidence double precision,
        selected_block_id text,
        action text NOT NULL CHECK (action IN ('confirm', 'override', 'clear', 'offline')),
        source text NOT NULL CHECK (source IN ('podium', 'ir')),
        gate text NOT NULL,
        display_id int,
        actor_oid text NOT NULL,
        actor_name text NOT NULL,
        actor_role text NOT NULL,
        latency_ms int
    )""",
    "CREATE INDEX IF NOT EXISTS selection_audit_session_idx ON selection_audit (session_id)",
]

# Evaluation results (M7 S1, SQUAD_BOOTSTRAP.md §6 D3): created on first eval use, like the live tables. IDs,
# scores, flags and timings only (no question, approved, internal or rationale text); never purged.
EVAL_DDL = [
    """CREATE TABLE IF NOT EXISTS eval_run (
        id uuid PRIMARY KEY,
        suite text NOT NULL CHECK (suite IN ('retrieval', 'grading', 'live', 'all')),
        retriever text NOT NULL CHECK (retriever IN ('search', 'pgvector', 'both')),
        status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'interrupted')),
        repeats int NOT NULL CHECK (repeats BETWEEN 1 AND 10),
        item_ids text[],
        created_at timestamptz NOT NULL DEFAULT now(),
        started_at timestamptz,
        ended_at timestamptz,
        git_sha text,
        config jsonb NOT NULL,
        metrics jsonb,
        error_class text,
        progress_done int NOT NULL DEFAULT 0 CHECK (progress_done >= 0),
        progress_total int NOT NULL DEFAULT 0 CHECK (progress_total >= 0)
    )""",
    "CREATE INDEX IF NOT EXISTS eval_run_created_idx ON eval_run (created_at)",
    "CREATE INDEX IF NOT EXISTS eval_run_status_idx ON eval_run (status)",
    """CREATE TABLE IF NOT EXISTS eval_result (
        id bigserial PRIMARY KEY,
        run_id uuid NOT NULL REFERENCES eval_run (id) ON DELETE CASCADE,
        suite text NOT NULL CHECK (suite IN ('retrieval', 'grading', 'live')),
        retriever text CHECK (retriever IN ('search', 'pgvector')),
        repeat int NOT NULL CHECK (repeat BETWEEN 1 AND 10),
        item_id text NOT NULL,
        part int,
        expected jsonb NOT NULL,
        actual jsonb NOT NULL,
        ok boolean,
        ok_strict boolean,
        timings jsonb NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS eval_result_run_idx ON eval_result (run_id, id)",
]


def ddl_statements(dimensions: int) -> list[str]:
    dims = int(dimensions)
    stmts = [
        "CREATE EXTENSION IF NOT EXISTS vector",
        """CREATE TABLE IF NOT EXISTS document (
            id serial PRIMARY KEY,
            title text,
            filename text NOT NULL,
            sha256 text NOT NULL,
            page_count int NOT NULL,
            pdf_bytes bytea NOT NULL,
            version int NOT NULL,
            is_current boolean NOT NULL DEFAULT false,
            ingested_at timestamptz NOT NULL DEFAULT now(),
            di_model text,
            internal_detection text NOT NULL,
            internal_unclassified int NOT NULL DEFAULT 0
        )""",
        "CREATE INDEX IF NOT EXISTS document_sha256_idx ON document (sha256)",
        """CREATE TABLE IF NOT EXISTS page_image (
            document_id int NOT NULL REFERENCES document (id) ON DELETE CASCADE,
            page_number int NOT NULL,
            variant text NOT NULL CHECK (variant IN ('full', 'redacted')),
            width_in double precision NOT NULL,
            height_in double precision NOT NULL,
            dpi int NOT NULL,
            png bytea NOT NULL,
            PRIMARY KEY (document_id, page_number, variant)
        )""",
        """CREATE TABLE IF NOT EXISTS block (
            id text PRIMARY KEY,
            document_id int REFERENCES document (id),
            parent_id text,
            kind text NOT NULL CHECK (kind IN ('focus_question', 'if_pressed', 'redirect', 'placemat')),
            section text,
            topic text,
            executive_id text,
            speaker text,
            question text,
            trigger text,
            answer_bullets jsonb NOT NULL DEFAULT '[]',
            pages int[] NOT NULL DEFAULT '{}',
            regions jsonb NOT NULL DEFAULT '[]',
            placemat_ref text,
            links jsonb,
            content_hash text NOT NULL,
            version int NOT NULL DEFAULT 1,
            approved_by text,
            approved_on date
        )""",
        """CREATE TABLE IF NOT EXISTS block_internal (
            id serial PRIMARY KEY,
            document_id int NOT NULL,
            block_id text,
            paragraph_index int,
            text text NOT NULL,
            page int,
            polygon jsonb,
            regions jsonb NOT NULL DEFAULT '[]',
            detected_by text
        )""",
        "CREATE INDEX IF NOT EXISTS block_internal_doc_idx ON block_internal (document_id)",
        """CREATE TABLE IF NOT EXISTS key_point (
            id text PRIMARY KEY,
            block_id text NOT NULL,
            text text NOT NULL,
            figures jsonb NOT NULL DEFAULT '[]',
            required boolean NOT NULL DEFAULT true,
            source text NOT NULL CHECK (source IN ('model', 'reference')),
            reviewed_by text,
            reviewed_at timestamptz
        )""",
        "ALTER TABLE key_point ADD COLUMN IF NOT EXISTS reviewed_at timestamptz",
        """CREATE TABLE IF NOT EXISTS question_variant (
            variant_id text PRIMARY KEY,
            focus_question_id text NOT NULL,
            block_id text NOT NULL,
            text text NOT NULL,
            source text NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS retrieval_doc (
            id text PRIMARY KEY,
            doc_type text NOT NULL CHECK (doc_type IN ('block', 'variant')),
            block_id text NOT NULL,
            parent_id text,
            kind text,
            section text,
            executive_id text,
            topic text,
            pages int[] NOT NULL DEFAULT '{{}}',
            text text NOT NULL,
            tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
            embedding vector({dims})
        )""",
        "CREATE INDEX IF NOT EXISTS retrieval_doc_tsv_idx ON retrieval_doc USING gin (tsv)",
        "CREATE INDEX IF NOT EXISTS retrieval_doc_embedding_idx ON retrieval_doc "
        "USING hnsw (embedding vector_cosine_ops)",
        """CREATE TABLE IF NOT EXISTS match_log (
            id bigserial PRIMARY KEY,
            ts timestamptz NOT NULL DEFAULT now(),
            mode text NOT NULL,
            session_id text,
            question text,
            sub_index int,
            retriever text,
            result_block_id text,
            abstained boolean NOT NULL,
            rule_id text,
            confidence double precision,
            candidates jsonb,
            timings jsonb
        )""",
        """CREATE TABLE IF NOT EXISTS practice_attempt (
            id bigserial PRIMARY KEY,
            ts timestamptz NOT NULL DEFAULT now(),
            user_oid text NOT NULL,
            block_id text NOT NULL,
            input_mode text NOT NULL CHECK (input_mode IN ('voice', 'text')),
            answer_text text NOT NULL,
            verdicts jsonb NOT NULL,
            score double precision NOT NULL,
            coaching jsonb NOT NULL DEFAULT '[]'
        )""",
        "CREATE INDEX IF NOT EXISTS practice_attempt_user_idx ON practice_attempt (user_oid, block_id, ts)",
        *REHEARSAL_DDL,
        *LIVE_DDL,
        *EVAL_DDL,
    ]
    stmts += [
        f"CREATE TABLE IF NOT EXISTS {t} (id text PRIMARY KEY, data jsonb NOT NULL)" for t in REFERENCE_TABLES
    ]
    return stmts
