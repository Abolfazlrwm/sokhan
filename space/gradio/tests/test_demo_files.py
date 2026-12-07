"""File handling of the self-hosted Gradio demo (space/gradio/demo_files.py)."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import demo_files  # noqa: E402


@pytest.fixture()
def uploads(tmp_path, monkeypatch):
    directory = tmp_path / "gradio"
    directory.mkdir()
    monkeypatch.setenv("GRADIO_TEMP_DIR", str(directory))
    return directory


def test_an_uploaded_clip_resolves_to_its_real_path(uploads):
    clip = uploads / "abc" / "voice.wav"
    clip.parent.mkdir()
    clip.write_bytes(b"RIFF")
    assert demo_files.resolve_upload(str(clip)) == os.path.realpath(clip)


@pytest.mark.parametrize("value", [None, ""])
def test_no_upload_is_none(uploads, value):
    assert demo_files.resolve_upload(value) is None


def test_paths_outside_the_upload_directory_are_refused(uploads, tmp_path):
    outside = tmp_path / "secret.wav"
    outside.write_bytes(b"RIFF")
    assert demo_files.resolve_upload(str(outside)) is None
    assert demo_files.resolve_upload(str(uploads / ".." / "secret.wav")) is None
    assert demo_files.resolve_upload(__file__) is None


def test_directories_and_missing_files_are_refused(uploads):
    (uploads / "folder").mkdir()
    assert demo_files.resolve_upload(str(uploads / "folder")) is None
    assert demo_files.resolve_upload(str(uploads / "missing.wav")) is None


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_a_symlink_cannot_point_out_of_the_upload_directory(uploads, tmp_path):
    target = tmp_path / "private.wav"
    target.write_bytes(b"RIFF")
    link = uploads / "innocent.wav"
    link.symlink_to(target)
    assert demo_files.resolve_upload(str(link)) is None


def test_each_request_gets_its_own_subtitle_file():
    first = demo_files.write_srt("1\n00:00:00,000 --> 00:00:01,000\nسلام\n")
    second = demo_files.write_srt("1\n00:00:00,000 --> 00:00:01,000\nخداحافظ\n")
    try:
        assert first != second
        assert Path(first).read_text(encoding="utf-8").endswith("سلام\n")
        assert Path(second).read_text(encoding="utf-8").endswith("خداحافظ\n")
    finally:
        Path(first).unlink()
        Path(second).unlink()
