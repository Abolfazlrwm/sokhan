"""TokenStore tracking: job watches, persistence and legacy migration."""

import os
import stat

import pytest
from sokhan_bot.store import TokenStore


def test_track_roundtrip(tmp_path):
    store = TokenStore(str(tmp_path / "store.json"))

    assert store.tracked() == []
    store.track("job-1", 42)
    store.track("job-2", 43)

    entries = {job_id: (chat_id, since) for job_id, chat_id, since in store.tracked()}
    assert set(entries) == {"job-1", "job-2"}
    assert entries["job-1"][0] == 42
    assert entries["job-2"][0] == 43

    store.untrack("job-1")
    assert [job_id for job_id, _, _ in store.tracked()] == ["job-2"]

    store.untrack("job-2")
    assert store.tracked() == []


def test_store_persists_across_instances(tmp_path):
    path = str(tmp_path / "store.json")
    first = TokenStore(path)
    first.set(7, "token-abc")
    first.track("job-9", 7)

    second = TokenStore(path)
    assert second.get(7) == "token-abc"
    assert second.tracked() == [("job-9", 7, second.tracked()[0][2])]


def test_legacy_token_file_is_migrated(tmp_path):
    # v1.0 wrote a plain {chat_id: token} map; the new format must load it.
    path = tmp_path / "store.json"
    path.write_text('{"123": "legacy-token"}', encoding="utf-8")

    store = TokenStore(str(path))
    assert store.get(123) == "legacy-token"
    assert store.tracked() == []

    # And saving must not corrupt the migrated data.
    store.track("job-x", 123)
    reloaded = TokenStore(str(path))
    assert reloaded.get(123) == "legacy-token"
    assert [job_id for job_id, _, _ in reloaded.tracked()] == ["job-x"]


def test_forget_drops_a_token_and_persists(tmp_path):
    path = str(tmp_path / "store.json")
    store = TokenStore(path)
    store.set(42, "old-token")

    store.forget(42)
    store.forget(99)  # unknown chats are a no-op

    assert store.get(42) is None
    assert TokenStore(path).get(42) is None


def test_track_with_progress_message_roundtrip(tmp_path):
    path = str(tmp_path / "store.json")
    store = TokenStore(path)
    store.track("job-1", 42, message_id=313, progress=0.0, status="queued")

    watch = store.watch("job-1")
    assert watch["chat"] == 42
    assert watch["message_id"] == 313
    assert watch["progress"] == 0.0
    assert watch["status"] == "queued"

    store.set_progress("job-1", 55.5, "processing")
    watch = store.watch("job-1")
    assert watch["progress"] == 55.5
    assert watch["status"] == "processing"

    # All of it survives a reload.
    reloaded = TokenStore(path)
    assert reloaded.watch("job-1")["message_id"] == 313
    assert reloaded.watch("job-1")["progress"] == 55.5


def test_progress_helpers_are_noops_for_unknown_or_bare_watches(tmp_path):
    store = TokenStore(str(tmp_path / "store.json"))

    store.set_progress("ghost", 50.0, "processing")  # unknown job: no crash
    store.drop_message_id("ghost")

    store.track("job-1", 42)  # old-style watch: no message id, no progress
    assert store.watch("job-1") == {"chat": 42, "since": store.watch("job-1")["since"]}
    assert store.watch("job-1").get("message_id") is None

    store.drop_message_id("job-1")  # no message id stored: nothing to drop
    assert store.watch("job-1").get("message_id") is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_store_file_is_owner_only(tmp_path):
    path = tmp_path / "store.json"
    path.write_text('{"tokens": {}, "tracked": {}}', encoding="utf-8")
    path.chmod(0o644)  # as written by older versions

    store = TokenStore(str(path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    store.set(1, "secret-token")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("content", ["", "{not json", "[1, 2]", "\udcff"])
def test_unreadable_store_is_quarantined_not_fatal(tmp_path, content, caplog):
    path = tmp_path / "store.json"
    path.write_text(content, encoding="utf-8", errors="surrogateescape")

    store = TokenStore(str(path))

    assert store.get(1) is None and store.tracked() == []
    quarantined = list(tmp_path.glob("store.json.corrupt-*"))
    assert len(quarantined) == 1
    assert "unreadable" in caplog.text
    store.set(1, "fresh-token")
    assert TokenStore(str(path)).get(1) == "fresh-token"
