"""The listening gallery must present the recorded evidence, not invent comparisons."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
import listening_report as lab  # noqa: E402


@pytest.fixture()
def archive():
    return json.loads(lab.ARCHIVE.read_text(encoding="utf-8"))


def page(archive):
    return lab.render(archive, lab.HERE / "data")


def test_published_recordings_match_the_scored_fixture(archive):
    document = page(archive)
    assert document.count('<audio controls preload="none"') == 37
    assert document.count('data-tags="exact"') == 13
    assert document.count('data-tags="errors small-wins"') == 1
    assert "۱۹٫۶٪" in document and "۷۴٫۳٪" in document
    assert "پلیس حق و حساب بگیر" in document and "پلیس حق اعصاب بگیر." in document


def test_rows_are_matched_by_clip_not_order(archive):
    before = page(archive)
    archive["results"][0]["per_clip"].reverse()
    archive["results"].reverse()
    assert page(archive) == before


@pytest.mark.parametrize("change", ["missing", "duplicate", "reference", "hash", "total", "device"])
def test_refuses_to_publish_mismatched_evidence(archive, change):
    run = archive["results"][0]
    rows = run["per_clip"]
    if change == "missing":
        rows.pop()
    elif change == "duplicate":
        rows.append(rows[0])
    elif change == "reference":
        rows[0]["reference"] = "مرجع متفاوت"
    elif change == "hash":
        run["fixture_sha256"] = "0" * 64
    elif change == "total":
        run["errors"] += 1
    else:
        run["device"] = "webgpu"
    with pytest.raises(ValueError):
        page(archive)


def test_hypothesis_is_plain_text_and_empty_recognition_is_explicit(archive):
    rows = archive["results"][0]["per_clip"]
    rows[0]["hypothesis"] = "<مثال> & نمونه"
    rows[1]["hypothesis"] = ""
    document = page(archive)
    assert "&lt;مثال&gt; &amp; نمونه" in document
    assert "(بدون متن)" in document
