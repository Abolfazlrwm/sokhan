"""Uncertainty for the WER benchmark: bootstrap confidence intervals.

On a small test set a WER difference of a few points between two engines
can be noise. This module puts numbers on that, using only the per-clip
results every run already stores:

- ``bootstrap_ci`` resamples clips with replacement and reports the
  percentile interval of the *corpus* WER (total errors / total reference
  words), the statistic the README quotes.
- ``paired_delta_ci`` resamples the *same* clips for two runs and reports
  the interval of the WER difference; when it contains 0, the fixture
  cannot tell the two engines apart.

Old result files work too: a clip's error count is recovered exactly as
``round(wer * ref_words)`` when the explicit ``errors`` field is missing.

A model fine-tuned on Common Voice may have trained on fixture sentences.
``--overlap`` takes a report from ``overlap.py`` and ``--trained-on`` the
splits the model saw; every figure is then computed on the held-out clips
only, whose sentences occur in none of those splits.

Usage::

    python benchmarks/stats.py benchmarks/results/results.json
    python benchmarks/stats.py results/a.json --compare results/b.json \
        --model-a small --model-b small
    python benchmarks/stats.py results/a.json --compare results/b.json \
        --overlap results/overlap/aliyzd95-common_voice_26_0_fa.json \
        --trained-on train validation
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Callable, Sequence
from pathlib import Path

DEFAULT_ITERATIONS = 2000
DEFAULT_SEED = 1403  # fixed: the same file always yields the same interval


def clip_counts(clip: dict) -> tuple[int, int]:
    """(word errors, reference words) of one per-clip record."""
    ref_words = int(clip.get("ref_words", 0))
    if "errors" in clip:
        return int(clip["errors"]), ref_words
    return int(round(float(clip.get("wer", 0.0)) * ref_words)), ref_words


def clip_char_counts(clip: dict) -> tuple[int, int]:
    """(character errors, reference characters) of one per-clip record."""
    ref_chars = int(clip.get("ref_chars", len(str(clip.get("reference", "")).strip())))
    if "char_errors" in clip:
        return int(clip["char_errors"]), ref_chars
    return int(round(float(clip.get("cer", 0.0)) * ref_chars)), ref_chars


def corpus_cer(clips: Sequence[dict]) -> float:
    errors = chars = 0
    for clip in clips:
        clip_errors, clip_chars = clip_char_counts(clip)
        errors += clip_errors
        chars += clip_chars
    return errors / chars if chars else 0.0


def corpus_wer(clips: Sequence[dict]) -> float:
    errors = words = 0
    for clip in clips:
        clip_errors, clip_words = clip_counts(clip)
        errors += clip_errors
        words += clip_words
    return errors / words if words else 0.0


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def bootstrap_ci(
    clips: Sequence[dict],
    iterations: int = DEFAULT_ITERATIONS,
    confidence: float = 0.95,
    seed: int = DEFAULT_SEED,
    *,
    metric: Callable[[Sequence[dict]], float] = corpus_wer,
) -> tuple[float, float]:
    """Percentile bootstrap interval over clips (corpus WER by default)."""
    if not clips:
        return 0.0, 0.0
    rng = random.Random(seed)
    samples = [metric([clips[rng.randrange(len(clips))] for _ in clips]) for _ in range(iterations)]
    tail = (1.0 - confidence) / 2.0
    return _percentile(samples, tail), _percentile(samples, 1.0 - tail)


def paired_delta_ci(
    clips_a: Sequence[dict],
    clips_b: Sequence[dict],
    iterations: int = DEFAULT_ITERATIONS,
    confidence: float = 0.95,
    seed: int = DEFAULT_SEED,
    *,
    metric: Callable[[Sequence[dict]], float] = corpus_wer,
) -> tuple[float, float, float]:
    """(delta, low, high) for metric(b) - metric(a) on the clips both runs share."""
    by_audio_b = {clip["audio"]: clip for clip in clips_b}
    pairs = [(clip, by_audio_b[clip["audio"]]) for clip in clips_a if clip["audio"] in by_audio_b]
    if not pairs:
        raise ValueError("the two runs share no clips")
    rng = random.Random(seed)
    deltas = []
    for _ in range(iterations):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        deltas.append(metric([b for _, b in sample]) - metric([a for a, _ in sample]))
    delta = metric([b for _, b in pairs]) - metric([a for a, _ in pairs])
    tail = (1.0 - confidence) / 2.0
    return delta, _percentile(deltas, tail), _percentile(deltas, 1.0 - tail)


def summarize_run(run: dict) -> dict:
    low, high = bootstrap_ci(run["per_clip"])
    return {
        "model": run["model"],
        "clips": len(run["per_clip"]),
        "wer": round(corpus_wer(run["per_clip"]), 4),
        "wer_ci95": [round(low, 4), round(high, 4)],
        "cer": round(corpus_cer(run["per_clip"]), 4),
    }


def held_out_audio(report: dict, trained_on: Sequence[str]) -> set[str]:
    """Fixture clips whose sentence occurs in none of the `trained_on` splits.

    Raises ValueError for a split the overlap report did not scan: an
    unchecked split must never pass as clean.
    """
    unknown = sorted(set(trained_on) - set(report.get("splits", {})))
    if unknown:
        raise ValueError(f"overlap report did not scan split(s): {', '.join(unknown)}")
    excluded = set(trained_on)
    return {
        item["audio"]
        for item in report.get("fixture", [])
        if not excluded.intersection(item.get("found_in", []))
    }


def restrict_to(run: dict, audio: set[str]) -> dict:
    """A copy of `run` scored on the clips in `audio` only."""
    return {**run, "per_clip": [clip for clip in run["per_clip"] if clip["audio"] in audio]}


def _load_runs(path: Path) -> dict[str, dict]:
    """The runs of a session; browser_asr.mjs sessions keep them under ``results``."""
    document = json.loads(path.read_text(encoding="utf-8"))
    return {run["model"]: run for run in document.get("runs") or document.get("results", [])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap confidence intervals for WER results")
    parser.add_argument("results", type=Path)
    parser.add_argument("--compare", type=Path, help="second results file for a paired delta")
    parser.add_argument("--model-a", help="model in RESULTS to compare (default: first)")
    parser.add_argument("--model-b", help="model in --compare to compare (default: first)")
    parser.add_argument("--overlap", type=Path, help="training-overlap report from overlap.py")
    parser.add_argument(
        "--trained-on",
        nargs="+",
        default=[],
        help="splits of the --overlap dataset the model trained on; their sentences are excluded",
    )
    args = parser.parse_args(argv)
    if bool(args.overlap) != bool(args.trained_on):
        parser.error("--overlap and --trained-on go together")

    runs = _load_runs(args.results)
    other = _load_runs(args.compare) if args.compare else {}
    if args.overlap:
        report = json.loads(args.overlap.read_text(encoding="utf-8"))
        try:
            keep = held_out_audio(report, args.trained_on)
        except ValueError as error:
            parser.error(str(error))
        total = len(report.get("fixture", []))
        print(
            f"held-out subset: {len(keep)} of {total} clips (sentences absent from "
            f"{report.get('dataset')} {', '.join(args.trained_on)})\n"
        )
        runs = {name: restrict_to(run, keep) for name, run in runs.items()}
        other = {name: restrict_to(run, keep) for name, run in other.items()}
    for run in runs.values():
        summary = summarize_run(run)
        low, high = summary["wer_ci95"]
        print(
            f"{summary['model']:<45} WER {summary['wer'] * 100:5.1f}%  "
            f"95% CI [{low * 100:.1f}, {high * 100:.1f}]  ({summary['clips']} clips)"
        )
    if args.compare:
        run_a = runs[args.model_a] if args.model_a else next(iter(runs.values()))
        run_b = other[args.model_b] if args.model_b else next(iter(other.values()))
        delta, low, high = paired_delta_ci(run_a["per_clip"], run_b["per_clip"])
        verdict = "inconclusive (interval contains 0)" if low <= 0 <= high else "significant"
        print(
            f"\ndelta {run_b['model']} - {run_a['model']}: {delta * 100:+.1f} points, "
            f"95% CI [{low * 100:+.1f}, {high * 100:+.1f}] -> {verdict}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
