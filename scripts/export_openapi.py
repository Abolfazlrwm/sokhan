#!/usr/bin/env python3
"""Write the API's OpenAPI document, e.g. for the public API reference.

    python scripts/export_openapi.py site/openapi.json

The document is generated from the FastAPI application itself, so the
published reference cannot drift from the code: the Pages workflow runs
this on every deploy (it is not committed). Importing the app needs no
database or broker; a throwaway DATA_DIR keeps the import side-effect free.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def build_document() -> dict:
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="sokhan-openapi-"))
    os.environ.setdefault("CELERY_ENABLED", "false")
    sys.path.insert(0, str(REPO_ROOT / "backend"))
    from sokhan.main import create_app

    document = create_app().openapi()
    document.setdefault(
        "servers", [{"url": "http://localhost:8000", "description": "self-hosted API"}]
    )
    return document


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: export_openapi.py OUTPUT.json", file=sys.stderr)
        return 2
    output = Path(argv[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    document = build_document()
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    paths = len(document.get("paths", {}))
    version = document["info"]["version"]
    print(f"wrote {output} - OpenAPI {document.get('openapi')}, {paths} paths, v{version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
