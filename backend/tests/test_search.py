import re
from contextlib import contextmanager

from sokhan.core.transcribe import FakeTranscriber
from sqlalchemy import event


def _upload_and_wait(client, auth, wav_bytes, wait_for_job, filename):
    response = client.post(
        "/jobs",
        files={"file": (filename, wav_bytes, "audio/wav")},
        data={"language": "fa"},
        headers=auth,
    )
    job_id = response.json()["id"]
    return wait_for_job(client, auth, job_id)


def test_search_matches_transcript_text(client, auth, wav_bytes, wait_for_job, monkeypatch):
    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: FakeTranscriber())
    detail = _upload_and_wait(client, auth, wav_bytes, wait_for_job, "voice.wav")

    found = client.get("/search", params={"q": "سلام"}, headers=auth).json()
    assert found["total"] == 1
    assert found["items"][0]["id"] == detail["id"]

    nothing = client.get("/search", params={"q": "چیزی‌که نیست"}, headers=auth).json()
    assert nothing["total"] == 0


def test_search_matches_filename(client, auth, wav_bytes, wait_for_job, monkeypatch):
    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: FakeTranscriber())
    detail = _upload_and_wait(client, auth, wav_bytes, wait_for_job, "کلاس-ریاضی.wav")

    found = client.get("/search", params={"q": "ریاضی"}, headers=auth).json()
    assert found["total"] == 1
    assert found["items"][0]["id"] == detail["id"]


def test_search_normalizes_arabic_code_points(client, auth, wav_bytes, wait_for_job, monkeypatch):
    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: FakeTranscriber())
    _upload_and_wait(client, auth, wav_bytes, wait_for_job, "voice.wav")

    # Query typed with Arabic yeh must still match Persian text.
    found = client.get("/search", params={"q": "بر تو"}, headers=auth)
    assert found.status_code == 200
    assert found.json()["total"] >= 1


# --- v2 search keys (audit ASR-01) ------------------------------------------

import pytest  # noqa: E402
from sokhan.core.persian import normalize_for_search as _key  # noqa: E402


@pytest.mark.parametrize(
    ("stored", "query"),
    [
        ("کِتابِ خوبی بود", "کتاب"),  # diacritics in the transcript
        ("کتاب خوبی بود", "کِتاب"),  # diacritics in the query
        ("سال ۱۴۰۳ تمام شد", "1403"),  # Persian digits vs ASCII
        ("سال 1403 تمام شد", "۱۴۰۳"),
        ("سال ١٤٠٣ تمام شد", "۱۴۰۳"),  # Arabic-Indic digits
        ("\ufeb3\ufee0\ufe8e\ufee1 دوستان", "سلام"),  # presentation forms (NFKC)
        ("هوای پائیز", "پاییز"),  # hamza seat on yeh
        ("کارکنان مؤسسه", "موسسه"),  # hamza seat on waw
        ("درِ خانۀ ما", "خانه"),  # heh with yeh above
    ],
)
def test_v2_keys_fold_spelling_variants(stored, query):
    assert _key(query) in _key(stored)


def test_v2_keys_keep_distinct_words_distinct():
    assert _key("کتاب") not in _key("کتیبه")
    assert _key("12") not in _key("۱۳")


def test_migration_0006_recomputes_existing_keys(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from sokhan.migrate import alembic_config, upgrade_database

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'keys.sqlite3'}")
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0005")
        connection.execute(
            sa.text(
                "INSERT INTO users (id, email, password_hash, token_hash, plan, created_at) "
                "VALUES ('u', 'k@example.com', 'x', 't', 'free', '2026-01-01')"
            )
        )
        connection.execute(
            sa.text(
                "INSERT INTO jobs (id, user_id, filename, stored_path, language, status, "
                "progress, duration_seconds, want_summary, text, text_normalized, created_at, "
                "attempts) VALUES ('j', 'u', 'a.wav', '/x', 'fa', 'completed', 100, 1, 0, "
                ":text, :old_key, '2026-01-01', 1)"
            ),
            {"text": "سال ۱۴۰۳ کِتاب", "old_key": "سال ۱۴۰۳ کِتاب"},
        )
    upgrade_database(engine)
    with engine.connect() as connection:
        key = connection.execute(sa.text("SELECT text_normalized FROM jobs")).scalar()
    engine.dispose()
    assert key == "سال 1403 کتاب"


def test_postgres_fuzzy_match_does_not_return_unrelated_transcripts(client, auth, seeded_user):
    """`similarity > 0` used to match any transcript sharing one trigram."""
    import sokhan.db as db
    from sokhan.models import Job

    if db.get_engine().dialect.name != "postgresql":
        pytest.skip("trigram matching only exists on Postgres")
    with db.session_scope() as session:
        for job_id, text in [
            ("a", "امروز درباره هوش مصنوعی و یادگیری ماشین صحبت کردیم"),
            ("b", "دستور پخت قورمه سبزی را از مادربزرگ یاد گرفتم"),
        ]:
            session.add(
                Job(
                    id=job_id,
                    user_id=seeded_user["id"],
                    filename=f"{job_id}.wav",
                    stored_path="/x",
                    status="completed",
                    text=text,
                    text_normalized=_key(text),
                )
            )
    found = client.get("/search", params={"q": "یادگیری ماشین"}, headers=auth).json()
    assert [item["id"] for item in found["items"]] == ["a"]
    typo = client.get("/search", params={"q": "یادگیری ماشن"}, headers=auth).json()
    assert [item["id"] for item in typo["items"]] == ["a"]


_TRANSCRIPT_COLUMN = re.compile(r"\bjobs\.(text|text_normalized|original_summary)\b")


@contextmanager
def _selected_job_columns():
    """Collect the SELECT lists (not WHERE clauses) of queries on ``jobs``."""
    import sokhan.db as db

    select_lists: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        head = re.split(r"\sFROM\s", statement, maxsplit=1)[0]
        if "jobs." in head:
            select_lists.append(head)

    engine = db.get_engine()
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield select_lists
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_job_lists_never_load_transcripts(client, auth, wav_bytes, wait_for_job, monkeypatch):
    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: FakeTranscriber())
    detail = _upload_and_wait(client, auth, wav_bytes, wait_for_job, "voice.wav")
    assert detail["text"]  # the detail view still has the transcript

    with _selected_job_columns() as select_lists:
        listed = client.get("/jobs", headers=auth).json()
        found = client.get("/search", params={"q": "سلام"}, headers=auth).json()

    assert listed["items"][0]["id"] == detail["id"] == found["items"][0]["id"]
    assert listed["items"][0]["has_summary"] is False
    assert select_lists, "no job query was observed"
    assert not [head for head in select_lists if _TRANSCRIPT_COLUMN.search(head)]


def test_job_list_reports_summaries_without_loading_transcripts(
    client, auth, wav_bytes, wait_for_job, monkeypatch
):
    class FixedSummarizer:
        def summarize(self, text):
            return "خلاصه"

    monkeypatch.setattr("sokhan.worker.pipeline.get_transcriber", lambda: FakeTranscriber())
    monkeypatch.setattr("sokhan.worker.pipeline.get_summarizer", lambda: FixedSummarizer())
    response = client.post(
        "/jobs",
        files={"file": ("voice.wav", wav_bytes, "audio/wav")},
        data={"want_summary": "true"},
        headers=auth,
    )
    wait_for_job(client, auth, response.json()["id"])
    assert client.get("/jobs", headers=auth).json()["items"][0]["has_summary"] is True
