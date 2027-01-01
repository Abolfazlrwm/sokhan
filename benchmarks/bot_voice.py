"""Score matched voice-note simulations. Verification needs neither a model nor a token."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

import bot_accuracy
import bot_fixture
import reading
import scoring
import stats


def grouped(run, rows, files):
    variants = {variant: [] for variant in bot_fixture.VARIANTS}
    threshold = run["voice"]["review_below"]
    for item in run["per_clip"]:
        lines = [reading.Line(**line) for line in item["lines"]]
        if " ".join(line.text for line in lines).strip() != item["raw_hypothesis"]:
            raise ValueError("transcript and segment text differ")
        for line in lines:
            if line.review != (line.confidence is not None and line.confidence < threshold):
                raise ValueError("review flag disagrees with the recorded threshold")
        variants[item["variant"]].append(item)
    ordered = {}
    for variant, clips in variants.items():
        ordered[variant] = bot_accuracy.score_run({"per_clip": clips}, rows, files)["per_clip"]
    for group in zip(*ordered.values(), strict=True):
        if len({clip["pcm_sha256"] for clip in group}) != len(group):
            raise ValueError("two conditions have identical samples")
    return ordered


def review_counts(clips):
    flagged = [c for c in clips if any(line["review"] for line in c["lines"])]
    return {
        "clips_with_word_errors": sum(c["errors"] > 0 for c in clips),
        "flagged_with_word_errors": sum(c["errors"] > 0 for c in flagged),
        "flagged_without_word_errors": sum(c["errors"] == 0 for c in flagged),
        "empty_transcripts": sum(not c["hypothesis"] for c in clips),
    }


def compare_views(clips, rows):
    references = dict(rows)
    views = {"raw": [], "study": []}
    for clip in clips:
        name = clip["audio"]
        lines = [reading.Line(**line) for line in clip["lines"]]
        for key, render in (("raw", reading.raw), ("study", reading.paragraphs)):
            views[key].append(
                {"audio": name, **scoring.score_clip(references[name], render(lines))}
            )
    return {
        key: bot_accuracy.comparison(clips, view, labels=("reply", key))
        for key, view in views.items()
    }


def score(run):
    rows, files, keep = bot_accuracy.fixture()
    ordered = grouped(run, rows, files)
    held = {name: [c for c in group if c["audio"] in keep] for name, group in ordered.items()}
    comparisons = {}
    for base, variant in (("wav", "opus"), ("opus", "hiss"), ("opus", "band")):
        comparisons[variant] = bot_accuracy.comparison(
            held[base], held[variant], labels=(base, variant)
        )
    return {
        "held_out_audio": sorted(keep),
        "trained_on": bot_accuracy.TRAINED_ON,
        "overlap_report_sha256": hashlib.sha256(bot_accuracy.REPORT.read_bytes()).hexdigest(),
        "normalization": scoring.NORMALIZATION,
        "resamples": stats.DEFAULT_ITERATIONS,
        "seed": stats.DEFAULT_SEED,
        "comparisons": comparisons,
        "review": {key: review_counts(clips) for key, clips in held.items()},
        "opus_views": compare_views(held["opus"], rows),
    }


def verify(path: Path):
    document = json.loads(path.read_text(encoding="utf-8"))
    if score(document["run"]) != document["held_out"]:
        raise ValueError("voice-note results do not reproduce")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("record", "cpu", "verify"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "verify":
        verify(args.path)
        return
    _, files, _ = bot_accuracy.fixture()
    fingerprint = bot_fixture.fingerprint(files)
    if args.action == "cpu":
        run = bot_accuracy.cpu_run(fingerprint, voice=True)
    else:
        run = bot_accuracy.gpu_run(fingerprint, endpoint="/voice_test")
    document = {
        "run_id": os.environ["GITHUB_RUN_ID"],
        "scorer_source": os.environ["GITHUB_SHA"],
        "space": None if args.action == "cpu" else bot_accuracy.SPACE,
        "run": run,
        "held_out": score(run),
    }
    args.path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(document["held_out"]["comparisons"], indent=2))


if __name__ == "__main__":
    main()
