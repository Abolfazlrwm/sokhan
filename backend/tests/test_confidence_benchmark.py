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
