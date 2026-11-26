"""PostgreSQL (Azure Database for PostgreSQL Flexible Server) store and pgvector retriever.

Auth is Entra only: the app's managed identity token is the password, fetched fresh for every new connection
(OQ-04), so pooled connections never carry an expired token. No keys or connection strings. Every call goes
through `app.adapters.azure_common.call` (timeout, retries, span). Internal text is stored in `block_internal`
only and is returned solely by `list_internal_spans` / `get_block(include_internal=True)`.
"""

from __future__ import annotations

import contextlib
import copy
import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from app.adapters.azure_common import CALL_TIMEOUT_S, SCOPE_POSTGRES, call, credential
from app.adapters.pg_schema import (
    LIVE_DDL,
    MATCH_LOG_EVAL_MODE,
    REFERENCE_TABLES,
    REHEARSAL_DDL,
    ddl_statements,
)
from app.config import Settings
from app.models import Candidate, KeyPoint, SearchContext

RRF_K = 60
CONTEXT_BOOST = 0.15
POOL_MAX = 5
POOL_OPEN_TIMEOUT_S = 30.0
STATEMENT_TIMEOUT_MS = 30_000
SAVE_DOCUMENT_TIMEOUT_S = 120.0
PURGE_TIMEOUT_S = 60.0
REHEARSAL_LOCK_KEY = 5_150_001  # arbitrary application-wide advisory lock id for the rehearsal DDL
LIVE_LOCK_KEY = 5_150_002  # the same for the live tables
LIVE_SESSION_UPDATABLE = ("status", "started_at", "ended_at", "ended_reason")
_BLOCK_COLUMNS = (
    "id",
    "parent_id",
    "kind",
    "section",
    "topic",
    "executive_id",
    "speaker",
    "question",
    "trigger",
    "answer_bullets",
    "pages",
    "regions",
    "placemat_ref",
    "links",
    "content_hash",
    "version",
    "approved_by",
    "approved_on",
    "document_id",
)
_JSON_BLOCK_COLUMNS = {"answer_bullets", "regions", "links"}
_TOKEN = re.compile(r"[A-Za-z0-9]+(?:\.[0-9]+)*")  # keeps figures such as 88.9 whole, as to_tsvector does


def vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{float(x):.8g}" for x in vector) + "]"


def expand_query(query: str, groups: Sequence[Mapping[str, Any]]) -> list[str]:
    """Query tokens plus the other terms of every equivalent-synonym group that the query mentions."""
    lowered = query.lower()
    tokens = [t.lower() for t in _TOKEN.findall(query)]
    for group in groups:
        terms = group.get("terms") or []
        if any(re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", lowered) for t in terms):
            for term in terms:
                tokens.extend(t.lower() for t in _TOKEN.findall(term))
    return list(dict.fromkeys(tokens))


def build_tsquery(query: str, groups: Sequence[Mapping[str, Any]]) -> str:
    """Full-text query: the query words OR'd. If a synonym group matched, only its terms (multi-word ones as
    phrases, a <-> b) plus figures, so generic words (end, year) cannot outrank the synonym match."""
    tokens = [t.lower() for t in _TOKEN.findall(query)]
    lowered = query.lower()
    synonyms: list[str] = []
    for group in groups:
        terms = group.get("terms") or []
        if any(re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", lowered) for t in terms):
            for term in terms:
                words = [w.lower() for w in _TOKEN.findall(term)]
                if len(words) > 1:
                    synonyms.append("(" + " <-> ".join(words) + ")")
                else:
                    synonyms.extend(words)
    if not synonyms:
        return " | ".join(dict.fromkeys(tokens))
    figures = [t for t in tokens if t.replace(".", "").isdigit()]
    return " | ".join(dict.fromkeys(figures + synonyms))


def rrf_scores(*rankings: Sequence[str]) -> dict[str, float]:
    """Reciprocal rank fusion, normalised so a document ranked first in every list scores 1.0."""
    best = len(rankings) / (RRF_K + 1)
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
    return {k: v / best for k, v in scores.items()} if best else {}


class Database:
    """Lazy connection pool whose every new connection authenticates with a fresh Entra access token.

    psycopg_pool cannot re-open a closed pool: `open(wait=True)` closes the pool when it times out, and a
    closed pool raises `PoolClosed` forever. So a pool that failed to open, is closed, raised `PoolClosed` or
    gave up reconnecting (`reconnect_failed`) is discarded, and the next call builds a new one under a lock,
    so the app recovers once PostgreSQL is back (e.g. after the nightly stop) without a restart.
    """

    def __init__(self, settings: Settings, pool: Any | None = None) -> None:
        self._settings = settings
        self._pool = pool
        self._pool_lock = threading.Lock()
        self._stale_pool: Any | None = None

    def _mark_stale(self, pool: Any) -> None:
        # reconnect_failed runs on a pool worker thread; closing the pool there would wait on that thread,
        # so only flag it and let the next caller replace it.
        self._stale_pool = pool

    def _usable(self, pool: Any | None) -> bool:
        return pool is not None and not getattr(pool, "closed", False) and pool is not self._stale_pool

    @staticmethod
    def _close_quietly(pool: Any) -> None:
        with contextlib.suppress(Exception):  # a broken pool is being thrown away anyway
            pool.close()

    def _discard(self, pool: Any) -> None:
        with self._pool_lock:
            if self._pool is pool:
                self._pool = None
        self._close_quietly(pool)

    def _new_pool(self) -> Any:
        import psycopg
        from psycopg_pool import ConnectionPool

        s = self._settings
        if not s.pghost:
            raise RuntimeError("PGHOST is not set")

        class EntraConnection(psycopg.Connection):
            @classmethod
            def connect(cls, conninfo: str = "", **kwargs: Any) -> Any:
                kwargs["password"] = credential().get_token(SCOPE_POSTGRES).token
                return super().connect(conninfo, **kwargs)

        return ConnectionPool(
            conninfo=f"host={s.pghost} port={s.pgport} dbname={s.pgdatabase} user={s.pguser} "
            f"sslmode={s.pgsslmode} connect_timeout=10",
            connection_class=EntraConnection,
            kwargs={"options": f"-c statement_timeout={STATEMENT_TIMEOUT_MS}"},
            min_size=1,
            max_size=POOL_MAX,
            max_lifetime=2700,
            reconnect_failed=self._mark_stale,
            open=False,
        )

    def _get_pool(self) -> Any:
        pool = self._pool
        if self._usable(pool):
            return pool
        with self._pool_lock:
            pool = self._pool
            if self._usable(pool):
                return pool
            if pool is not None:
                self._pool = None
                if self._stale_pool is pool:
                    self._stale_pool = None
                self._close_quietly(pool)
            pool = self._new_pool()
            try:
                pool.open(wait=True, timeout=POOL_OPEN_TIMEOUT_S)
            except BaseException:
                self._close_quietly(pool)
                raise
            self._pool = pool
            return pool

    def run[T](self, name: str, fn: Callable[[Any], T], timeout_s: float = CALL_TIMEOUT_S) -> T:
        """Run `fn(connection)` in one transaction; retried as a whole, so `fn` must be idempotent.

        Each attempt is bounded by `timeout_s`: the pool wait and the server-side statement timeout.
        """

        def op(attempt_timeout_s: float) -> T:
            from psycopg.rows import dict_row
            from psycopg_pool import PoolClosed

            pool = self._get_pool()
            try:
                with pool.connection(timeout=attempt_timeout_s) as conn:
                    conn.row_factory = dict_row
                    conn.execute(
                        "SELECT set_config('statement_timeout', %s, true)",
                        [str(int(attempt_timeout_s * 1000))],
                    )
                    return fn(conn)
            except PoolClosed:
                self._discard(pool)  # the retry (or the next call) builds a fresh pool
                raise

        return call(f"postgres.{name}", op, timeout_s=timeout_s)

    def ensure_schema(self) -> None:
        stmts = ddl_statements(self._settings.embedding_dimensions)

        def work(conn: Any) -> None:
            for s in stmts:
                conn.execute(s)

        self.run("ensure_schema", work)

    def ping(self) -> None:
        self.run("ping", lambda conn: conn.execute("SELECT 1").fetchone())


def _jsonb(value: Any) -> Any:
    from psycopg.types.json import Jsonb

    return Jsonb(value)


def _block_row(block: Mapping[str, Any], document_id: int | None, version: int) -> list[Any]:
    values: list[Any] = []
    for col in _BLOCK_COLUMNS:
        if col == "document_id":
            v = document_id
        elif col == "version":
            v = version
        else:
            v = block.get(col)
        if col in _JSON_BLOCK_COLUMNS:
            if v is None and col != "links":
                v = []
            v = _jsonb(v) if v is not None else None
        elif col == "pages":
            v = list(v or [])
        values.append(v)
    return values


_INSERT_BLOCK = (
    f"INSERT INTO block ({', '.join(_BLOCK_COLUMNS)}) VALUES ({', '.join(['%s'] * len(_BLOCK_COLUMNS))}) "
    "ON CONFLICT (id) DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in _BLOCK_COLUMNS if c != "id")
)
_INSERT_RETRIEVAL_DOC = (
    "INSERT INTO retrieval_doc (id, doc_type, block_id, parent_id, kind, section, executive_id, topic, "
    "pages, "
    "text, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector) "
    "ON CONFLICT (id) DO UPDATE SET doc_type = EXCLUDED.doc_type, block_id = EXCLUDED.block_id, "
    "parent_id = EXCLUDED.parent_id, kind = EXCLUDED.kind, section = EXCLUDED.section, "
    "executive_id = EXCLUDED.executive_id, topic = EXCLUDED.topic, pages = EXCLUDED.pages, "
    "text = EXCLUDED.text, embedding = EXCLUDED.embedding"
)


def _retrieval_params(doc: Mapping[str, Any]) -> list[Any]:
    emb = doc.get("embedding")
    return [
        doc.get("id") or doc["block_id"],
        doc["doc_type"],
        doc["block_id"],
        doc.get("parent_id"),
        doc.get("kind"),
        doc.get("section"),
        doc.get("executive_id"),
        doc.get("topic"),
        list(doc.get("pages") or []),
        doc["text"],
        vector_literal(emb) if emb is not None else None,
    ]


def _clean_block(row: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("approved_on") is not None:
        out["approved_on"] = out["approved_on"].isoformat()
    return out


class PostgresStore:
    def __init__(self, settings: Settings, db: Database | None = None) -> None:
        self._settings = settings
        self.db = db or Database(settings)
        self._review_column_ready = False
        self._rehearsal_ready = False
        self._rehearsal_lock = threading.Lock()
        self._live_ready = False
        self._live_lock = threading.Lock()

    def ensure_schema(self) -> None:
        self.db.ensure_schema()

    # --- blocks

    def put_blocks(
        self, blocks: Sequence[Mapping[str, Any]], internal: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        def work(conn: Any) -> None:
            for b in blocks:
                conn.execute(_INSERT_BLOCK, _block_row(b, b.get("document_id"), b.get("version", 1)))
            for block_id, texts in (internal or {}).items():
                conn.execute("DELETE FROM block_internal WHERE block_id = %s AND document_id = 0", [block_id])
                for text in texts:
                    conn.execute(
                        "INSERT INTO block_internal (document_id, block_id, text) VALUES (0, %s, %s)",
                        [block_id, text],
                    )

        self.db.run("put_blocks", work)

    def get_block(self, block_id: str, include_internal: bool = False) -> dict[str, Any] | None:
        def work(conn: Any) -> dict[str, Any] | None:
            row = conn.execute(
                f"SELECT {', '.join(_BLOCK_COLUMNS)} FROM block WHERE id = %s", [block_id]
            ).fetchone()
            if row is None:
                return None
            out = _clean_block(row)
            if include_internal:
                notes = conn.execute(
                    "SELECT text FROM block_internal WHERE block_id = %s ORDER BY id", [block_id]
                ).fetchall()
                out["internal_notes"] = [n["text"] for n in notes]
            return out

        return self.db.run("get_block", work)

    def list_blocks(
        self, section: str | None = None, executive_id: str | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]:
        where, params = [], []
        for col, val in (("section", section), ("executive_id", executive_id), ("kind", kind)):
            if val is not None:
                where.append(f"{col} = %s")
                params.append(val)
        sql = f"SELECT {', '.join(_BLOCK_COLUMNS)} FROM block"
        if where:
            sql += " WHERE " + " AND ".join(where)

        def work(conn: Any) -> list[dict[str, Any]]:
            return [_clean_block(r) for r in conn.execute(sql + " ORDER BY id", params).fetchall()]

        return self.db.run("list_blocks", work)

    def log_match(self, record: Mapping[str, Any]) -> None:
        r = record

        def work(conn: Any) -> None:
            conn.execute(
                "INSERT INTO match_log (ts, mode, session_id, question, sub_index, retriever, "
                "result_block_id, "
                "abstained, rule_id, confidence, candidates, timings) "
                "VALUES (%s::timestamptz, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    r.get("ts"),
                    r.get("mode", "ask"),
                    r.get("session_id"),
                    r.get("question"),
                    r.get("sub_index"),
                    r.get("retriever"),
                    r.get("result_block_id"),
                    bool(r.get("abstained")),
                    r.get("rule_id"),
                    r.get("confidence"),
                    _jsonb(r.get("candidates") or []),
                    _jsonb(r.get("timings") or {}),
                ],
            )

        self.db.run("log_match", work)

    # --- documents

    def get_document_by_sha256(self, sha256: str) -> dict[str, Any] | None:
        def work(conn: Any) -> dict[str, Any] | None:
            return conn.execute(
                f"{_DOC_SELECT} WHERE sha256 = %s ORDER BY id DESC LIMIT 1", [sha256]
            ).fetchone()

        return self.db.run("get_document_by_sha256", work)

    def get_current_document(self) -> dict[str, Any] | None:
        def work(conn: Any) -> dict[str, Any] | None:
            return conn.execute(f"{_DOC_SELECT} WHERE is_current ORDER BY id DESC LIMIT 1").fetchone()

        return self.db.run("get_current_document", work)

    def save_document(
        self,
        *,
        meta: Mapping[str, Any],
        pdf_bytes: bytes,
        pages: Sequence[Mapping[str, Any]],
        blocks: Sequence[Mapping[str, Any]],
        internal_spans: Sequence[Mapping[str, Any]],
        retrieval_docs: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        baseline: list[int] = []  # highest document id before the first attempt, to spot a committed attempt

        def work(conn: Any) -> dict[str, Any]:
            if baseline:
                landed = conn.execute(
                    f"{_DOC_SELECT} WHERE id > %s AND sha256 = %s AND filename = %s ORDER BY id LIMIT 1",
                    [baseline[0], meta["sha256"], meta["filename"]],
                ).fetchone()
                if landed:  # the previous attempt committed before the connection dropped
                    return landed
            else:
                baseline.append(
                    conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM document").fetchone()["m"]
                )
            previous = {
                r["id"]: r for r in conn.execute("SELECT id, content_hash, version FROM block").fetchall()
            }
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM document WHERE filename = %s",
                [meta["filename"]],
            ).fetchone()["v"]
            conn.execute("UPDATE document SET is_current = false WHERE is_current")
            doc = conn.execute(
                "INSERT INTO document (title, filename, sha256, page_count, pdf_bytes, version, is_current, "
                "di_model, internal_detection, internal_unclassified) "
                "VALUES (%s, %s, %s, %s, %s, %s, true, %s, %s, %s) "
                "RETURNING id, title, filename, sha256, page_count, version, is_current, ingested_at, "
                "di_model, "
                "internal_detection, internal_unclassified",
                [
                    meta.get("title"),
                    meta["filename"],
                    meta["sha256"],
                    meta["page_count"],
                    bytes(pdf_bytes),
                    version,
                    meta.get("di_model"),
                    meta["internal_detection"],
                    meta.get("internal_unclassified", 0),
                ],
            ).fetchone()
            doc_id = doc["id"]
            for p in pages:
                for variant, key in (("full", "full_png"), ("redacted", "redacted_png")):
                    conn.execute(
                        "INSERT INTO page_image (document_id, page_number, variant, width_in, height_in, "
                        "dpi, png) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        [doc_id, p["page"], variant, p["width_in"], p["height_in"], p["dpi"], bytes(p[key])],
                    )
            conn.execute("DELETE FROM block_internal")
            conn.execute("DELETE FROM retrieval_doc WHERE doc_type = 'block'")
            conn.execute("DELETE FROM block")
            for b in blocks:
                prior = previous.get(b["id"])
                if prior is None:
                    v = 1
                elif prior["content_hash"] == b.get("content_hash"):
                    v = prior["version"]
                else:
                    v = prior["version"] + 1
                conn.execute(_INSERT_BLOCK, _block_row(b, doc_id, v))
            for s in internal_spans:
                regions = s.get("regions") or []
                first = regions[0] if regions else {}
                conn.execute(
                    "INSERT INTO block_internal (document_id, block_id, paragraph_index, text, page, "
                    "polygon, "
                    "regions, detected_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [
                        doc_id,
                        s.get("block_id"),
                        s.get("paragraph_index"),
                        s["text"],
                        first.get("page"),
                        _jsonb(first.get("polygon")),
                        _jsonb(regions),
                        s.get("detected_by"),
                    ],
                )
            for d in retrieval_docs:
                conn.execute(_INSERT_RETRIEVAL_DOC, _retrieval_params(d))
            return doc

        return self.db.run("save_document", work, timeout_s=SAVE_DOCUMENT_TIMEOUT_S)

    def list_documents(self) -> list[dict[str, Any]]:
        return self.db.run(
            "list_documents", lambda conn: conn.execute(f"{_DOC_SELECT} ORDER BY id").fetchall()
        )

    def list_pages(self, document_id: int) -> list[dict[str, Any]]:
        return self.db.run(
            "list_pages",
            lambda conn: conn.execute(
                "SELECT page_number AS page, width_in, height_in, dpi FROM page_image "
                "WHERE document_id = %s AND variant = 'full' ORDER BY page_number",
                [document_id],
            ).fetchall(),
        )

    def get_pdf(self, document_id: int) -> bytes | None:
        def work(conn: Any) -> bytes | None:
            row = conn.execute("SELECT pdf_bytes FROM document WHERE id = %s", [document_id]).fetchone()
            return bytes(row["pdf_bytes"]) if row else None

        return self.db.run("get_pdf", work)

    def get_page_image(self, document_id: int, page_number: int, variant: str) -> dict[str, Any] | None:
        if variant not in ("full", "redacted"):
            return None

        def work(conn: Any) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT png, dpi, width_in, height_in FROM page_image "
                "WHERE document_id = %s AND page_number = %s AND variant = %s",
                [document_id, page_number, variant],
            ).fetchone()
            return {**row, "png": bytes(row["png"])} if row else None

        return self.db.run("get_page_image", work)

    def list_internal_spans(self, document_id: int) -> list[dict[str, Any]]:
        return self.db.run(
            "list_internal_spans",
            lambda conn: conn.execute(
                "SELECT paragraph_index, block_id, text, regions, detected_by FROM block_internal "
                "WHERE document_id = %s ORDER BY id",
                [document_id],
            ).fetchall(),
        )

    # --- retrieval docs and reference data

    def list_retrieval_docs(self) -> list[dict[str, Any]]:
        def work(conn: Any) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT id, doc_type, block_id, parent_id, kind, section, executive_id, topic, pages, text, "
                "embedding::text AS embedding FROM retrieval_doc ORDER BY id"
            ).fetchall()
            return [{**r, "embedding": json.loads(r["embedding"]) if r["embedding"] else None} for r in rows]

        return self.db.run("list_retrieval_docs", work)

    def replace_retrieval_docs(self, doc_type: str, docs: Sequence[Mapping[str, Any]]) -> None:
        def work(conn: Any) -> None:
            conn.execute("DELETE FROM retrieval_doc WHERE doc_type = %s", [doc_type])
            for d in docs:
                conn.execute(_INSERT_RETRIEVAL_DOC, _retrieval_params({**d, "doc_type": doc_type}))

        self.db.run("replace_retrieval_docs", work)

    def replace_reference(self, table: str, rows: Sequence[Mapping[str, Any]]) -> None:
        if table == "question_variant":
            self._replace_variants(rows)
            return
        if table not in REFERENCE_TABLES:
            raise ValueError(f"unknown reference table: {table}")
        sql = f"INSERT INTO {table} (id, data) VALUES (%s, %s)"  # table is allow-listed above

        def work(conn: Any) -> None:
            conn.execute(f"DELETE FROM {table}")
            for i, row in enumerate(rows):
                conn.execute(sql, [str(row.get("id") or f"G{i + 1:03d}"), _jsonb(dict(row))])

        self.db.run(f"replace_{table}", work)

    def _replace_variants(self, rows: Sequence[Mapping[str, Any]]) -> None:
        def work(conn: Any) -> None:
            conn.execute("DELETE FROM question_variant")
            for r in rows:
                conn.execute(
                    "INSERT INTO question_variant (variant_id, focus_question_id, block_id, text, source) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    [r["variant_id"], r["focus_question_id"], r["block_id"], r["text"], r["source"]],
                )

        self.db.run("replace_question_variant", work)

    def list_reference(self, table: str) -> list[dict[str, Any]]:
        if table == "question_variant":
            return self.db.run(
                "list_question_variant",
                lambda conn: conn.execute("SELECT * FROM question_variant ORDER BY variant_id").fetchall(),
            )
        if table not in REFERENCE_TABLES:
            raise ValueError(f"unknown reference table: {table}")

        def work(conn: Any) -> list[dict[str, Any]]:
            return [
                copy.deepcopy(r["data"])
                for r in conn.execute(f"SELECT data FROM {table} ORDER BY id").fetchall()
            ]

        return self.db.run(f"list_{table}", work)

    def replace_key_points(self, block_id: str, key_points: Sequence[KeyPoint]) -> None:
        def work(conn: Any) -> None:
            conn.execute("DELETE FROM key_point WHERE block_id = %s", [block_id])
            for kp in key_points:
                conn.execute(
                    "INSERT INTO key_point (id, block_id, text, figures, required, source) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    [kp.id, block_id, kp.text, _jsonb(list(kp.figures)), kp.required, kp.source],
                )

        self.db.run("replace_key_points", work)

    def _ensure_review_column(self) -> None:
        """The app owns its schema (decisions: M3 Postgres auth); this keeps a database created before the
        review endpoints existed working without waiting for the next ingest or seed."""
        if self._review_column_ready:
            return
        self.db.run(
            "ensure_key_point_review_column",
            lambda conn: conn.execute(
                "ALTER TABLE key_point ADD COLUMN IF NOT EXISTS reviewed_at timestamptz"
            ),
        )
        self._review_column_ready = True

    def list_key_points(self, block_id: str) -> list[KeyPoint]:
        self._ensure_review_column()

        def work(conn: Any) -> list[KeyPoint]:
            rows = conn.execute(
                "SELECT id, text, figures, required, source, reviewed_by, reviewed_at "
                "FROM key_point WHERE block_id = %s ORDER BY id",
                [block_id],
            ).fetchall()
            return [
                KeyPoint(
                    r["id"],
                    r["text"],
                    r["required"],
                    tuple(r["figures"] or ()),
                    r["source"],
                    r["reviewed_by"],
                    r["reviewed_at"].isoformat() if r["reviewed_at"] else None,
                )
                for r in rows
            ]

        return self.db.run("list_key_points", work)

    def update_key_point(self, block_id: str, key_point: KeyPoint) -> bool:
        self._ensure_review_column()

        def work(conn: Any) -> bool:
            cur = conn.execute(
                "UPDATE key_point SET text = %s, figures = %s, required = %s, reviewed_by = %s, "
                "reviewed_at = %s WHERE id = %s AND block_id = %s",
                [
                    key_point.text,
                    _jsonb(list(key_point.figures)),
                    key_point.required,
                    key_point.reviewed_by,
                    key_point.reviewed_at,
                    key_point.id,
                    block_id,
                ],
            )
            return cur.rowcount > 0

        return self.db.run("update_key_point", work)

    def add_attempt(self, record: Mapping[str, Any]) -> None:
        r = record

        def work(conn: Any) -> None:
            conn.execute(
                "INSERT INTO practice_attempt (user_oid, block_id, input_mode, answer_text, verdicts, score, "
                "coaching) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [
                    r["user_oid"],
                    r["block_id"],
                    r["input_mode"],
                    r["answer_text"],
                    _jsonb(r["verdicts"]),
                    r["score"],
                    _jsonb(r.get("coaching") or []),
                ],
            )

        self.db.run("add_attempt", work)

    def list_attempts(self, user_oid: str, block_id: str | None = None) -> list[dict[str, Any]]:
        def work(conn: Any) -> list[dict[str, Any]]:
            sql = (
                "SELECT id, ts, user_oid, block_id, input_mode, score FROM practice_attempt "
                "WHERE user_oid = %s"
            )
            params: list[Any] = [user_oid]
            if block_id is not None:
                sql += " AND block_id = %s"
                params.append(block_id)
            return [dict(r) for r in conn.execute(sql + " ORDER BY ts, id", params).fetchall()]

        return self.db.run("list_attempts", work)

    def _ensure_rehearsal_tables(self) -> None:
        """Create the rehearsal tables the first time rehearsal is used (once per process, no startup DDL).

        Idempotent (IF NOT EXISTS); an advisory lock serialises concurrent instances, whose CREATE TABLE would
        otherwise race on the catalog. A failure leaves the flag unset, so the next use tries again."""
        if self._rehearsal_ready:
            return
        with self._rehearsal_lock:
            if self._rehearsal_ready:
                return

            def work(conn: Any) -> None:
                conn.execute("SELECT pg_advisory_xact_lock(%s)", [REHEARSAL_LOCK_KEY])
                for stmt in REHEARSAL_DDL:
                    conn.execute(stmt)

            self.db.run("ensure_rehearsal_tables", work)
            self._rehearsal_ready = True

    def add_rehearsal_session(self, record: Mapping[str, Any]) -> None:
        self._ensure_rehearsal_tables()
        r = record

        def work(conn: Any) -> None:
            conn.execute(
                "INSERT INTO rehearsal_session (id, user_oid, persona_id, provider, sections, started_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                [
                    r["id"],
                    r["user_oid"],
                    r["persona_id"],
                    r["provider"],
                    _jsonb(r["sections"]),
                    r["started_at"],
                ],
            )

        self.db.run("add_rehearsal_session", work)

    def end_rehearsal_session(self, session_id: str, ended_at: str) -> bool:
        self._ensure_rehearsal_tables()

        def work(conn: Any) -> bool:
            row = conn.execute(
                "UPDATE rehearsal_session SET ended_at = %s WHERE id = %s RETURNING id",
                [ended_at, session_id],
            ).fetchone()
            return row is not None

        return self.db.run("end_rehearsal_session", work)

    def get_rehearsal_session(self, session_id: str) -> dict[str, Any] | None:
        self._ensure_rehearsal_tables()

        def work(conn: Any) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT id, user_oid, persona_id, provider, sections, started_at, ended_at "
                "FROM rehearsal_session WHERE id = %s",
                [session_id],
            ).fetchone()
            return _iso_times(dict(row)) if row else None

        return self.db.run("get_rehearsal_session", work)

    def add_rehearsal_turn(self, record: Mapping[str, Any]) -> None:
        self._ensure_rehearsal_tables()
        r = record

        def work(conn: Any) -> None:
            conn.execute(
                "INSERT INTO rehearsal_turn (session_id, idx, role, text, block_id, scorecard, ts) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (session_id, idx) DO NOTHING",
                [
                    r["session_id"],
                    r["idx"],
                    r["role"],
                    r["text"],
                    r.get("block_id"),
                    _jsonb(r["scorecard"]) if r.get("scorecard") is not None else None,
                    r["ts"],
                ],
            )

        self.db.run("add_rehearsal_turn", work)

    def list_rehearsal_turns(self, session_id: str) -> list[dict[str, Any]]:
        self._ensure_rehearsal_tables()

        def work(conn: Any) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT session_id, idx, role, text, block_id, scorecard, ts FROM rehearsal_turn "
                "WHERE session_id = %s ORDER BY idx",
                [session_id],
            ).fetchall()
            return [_iso_times(dict(r)) for r in rows]

        return self.db.run("list_rehearsal_turns", work)

    # --- live call assist (M6 S2)

    def _ensure_live_tables(self) -> None:
        """Create the live tables on first live use, like `_ensure_rehearsal_tables` (own advisory lock)."""
        if self._live_ready:
            return
        with self._live_lock:
            if self._live_ready:
                return

            def work(conn: Any) -> None:
                conn.execute("SELECT pg_advisory_xact_lock(%s)", [LIVE_LOCK_KEY])
                for stmt in LIVE_DDL:
                    conn.execute(stmt)

            self.db.run("ensure_live_tables", work)
            self._live_ready = True

    def add_live_session(self, record: Mapping[str, Any]) -> None:
        self._ensure_live_tables()
        r = record

        def work(conn: Any) -> None:
            conn.execute(
                "INSERT INTO live_session (id, created_at, status, source, script_id, speed, gate, "
                "retriever, created_by_oid, created_by_role) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO NOTHING",
                [
                    r["id"],
                    r["created_at"],
                    r["status"],
                    r["source"],
                    r.get("script_id"),
                    r["speed"],
                    r["gate"],
                    r["retriever"],
                    r["created_by_oid"],
                    r["created_by_role"],
                ],
            )

        self.db.run("add_live_session", work)

    def update_live_session(self, session_id: str, fields: Mapping[str, Any]) -> None:
        unknown = set(fields) - set(LIVE_SESSION_UPDATABLE)
        if unknown or not fields:
            raise ValueError("live_session update with unknown or no columns")
        self._ensure_live_tables()
        columns = [c for c in LIVE_SESSION_UPDATABLE if c in fields]

        def work(conn: Any) -> None:
            conn.execute(
                f"UPDATE live_session SET {', '.join(f'{c} = %s' for c in columns)} WHERE id = %s",
                [*(fields[c] for c in columns), session_id],
            )

        self.db.run("update_live_session", work)

    def get_live_session(self, session_id: str) -> dict[str, Any] | None:
        self._ensure_live_tables()

        def work(conn: Any) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT id, created_at, started_at, ended_at, status, ended_reason, source, script_id, "
                "speed, gate, retriever, created_by_oid, created_by_role FROM live_session WHERE id = %s",
                [session_id],
            ).fetchone()
            return _iso_times(dict(row)) if row else None

        return self.db.run("get_live_session", work)

    def add_live_event(self, record: Mapping[str, Any]) -> None:
        self._ensure_live_tables()
        r = record

        def work(conn: Any) -> None:
            conn.execute(
                "INSERT INTO live_event (session_id, seq, exec_seq, ts, type, data) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (session_id, seq) DO NOTHING",
                [r["session_id"], r["seq"], r.get("exec_seq"), r["ts"], r["type"], _jsonb(r["data"])],
            )

        self.db.run("add_live_event", work)

    def list_live_events(self, session_id: str) -> list[dict[str, Any]]:
        self._ensure_live_tables()

        def work(conn: Any) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT session_id, seq, exec_seq, ts, type, data FROM live_event "
                "WHERE session_id = %s ORDER BY seq",
                [session_id],
            ).fetchall()
            return [_iso_times(dict(r)) for r in rows]

        return self.db.run("list_live_events", work)

    _AUDIT_COLUMNS = (
        "ts",
        "session_id",
        "question_id",
        "part",
        "proposed_block_id",
        "proposed_confidence",
        "selected_block_id",
        "action",
        "source",
        "gate",
        "display_id",
        "actor_oid",
        "actor_name",
        "actor_role",
        "latency_ms",
    )

    def add_selection_audit(self, record: Mapping[str, Any]) -> None:
        self._ensure_live_tables()
        columns = self._AUDIT_COLUMNS

        def work(conn: Any) -> None:
            conn.execute(
                f"INSERT INTO selection_audit ({', '.join(columns)}) "
                f"VALUES ({', '.join(['%s'] * len(columns))})",
                [record.get(c) for c in columns],
            )

        self.db.run("add_selection_audit", work)

    def list_selection_audit(self, session_id: str) -> list[dict[str, Any]]:
        self._ensure_live_tables()

        def work(conn: Any) -> list[dict[str, Any]]:
            rows = conn.execute(
                f"SELECT {', '.join(self._AUDIT_COLUMNS)} FROM selection_audit "
                "WHERE session_id = %s ORDER BY id",
                [session_id],
            ).fetchall()
            return [_iso_times(dict(r)) for r in rows]

        return self.db.run("list_selection_audit", work)

    def purge_before(self, cutoff: datetime) -> dict[str, int]:
        """Retention purge in one transaction (bounded by PURGE_TIMEOUT_S; idempotent, so safe to retry).

        Tables that do not exist yet are skipped, so the purge never runs DDL. Turns are deleted explicitly
        (the foreign key also cascades) so their count is known. `match_log` evaluation rows are kept. Live
        sessions go by `created_at` (open or ended), their events and audit rows deleted explicitly first
        (#59)."""

        def work(conn: Any) -> dict[str, int]:
            exists = conn.execute(
                "SELECT to_regclass('practice_attempt') IS NOT NULL AS practice_attempt, "
                "to_regclass('rehearsal_session') IS NOT NULL AS rehearsal_session, "
                "to_regclass('match_log') IS NOT NULL AS match_log, "
                "to_regclass('live_session') IS NOT NULL AS live_session"
            ).fetchone()
            counts = {
                "practice_attempt": 0,
                "rehearsal_session": 0,
                "rehearsal_turn": 0,
                "match_log": 0,
                "live_session": 0,
                "live_event": 0,
                "selection_audit": 0,
            }
            if exists["practice_attempt"]:
                cur = conn.execute("DELETE FROM practice_attempt WHERE ts < %s", [cutoff])
                counts["practice_attempt"] = cur.rowcount
            if exists["rehearsal_session"]:
                cur = conn.execute(
                    "DELETE FROM rehearsal_turn WHERE session_id IN "
                    "(SELECT id FROM rehearsal_session WHERE started_at < %s)",
                    [cutoff],
                )
                counts["rehearsal_turn"] = cur.rowcount
                cur = conn.execute("DELETE FROM rehearsal_session WHERE started_at < %s", [cutoff])
                counts["rehearsal_session"] = cur.rowcount
            if exists["match_log"]:
                cur = conn.execute(
                    "DELETE FROM match_log WHERE ts < %s AND mode IS DISTINCT FROM %s",
                    [cutoff, MATCH_LOG_EVAL_MODE],
                )
                counts["match_log"] = cur.rowcount
            if exists["live_session"]:
                for child in ("live_event", "selection_audit"):
                    cur = conn.execute(
                        f"DELETE FROM {child} WHERE session_id IN "
                        "(SELECT id FROM live_session WHERE created_at < %s)",
                        [cutoff],
                    )
                    counts[child] = cur.rowcount
                cur = conn.execute("DELETE FROM live_session WHERE created_at < %s", [cutoff])
                counts["live_session"] = cur.rowcount
            return counts

        return self.db.run("purge_before", work, timeout_s=PURGE_TIMEOUT_S)


def _iso_times(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in row.items()}


_DOC_SELECT = (
    "SELECT id, title, filename, sha256, page_count, version, is_current, ingested_at, di_model, "
    "internal_detection, internal_unclassified FROM document"
)


class PgVectorRetriever:
    """Hybrid retrieval in PostgreSQL: full-text + HNSW cosine fused with RRF; synonyms expand the query."""

    name = "pgvector"

    def __init__(self, settings: Settings, db: Database | None = None) -> None:
        self._settings = settings
        self.db = db or Database(settings)

    def ping(self) -> None:
        self.db.ping()

    def search(
        self,
        query: str,
        k: int,
        context: SearchContext | None = None,
        query_vector: Sequence[float] | None = None,
    ) -> list[Candidate]:
        pool_size = max(k * 4, 20)

        def work(conn: Any) -> tuple[list[dict[str, Any]], list[str], list[str]]:
            groups = [r["data"] for r in conn.execute("SELECT data FROM synonym_group").fetchall()]
            tsquery = build_tsquery(query, groups)
            text_ranked: list[str] = []
            if tsquery:
                text_ranked = [
                    r["id"]
                    for r in conn.execute(
                        "SELECT id FROM retrieval_doc WHERE tsv @@ to_tsquery('english', %s) "
                        "ORDER BY ts_rank_cd(tsv, to_tsquery('english', %s)) DESC, id LIMIT %s",
                        [tsquery, tsquery, pool_size],
                    ).fetchall()
                ]
            vector_ranked: list[str] = []
            if query_vector is not None:
                vector_ranked = [
                    r["id"]
                    for r in conn.execute(
                        "SELECT id FROM retrieval_doc WHERE embedding IS NOT NULL "
                        "ORDER BY embedding <=> %s::vector, id LIMIT %s",
                        [vector_literal(query_vector), pool_size],
                    ).fetchall()
                ]
            ids = list(dict.fromkeys(text_ranked + vector_ranked))
            docs = (
                conn.execute(
                    "SELECT id, doc_type, block_id, parent_id, text FROM retrieval_doc WHERE id = ANY(%s)",
                    [ids],
                ).fetchall()
                if ids
                else []
            )
            return docs, text_ranked, vector_ranked

        docs, text_ranked, vector_ranked = self.db.run("search", work)
        scores = rrf_scores(*(r for r in (text_ranked, vector_ranked) if r))
        by_id = {d["id"]: d for d in docs}
        boost_parent = context.context_block_id if context else None
        out = []
        for doc_id, score in scores.items():
            d = by_id[doc_id]
            if boost_parent and d["parent_id"] == boost_parent:
                score = min(1.0, score + CONTEXT_BOOST)
            out.append(
                Candidate(d["block_id"], round(min(score, 1.0), 6), d["text"], d["doc_type"], d["parent_id"])
            )
        return sorted(out, key=lambda c: (-c.score, c.block_id))[:k]
