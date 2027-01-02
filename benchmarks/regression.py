"""WER regression gate for the benchmark fixture.

Deliberately free of heavy imports (no faster-whisper) so CI and
tests can exercise the gate logic without downloading model weights.
"""

import argparse
import json
from fractions import Fraction
from pathlib import Path


def load_baseline(path: str | Path) -> dict[str, float]:
    """Read a baseline file ({"models": {"<name>": {"wer": ...}}}) into {name: wer}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        name: float(entry["wer"])
        for name, entry in data.get("models", {}).items()
        if isinstance(entry, dict) and "wer" in entry
    }


def check_regression(runs: list[dict], baseline: dict[str, float], max_points: float) -> list[str]:
    """Human-readable regressions for runs whose model has a recorded baseline.

    `max_points` is the tolerated WER increase in percentage points; a run
    that is better than the baseline never fails the gate.
    """
    problems: list[str] = []
    for run in runs:
        recorded = baseline.get(str(run.get("model")))
        if recorded is None:
            continue
        delta = (float(run["wer"]) - recorded) * 100  # percentage points
        if delta > max_points:
            problems.append(
                f"{run['model']}: WER {float(run['wer']) * 100:.1f}% is {delta:.1f} "
                f"points above the recorded baseline {recorded * 100:.1f}% "
                f"(allowed: +{max_points:.1f})"
            )
    return problems


def check_release(baseline: dict, candidate: dict, references: dict, commit: str) -> list[str]:
    import history
    import scoring
    import stats

    if not commit or len(references) != 500:
        raise ValueError("expected a commit and the full 500-clip fixture")
    fixture = baseline["provenance"]["fixture_sha256"]
    if not fixture or candidate["provenance"]["fixture_sha256"] != fixture:
        raise ValueError("fixture changed")
    for session in (baseline, candidate):
        if session["normalization"] != scoring.NORMALIZATION:
            raise ValueError("incompatible normalization")
    previous = {run["model"]: run for run in baseline["runs"]}
    current = {run["model"]: run for run in candidate["runs"]}
    if (
        not previous
        or len(previous) != len(baseline["runs"])
        or len(current) != len(candidate["runs"])
        or current.keys() != previous.keys()
    ):
        raise ValueError("baseline and candidate need the same unique engines")
    problems = []
    for name, old in previous.items():
        run = current[name]
        if run["provenance"]["git_commit"] != commit:
            raise ValueError(f"{name}: result is not from the release commit")
        if run["language"] != old["language"] or run["model_revision"] != old["model_revision"]:
            raise ValueError(f"{name}: review the changed model revision or language")
        left = history.validate(old, references, fixture)
        right = history.validate(run, references, fixture)
        for label, edits, units in (
            ("WER", "errors", "ref_words"),
            ("CER", "char_errors", "ref_chars"),
        ):
            if sum(c[edits] for c in right) <= sum(c[edits] for c in left):
                continue

            def rate(rows, error_key=edits, unit_key=units):
                return Fraction(sum(c[error_key] for c in rows), sum(c[unit_key] for c in rows))

            delta, low, high = stats.paired_delta_ci(left, right, metric=rate)
            if low > 0 or (label == "WER" and delta > Fraction(1, 100)):
                problems.append(f"{name}: {label} delta {delta}, paired 95% CI [{low}, {high}]")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify the complete held-out session before release"
    )
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    record = json.loads((root / "results/heldout/baseline.json").read_text(encoding="utf-8"))
    baseline = json.loads((root.parent / record["session"]).read_text(encoding="utf-8"))
    if not record["run_url"] or baseline["run_url"] != record["run_url"]:
        raise ValueError("wrong baseline session")
    if set(record["models"]) != {row["model"] for row in baseline["runs"]}:
        raise ValueError("incomplete baseline")
    rows = (root / "data/heldout/manifest.csv").read_text(encoding="utf-8").splitlines()[1:]
    references = dict(row.split("|", 1) for row in rows)
    candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
    problems = check_release(baseline, candidate, references, args.commit)
    if problems:
        raise SystemExit("\n".join(problems))
    print("Complete held-out session passed the paired release gate.")


if __name__ == "__main__":
    main()
