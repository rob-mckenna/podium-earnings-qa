"""`python -m app.ingest`: ingest `COLLATERAL_PDF` and print a counts-only report. Exit 1 on failure."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.adapters.factory import build_adapters
from app.config import get_settings
from app.ingest.chunker import IngestError
from app.ingest.pipeline import ingest_collateral
from app.seed import ensure_schema

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def main(argv: list[str] | None = None) -> int:
    force = "--force" in (sys.argv[1:] if argv is None else argv)
    settings = get_settings()
    path = Path(settings.collateral_pdf)
    path = path if path.is_absolute() else REPO_ROOT / path
    if not path.is_file():
        print("collateral PDF not found", file=sys.stderr)
        return 1
    try:
        adapters = build_adapters(settings)
        ensure_schema(adapters)
        report = ingest_collateral(path.read_bytes(), path.name, adapters, settings, force=force)
    except IngestError as exc:
        print(f"ingest failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary: error class only, never collateral text
        print(f"ingest failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(report.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
