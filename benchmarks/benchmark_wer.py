"""WER benchmark for Sokhan's Persian speech-to-text engine.

Runs the faster-whisper engine over a fixed set of real Persian clips
(Mozilla Common Voice, fa, CC-0) with human-verified reference transcripts,
and reports word/character error rates after the same Persian text
normalization the product uses for search.

The point of this script is reproducibility: every number printed here comes
from a run you can repeat locally, on the same public clips. Nothing is
hand-written.

Aggregation (since 1.7): WER and CER are *corpus* rates computed per
utterance - each clip is aligned on its own and the edits are summed over
all clips, divided by the total reference words/characters (the NIST/sclite
definition). Earlier releases aligned the concatenated transcripts, which
let the aligner match words across clip boundaries and understated WER by
1-2.5 points; that legacy figure is still recorded as ``wer_joined``. Every
run also stores a 95 % bootstrap confidence interval (``wer_ci95``, see
benchmarks/stats.py) and the provenance of its inputs (fixture hash,
package versions, git commit).

Usage (from the repository root):

    python benchmarks/benchmark_wer.py --models tiny base small

With the CI regression gate and an archived session (what the weekly
benchmark workflow runs):

    python benchmarks/benchmark_wer.py --models small \
        --baseline benchmarks/results/baseline.json --max-regression 1.0 --archive

Requirements: the backend package must be importable (``pip install -e
"backend[dev]"``), plus ``jiwer`` (in benchmarks/requirements.txt) and the
faster-whisper models themselves, which are downloaded automatically on
first use (~75 MB for tiny, ~140 MB for base, ~460 MB for small).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import subprocess
import sys
import time
import wave
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

import jiwer  # noqa: E402
import regression  # noqa: E402
import stats  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from sokhan.core.fa_polish import polish_transcript  # noqa: E402
from sokhan.core.persian import normalize_persian  # noqa: E402
from sokhan.core.transcribe import looks_like_wrong_language  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
MANIFEST = DATA_DIR / "manifest.csv"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

# Model parameter counts, straight from the Whisper paper / model cards.
MODEL_PARAMS = {
    "tiny": "39 M",
    "base": "74 M",
    "small": "244 M",
    "medium": "769 M",
    "large-v3": "1.55 B",
    "large-v3-turbo": "809 M",
    "turbo": "809 M",
    # Sokhan fine-tuned checkpoints published on the Hub
    "Abol0pati/whisper-tiny-fa-sokhan": "39 M",
    "Abol0pati/whisper-small-fa-sokhan": "244 M",
}

# v3 decode configuration: mirrors the product engine
# (backend/sokhan/core/transcribe.py) — beam 5, no initial prompt by
# default (the orthography prompt is model-dependent: it helped small but
# measurably hurt the turbo default), the VAD filter on, and the
# language-drift guard active. Decode options live in run_model() below;
# keep the two in sync when you change the engine.
DECODE_PROMPT = ""


def load_manifest(manifest: Path = MANIFEST) -> list[dict[str, str]]:
    """Load an ``audio_file|reference`` manifest (default: the shipped fixture)."""
    rows: list[dict[str, str]] = []
    with manifest.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter="|"):
            text = row["reference"].strip()
            if text:
                rows.append({"audio": row["audio_file"], "reference": text})
    return rows


def audio_duration(path: Path) -> float:
    """Probe the duration of a wav file without decoding it fully."""
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def normalize_for_wer(text: str) -> str:
    """v2: polish, then Sokhan's Persian normalizer, then collapse whitespace.

    Both the reference and the hypothesis go through the exact same
    pipeline, so normalization cannot favor either side. The polish step
    (v2) repairs orthography only — ZWNJ placement, split imperatives,
    Arabic look-alikes, digits — so aligning the two sides this way stays
    fair while measuring what the product actually stores.
    """
    normalized = normalize_persian(polish_transcript(text))
    return " ".join(normalized.split())


def run_model(model_name: str, clips: list[dict], language: str) -> dict:
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    per_clip: list[dict] = []
    wall_start = time.perf_counter()

    for clip in clips:
        path = clip["path"]
        segments, info = model.transcribe(
            str(path),
            language=language,
            beam_size=5,
            vad_filter=True,
        )
        hypothesis = " ".join(segment.text for segment in segments).strip()
        if looks_like_wrong_language(hypothesis, language):
            # Mirror the product engine's drift retry (single source of
            # truth: sokhan.core.transcribe.looks_like_wrong_language).
            retry, _info = model.transcribe(
                str(path),
                language=language,
                beam_size=5,
                vad_filter=True,
                temperature=0.0,
                condition_on_previous_text=False,
            )
            hypothesis = " ".join(segment.text for segment in retry).strip()
        hypothesis = hypothesis.strip()
        reference = normalize_for_wer(clip["reference"])
        hypothesis_normalized = normalize_for_wer(hypothesis)

        ref_words = reference.split()
        hyp_words = hypothesis_normalized.split()
        word_edits, char_edits = edit_counts(reference, hypothesis_normalized)

        per_clip.append(
            {
                "audio": clip["audio"],
                "reference": reference,
                "hypothesis": hypothesis_normalized,
                "raw_hypothesis": hypothesis,
                "wer": round(word_edits / len(ref_words), 4) if ref_words else 0.0,
                "cer": round(char_edits / len(reference), 4) if reference else 0.0,
                "errors": word_edits,
                "char_errors": char_edits,
                "ref_words": len(ref_words),
                "ref_chars": len(reference),
                "hyp_words": len(hyp_words),
            }
        )

    wall_time = time.perf_counter() - wall_start
    joined_ref = " ".join(c["reference"] for c in per_clip)
    joined_hyp = " ".join(c["hypothesis"] for c in per_clip)
    # Legacy figure only (cross-utterance alignment understates WER).
    joined_wer = jiwer.wer(joined_ref, joined_hyp) if joined_hyp.strip() else 1.0
    ci_low, ci_high = stats.bootstrap_ci(per_clip)

    return {
        "model": model_name,
        "params": MODEL_PARAMS.get(model_name, "?"),
        "compute_type": "int8",
        "language": language,
        "clips": len(per_clip),
        "audio_seconds": round(sum(c["duration"] for c in clips), 2),
        "wall_time_seconds": round(wall_time, 2),
        "wer": round(stats.corpus_wer(per_clip), 4),
        "wer_ci95": [round(ci_low, 4), round(ci_high, 4)],
        "cer": round(stats.corpus_cer(per_clip), 4),
        "wer_joined": round(joined_wer, 4),
        "per_clip": per_clip,
    }


def edit_counts(reference: str, hypothesis: str) -> tuple[int, int]:
    """(word edits, character edits) of one utterance; empty output = all deleted."""
    if not reference:
        return 0, 0
    if not hypothesis.strip():
        return len(reference.split()), len(reference)
    words = jiwer.process_words(reference, hypothesis)
    chars = jiwer.process_characters(reference, hypothesis)
    return (
        words.substitutions + words.deletions + words.insertions,
        chars.substitutions + chars.deletions + chars.insertions,
    )


def dataset_paths(manifest: Path) -> tuple[Path, Path, bool]:
    """``(audio dir, results dir, private?)`` for a manifest.

    Audio paths are relative to the manifest. A manifest other than the
    shipped fixture is private (issue #61: consented recordings that never
    leave the machine): its results, which contain per-clip transcripts,
    are written next to it, never into the repository.
    """
    manifest = manifest.resolve()
    if manifest == MANIFEST.resolve():
        return DATA_DIR, RESULTS_DIR, False
    return manifest.parent, manifest.parent / "results", True


def provenance(clips: list[dict], manifest: Path = MANIFEST) -> dict:
    """What exactly was measured: fixture hash, package versions, commit."""
    digest = hashlib.sha256(manifest.read_bytes())
    for clip in sorted(clips, key=lambda item: item["audio"]):
        digest.update(clip["audio"].encode("utf-8"))
        digest.update(Path(clip["path"]).read_bytes())
    packages = {}
    for name in ("faster-whisper", "ctranslate2", "jiwer", "av", "numpy"):
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    return {
        "fixture_sha256": digest.hexdigest(),
        "packages": packages,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "git_commit": commit,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models",
        nargs="+",
        default=["tiny", "base", "small"],
        help="faster-whisper model sizes to benchmark (default: tiny base small)",
    )
    parser.add_argument("--language", default="fa", help="language hint passed to the engine")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=MANIFEST,
        help="audio_file|reference manifest; another than the shipped fixture is treated "
        "as private: results stay next to it (issue #61)",
    )
    parser.add_argument(
        "--archive",
        action="store_true",
        help="also write a timestamped copy of this session under results/archive/",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="baseline JSON; the WER gate compares runs against it",
    )
    parser.add_argument(
        "--max-regression",
        type=float,
        default=1.0,
        help="tolerated WER increase in percentage points before the gate fails (default: 1.0)",
    )
    args = parser.parse_args()

    data_dir, results_dir, private = dataset_paths(args.manifest)
    if private and args.archive:
        parser.error(
            "--archive records public fixture sessions; it is refused for a private manifest"
        )
    entries = load_manifest(args.manifest)
    clips = []
    for entry in entries:
        path = data_dir / entry["audio"]
        if not path.exists():
            print(f"missing clip: {path}", file=sys.stderr)
            continue
        clips.append({**entry, "path": path, "duration": audio_duration(path)})

    if not clips:
        print("no clips to benchmark", file=sys.stderr)
        return 1

    total_audio = sum(c["duration"] for c in clips)
    print(f"clips: {len(clips)}  |  total audio: {total_audio:.1f}s  |  language: {args.language}")

    results_dir.mkdir(exist_ok=True)
    results = {
        "dataset": (
            "private manifest (not published)"
            if private
            else "Mozilla Common Voice (fa), clean subset, CC-0"
        ),
        "manifest": str(args.manifest) if private else "benchmarks/data/manifest.csv",
        "normalization": "v2: polish + normalize_persian applied to both reference and hypothesis",
        "aggregation": "per-utterance corpus rate: summed edits / total reference words",
        "decoding": "beam_size=5, VAD filter on, no initial prompt, "
        "language-drift guard (mirrors the product engine), CPU int8",
        "total_audio_seconds": round(total_audio, 2),
        "provenance": provenance(clips, args.manifest),
        "runs": [],
    }

    for model_name in args.models:
        print(f"\n=== {model_name} ===", flush=True)
        run = run_model(model_name, clips, args.language)
        results["runs"].append(run)
        low, high = run["wer_ci95"]
        print(
            f"WER {run['wer'] * 100:.1f}% (95% CI {low * 100:.1f}-{high * 100:.1f})  |  "
            f"CER {run['cer'] * 100:.1f}%  |  "
            f"wall {run['wall_time_seconds']}s for {run['audio_seconds']}s audio"
        )

    out_path = results_dir / "results.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nsaved: {out_path}")

    if args.archive:
        archive_dir = RESULTS_DIR / "archive"
        archive_dir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe_models = "-".join(name.replace("/", "_") for name in args.models)
        archive_path = archive_dir / f"{stamp}-{safe_models}.json"
        archive_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"archived: {archive_path}")

    if args.baseline:
        problems = regression.check_regression(
            results["runs"], regression.load_baseline(args.baseline), args.max_regression
        )
        if problems:
            for problem in problems:
                print(f"REGRESSION: {problem}", file=sys.stderr)
            return 2
        print("regression gate passed")

    print("\n| Model | Params | WER (95% CI) | CER |")
    print("| --- | --- | --- | --- |")
    for run in results["runs"]:
        low, high = run["wer_ci95"]
        print(
            f"| {run['model']} | {run['params']} | {run['wer'] * 100:.1f}% "
            f"({low * 100:.1f}-{high * 100:.1f}) | {run['cer'] * 100:.1f}% |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
