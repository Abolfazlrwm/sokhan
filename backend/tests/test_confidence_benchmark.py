"""benchmarks/confidence.py: the evidence behind per-segment confidence."""

import json
import sys
from pathlib import Path

import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import confidence  # noqa: E402
import stats  # noqa: E402

SESSION = BENCHMARKS_DIR / "results" / "confidence-2026-12-10.json"
WORD_SESSION = BENCHMARKS_DIR / "results" / "word-confidence-2026-12-10.json"
OVERLAP = BENCHMARKS_DIR / "results" / "overlap" / "aliyzd95-common_voice_26_0_fa.json"


def test_spearman_follows_the_ranks_and_shares_ties():
    assert confidence.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert confidence.spearman([1, 2, 3, 4], [9, 7, 5, 1]) == pytest.approx(-1.0)
    # Ties take their average rank: [1.5, 1.5, 3] against [1, 2, 3].
    assert confidence.spearman([5, 5, 7], [1, 2, 3]) == pytest.approx(0.866, abs=1e-3)


def test_flag_table_counts_errors_caught_and_clean_clips_flagged():
    records = [
        {"audio": "a", "errors": 3, "wer": 0.5, "words": 0.70},
        {"audio": "b", "errors": 1, "wer": 0.2, "words": 0.95},
        {"audio": "c", "errors": 0, "wer": 0.0, "words": 0.85},
        {"audio": "d", "errors": 0, "wer": 0.0, "words": 0.97},
    ]

    [row] = confidence.flag_table(records, "words", [0.9])

    assert row == {
        "threshold": 0.9,
        "error_clips_flagged": 1,
        "error_clips": 2,
        "errors_in_flagged_clips": 3,
        "errors": 4,
        "clean_clips_flagged": 1,
        "clean_clips": 2,
    }


@pytest.mark.skipif(not SESSION.exists(), reason="no stored confidence session")
def test_stored_session_reproduces_its_summary():
    """The README's figures are recomputed from the stored per-clip records."""
    session = json.loads(SESSION.read_text(encoding="utf-8"))
    report = json.loads(OVERLAP.read_text(encoding="utf-8"))
    held_out = stats.held_out_audio(report, session["trained_on"])

    assert confidence.analyse(session["records"], held_out) == session["summary"]
    assert session["identical_text"] == len(session["records"]) == 37
    summary = session["summary"]
    assert summary["held_out"]["clips"] == 14
    # Mean word probability ranks clips by errors better than the window value.
    for subset in ("all", "held_out"):
        ranks = summary[subset]["spearman_vs_wer"]
        assert ranks["words"] < ranks["window"] < 0


def test_token_probabilities_follow_joins_splits_and_trimmed_words():
    assert confidence.token_probabilities(
        "سلام بر تو.", [("سلام", 0.95), ("بر", 0.9), ("تو", 0.3)]
    ) == [
        0.95,
        0.9,
        0.3,
    ]
    # Joined tokens take the least likely part: "می" + "کنم", "بی" + "پوش".
    assert confidence.token_probabilities("میکنم", [("می", 0.9), ("کنم", 0.4)]) == [0.4]
    engine = [("میگه", 0.97), ("بی", 0.5), ("پوش", 0.8), ("بی", 0.9), ("بین", 0.6)]
    assert confidence.token_probabilities("می‌گه بپوش ببین.", engine) == [0.97, 0.5, 0.6]
    # Words that are not in the text do not shift the rest.
    trimmed = [("متن", 0.9), ("تکراری", 0.8), ("ادامه", 0.95), ("گفتار", 0.6)]
    assert confidence.token_probabilities("ادامه گفتار", trimmed) == [0.95, 0.6]
    assert confidence.token_probabilities("سلام ، خوبی", [("سلام", 0.9), ("خوبی", 0.8)]) == [
        0.9,
        None,
        0.8,
    ]


def test_matched_words_pairs_identical_words_through_the_edit_alignment():
    reference = ["من", "رو", "ممنوع", "میکنی"]
    assert confidence.matched_words(reference, ["تو", *reference]) == [
        False,
        True,
        True,
        True,
        True,
    ]
    assert confidence.matched_words(["الف", "ب"], ["الف", "پ"]) == [True, False]


def test_scored_words_aligns_engine_words_with_the_scored_text():
    # "می" + "کنی؟" are one scored word; it takes the lower probability.
    engine = [["من", 0.95], ["رو", 0.9], ["ممنوع", 0.97], ["می", 0.5], ["کنی؟", 0.6]]
    assert confidence.scored_words("من رو ممنوع میکنی ؟", engine) == [
        (0.95, False),
        (0.9, False),
        (0.97, False),
        (0.5, False),
    ]
    wrong_last = [["سلام", 0.9], ["بر", 0.3], ["تا", 0.2]]
    assert confidence.scored_words("سلام بر تو", wrong_last)[-1] == (0.2, True)


def test_word_flag_table_counts_flagged_and_wrong_words():
    rows = confidence.word_flag_table([(0.9, False), (0.3, False), (0.2, True)], [0.25, 0.5])
    assert rows == [
        {"threshold": 0.25, "words": 3, "wrong_words": 1, "flagged": 1, "wrong_flagged": 1},
        {"threshold": 0.5, "words": 3, "wrong_words": 1, "flagged": 2, "wrong_flagged": 1},
    ]


@pytest.mark.skipif(not WORD_SESSION.exists(), reason="no stored word-confidence session")
def test_stored_word_session_reproduces_its_summary():
    """The word-review threshold is recomputed from the stored per-word scores."""
    session = json.loads(WORD_SESSION.read_text(encoding="utf-8"))
    report = json.loads(OVERLAP.read_text(encoding="utf-8"))
    held_out = stats.held_out_audio(report, session["trained_on"])
    references = {clip["audio"]: clip["reference"] for clip in confidence.load_clips()}

    assert (
        confidence.analyse(session["records"], held_out, references=references)
        == (session["summary"])
    )
    assert all(record["word_scores"] for record in session["records"])
