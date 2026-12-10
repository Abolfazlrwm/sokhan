"""Run the real Sokhan API with the deterministic fake engine, for E2E tests.

Everything is the production code path - routes, auth, quotas, the inline
pipeline, post-processing, exports - except the speech engine, which is
swapped for ``FakeTranscriber`` so the browser tests need no model download.
The fake engine is injected here, never through configuration, so a
production deployment cannot be switched to it by accident.

    python scripts/e2e_backend.py            # API on 127.0.0.1:8765

Emails (password reset, verification) are written to
``$SOKHAN_E2E_DATA/mail-outbox`` instead of being sent.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

data_dir = Path(os.environ.get("SOKHAN_E2E_DATA") or tempfile.mkdtemp(prefix="sokhan-e2e-"))
data_dir.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DATA_DIR", str(data_dir))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(data_dir / 'e2e.sqlite3').as_posix()}")
os.environ.setdefault("CELERY_ENABLED", "false")
os.environ.setdefault("AUTH_COOKIE_SECURE", "false")
# Email goes to DATA_DIR/mail-outbox as .eml files; the browser tests read
# the reset and verification links from there.
os.environ.setdefault("MAIL_BACKEND", "file")

import uvicorn  # noqa: E402
from sokhan.core.transcribe import FakeTranscriber, set_transcriber  # noqa: E402

set_transcriber(FakeTranscriber())

from sokhan.main import create_app  # noqa: E402

if __name__ == "__main__":
    port = int(os.environ.get("SOKHAN_E2E_PORT", "8765"))
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")
