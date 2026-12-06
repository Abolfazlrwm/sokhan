"""Training data hygiene: no eval leakage, capped duplicates, speaker-disjoint split."""

import csv
import sys
from pathlib import Path

import pytest

TRAINING_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRAINING_DIR))

import prepare_common_voice as prep  # noqa: E402
from splits import speaker_disjoint_split  # noqa: E402

FIELDS = ["client_id", "path", "sentence", "up_votes", "down_votes", "duration"]


def _write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as sink:
        writer = csv.DictWriter(sink, fieldnames=FIELDS, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _row(client, path, sentence, **extra):
    return {
        "client_id": client,
        "path": path,
        "sentence": sentence,
        "up_votes": 3,
        "down_votes": 0,
        "duration": "2.0",
        **extra,
    }


def _select(rows, cv_root, holdout, **overrides):
    options = dict(
        min_text_chars=4,
        min_seconds=1.0,
        max_seconds=30.0,
        max_hours=0.0,
        max_per_sentence=2,
        duration_of=lambda path: 2.0,
    )
    options.update(overrides)
    return prep.select_rows(rows, cv_root, holdout, **options)


@pytest.fixture()
def cv_root(tmp_path):
    root = tmp_path / "cv-fa"
    (root / "clips").mkdir(parents=True)
    _write(root / "test.tsv", [_row("spk-test", "t1.mp3", "جملهٔ آزمون رسمی")])
    _write(root / "dev.tsv", [_row("spk-dev", "d1.mp3", "جملهٔ توسعه")])
    return root


def test_official_eval_clips_speakers_and_sentences_are_held_out(cv_root):
    holdout = prep.load_eval_holdout(cv_root)
    rows = [
        _row("spk-a", "t1.mp3", "یک جملهٔ دیگر"),  # same clip as test
        _row("spk-test", "a2.mp3", "جملهٔ تازهٔ گوینده"),  # test speaker
        _row("spk-b", "b1.mp3", "جملهٔ آزمونِ رسمی"),  # test sentence, other spelling
        _row("spk-c", "c1.mp3", "جملهٔ کاملاً تازه"),  # clean
    ]
    records, skipped = _select(rows, cv_root, holdout)
    assert [record["client_id"] for record in records] == ["spk-c"]
    assert skipped == {"eval_clip": 1, "eval_speaker": 1, "eval_sentence": 1}


def test_overlap_guard_can_be_disabled(cv_root):
    rows = [_row("spk-test", "t1.mp3", "جملهٔ آزمون رسمی")]
    records, _ = _select(rows, cv_root, None)
    assert len(records) == 1


def test_duplicate_sentences_are_capped(cv_root):
    rows = [_row(f"spk-{i}", f"c{i}.mp3", "سلام دنیا") for i in range(5)]
    records, skipped = _select(rows, cv_root, prep.EvalHoldout(), max_per_sentence=2)
    assert len(records) == 2
    assert skipped["duplicate_sentence"] == 3
    unlimited, _ = _select(rows, cv_root, prep.EvalHoldout(), max_per_sentence=0)
    assert len(unlimited) == 5


def test_votes_text_and_duration_filters_still_apply(cv_root):
    rows = [
        _row("a", "a.mp3", "کو"),  # too short
        _row("b", "b.mp3", "رأی منفی دارد", down_votes=1),
        _row("c", "c.mp3", "خیلی طولانی است", duration="45"),
        _row("d", "d.mp3", "رکورد سالم و درست"),
    ]
    records, skipped = _select(rows, cv_root, prep.EvalHoldout())
    assert [record["client_id"] for record in records] == ["d"]
    assert skipped == {"text": 1, "votes": 1, "duration": 1}


def test_split_never_shares_a_speaker_and_is_reproducible():
    rows = [{"client_id": f"spk-{i % 7}", "audio": f"{i}.wav"} for i in range(70)]
    train, held_out = speaker_disjoint_split(rows, 0.2, seed=1403)
    assert {r["client_id"] for r in train}.isdisjoint({r["client_id"] for r in held_out})
    assert len(train) + len(held_out) == 70
    assert len(held_out) >= 14
    again = speaker_disjoint_split(rows, 0.2, seed=1403)
    assert (train, held_out) == again
    other = speaker_disjoint_split(rows, 0.2, seed=7)
    assert other != (train, held_out)


def test_split_handles_missing_speaker_ids_and_guards_edge_cases():
    rows = [{"audio": f"{i}.wav"} for i in range(10)]
    train, held_out = speaker_disjoint_split(rows, 0.3, seed=1)
    assert len(held_out) == 3 and len(train) == 7
    with pytest.raises(ValueError):
        speaker_disjoint_split([{"client_id": "x"}] * 5, 0.2, seed=1)
    with pytest.raises(ValueError):
        speaker_disjoint_split(rows, 1.5, seed=1)
