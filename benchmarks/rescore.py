#!/usr/bin/env python3
"""Re-score a stored benchmark session under the current scoring rules.

Decoding is the expensive part of a session; scoring is not. Every session
stores each clip's transcript, so a change of the scoring rules (normalization
v2 -> v3 in 1.13) applies to past sessions exactly, without re-running a
model:

    python benchmarks/rescore.py benchmarks/results/archive/<session>.json
    python benchmarks/rescore.py benchmarks/results/results.json \\
        --write benchmarks/results/results.json

References come from the manifest, matched by audio path. Hypotheses come
from each clip's ``raw_hypothesis``; sessions that predate it stored only
the normalized hypothesis, which is used instead — the v3 normalizer is
idempotent over v1/v2 output, a property the tests check on every archived
session.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import scoring
import stats

MANIFEST = Path(__file__).resolve().parent / "data" / "manifest.csv"
_RESCORED_RUN_FIELDS = ("wer", "wer_ci95", "cer", "wer_with_punctuation")


def load_references(manifest: Path = MANIFEST) -> dict[str, str]:
    """``{audio: raw reference}`` from an ``audio_file|reference`` manifest."""
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "audio_file|reference":
        raise ValueError(f"{manifest}: expected an audio_file|reference header")
    references = {}
    for line in lines[1:]:
        audio, separator, reference = line.partition("|")
        if separator and reference.strip():
            references[audio] = reference.strip()
    return references


def rescore_run(run: dict, references: dict[str, str]) -> dict:
    """A copy of `run` whose per-clip records and totals follow `scoring`."""
    per_clip = []
    for clip in run["per_clip"]:
        reference = references.get(clip["audio"])
        if reference is None:
            raise KeyError(f"{clip['audio']} is not in the manifest")
        hypothesis = clip.get("raw_hypothesis", clip.get("hypothesis", ""))
        per_clip.append({**clip, **scoring.score_clip(reference, hypothesis)})
    low, high = stats.bootstrap_ci(per_clip)
    with_punctuation = scoring.corpus_wer_with_punctuation(per_clip)
    if with_punctuation is not None:
        with_punctuation = round(with_punctuation, 4)
    return {
        **run,
        "wer": round(stats.corpus_wer(per_clip), 4),
        "wer_ci95": [round(low, 4), round(high, 4)],
        "cer": round(stats.corpus_cer(per_clip), 4),
        "wer_with_punctuation": with_punctuation,
        "per_clip": per_clip,
    }


def rescore_document(document: dict, references: dict[str, str]) -> dict:
    """A copy of a stored session with every run re-scored."""
    previous = document.get("normalization")
    rescored = {
        **document,
        "normalization": scoring.NORMALIZATION,
        "runs": [rescore_run(run, references) for run in document.get("runs", [])],
    }
    if previous != scoring.NORMALIZATION:
        rescored["rescored"] = {"tool": "benchmarks/rescore.py", "previous_normalization": previous}
    return rescored


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("results", type=Path, help="stored session (results JSON)")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--write", type=Path, help="write the re-scored session here")
    args = parser.parse_args(argv)

    document = json.loads(args.results.read_text(encoding="utf-8"))
    if not isinstance(document.get("runs"), list):
        parser.error(f"{args.results} is not a benchmark_wer.py session")
    try:
        rescored = rescore_document(document, load_references(args.manifest))
    except (KeyError, ValueError) as error:
        print(f"cannot re-score: {error}", file=sys.stderr)
        return 1

    print(f"normalization: {document.get('normalization')}\n            -> {scoring.NORMALIZATION}")
    print("\n| Model | Clips | WER before | WER (95% CI) | CER before | CER |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for before, after in zip(document["runs"], rescored["runs"], strict=True):
        low, high = after["wer_ci95"]
        print(
            f"| {after['model']} | {len(after['per_clip'])} | {before['wer'] * 100:.1f}% | "
            f"{after['wer'] * 100:.1f}% ({low * 100:.1f}-{high * 100:.1f}) | "
            f"{before['cer'] * 100:.1f}% | {after['cer'] * 100:.1f}% |"
        )
    if args.write:
        args.write.write_text(
            json.dumps(rescored, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
        )
        print(f"\nsaved: {args.write}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
