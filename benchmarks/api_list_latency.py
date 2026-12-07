"""Latency of the job list endpoint with long stored transcripts.

The dashboard re-reads ``GET /jobs`` every 3 s while a job runs, so its
cost with a realistic archive matters. This seeds a throwaway SQLite
database with ``--jobs`` completed jobs whose transcripts are ``--chars``
characters long (45,000 is roughly a one-hour Persian talk), then times
``--rounds`` warm requests in-process through the ASGI test client.

    python benchmarks/api_list_latency.py --jobs 100 --chars 45000

Numbers are relative (one machine, SQLite, no network); compare runs of
the same command before and after a change.
"""

import argparse
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--jobs", type=int, default=100)
    parser.add_argument("--chars", type=int, default=45_000)
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="sokhan-list-bench-"))
    os.environ["DATABASE_URL"] = f"sqlite:///{workdir / 'bench.sqlite3'}"
    os.environ["DATA_DIR"] = str(workdir / "data")
    os.environ["CELERY_ENABLED"] = "false"
    os.environ["LOG_LEVEL"] = "ERROR"

    import sokhan.db as db
    from fastapi.testclient import TestClient
    from sokhan.auth import generate_token, hash_password, token_hash
    from sokhan.main import create_app
    from sokhan.models import Job, User
    from sqlalchemy import event

    db.reset()
    engine = db.configure(os.environ["DATABASE_URL"])
    db.create_all()

    sentence = "این یک جملهٔ آزمایشی برای سنجش کارایی فهرست کارهاست. "
    transcript = (sentence * (args.chars // len(sentence) + 1))[: args.chars]
    token = generate_token()
    with db.session_scope() as session:
        user = User(
            email="bench@example.com",
            password_hash=hash_password("bench-password"),
            token_hash=token_hash(token),
        )
        session.add(user)
        session.flush()
        for index in range(args.jobs):
            session.add(
                Job(
                    user_id=user.id,
                    filename=f"talk-{index}.mp3",
                    stored_path=str(workdir / f"{index}.mp3"),
                    status="completed",
                    progress=100.0,
                    duration_seconds=3600.0,
                    text=transcript,
                    text_normalized=transcript,
                    summary="خلاصهٔ سه جمله‌ای.",
                )
            )

    statements: list[str] = []
    event.listen(
        engine,
        "before_cursor_execute",
        lambda conn, cursor, statement, *rest: statements.append(statement),
    )
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app()) as client:
        for _ in range(3):
            client.get("/jobs", headers=headers)
        statements.clear()
        timings = []
        for _ in range(args.rounds):
            started = time.perf_counter()
            response = client.get("/jobs", headers=headers)
            timings.append((time.perf_counter() - started) * 1000)
            response.raise_for_status()
    engine.dispose()

    timings.sort()
    print(f"jobs={args.jobs} transcript_chars={args.chars} rounds={args.rounds}")
    p90 = timings[int(len(timings) * 0.9) - 1]
    print(f"median_ms={statistics.median(timings):.1f} p90_ms={p90:.1f}")
    print(f"statements_per_request={len(statements) / args.rounds:.1f}")
    print(f"response_bytes={len(response.content)}")


if __name__ == "__main__":
    main()
