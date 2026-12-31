"""WER benchmark for Sokhan's Persian speech-to-text engine.

Runs the faster-whisper engine over a fixed set of real Persian clips
(Mozilla Common Voice, fa, CC-0) with human-verified reference transcripts,
and reports word/character error rates under the scoring rules in
``scoring.py`` (normalization v3: orthographic polish, the product's
Persian normalizer, punctuation ignored).

The point of this script is reproducibility: every number printed here comes
from a run you can repeat locally, on the same public clips. Nothing is
hand-written.

Aggregation (since 1.7): WER and CER are *corpus* rates computed per
utterance - each clip is aligned on its own and the edits are summed over
all clips, divided by the total reference words/characters (the NIST/sclite
definition). Earlier releases aligned the concatenated transcripts, which
let the aligner match words across clip boundaries and understated WER by
1-2.5 points; sessions up to 1.12 still carry that figure as ``wer_joined``.
Every run also stores a 95 % bootstrap confidence interval (``wer_ci95``,
see benchmarks/stats.py), the WER with punctuation still scored
(``wer_with_punctuation``, normalization v2) and the provenance of its
inputs (fixture hash, package versions, git commit, weights revision).

Usage (from the repository root):

    python benchmarks/benchmark_wer.py --models tiny base small

With the CI regression gate and an archived session (what the weekly
benchmark workflow runs):

    python benchmarks/benchmark_wer.py --models small \
        --baseline benchmarks/results/baseline.json --max-regression 1.0 --archive

A model is a faster-whisper size name or a Hugging Face repo id; append
``@<revision>`` (a commit hash) to pin third-party weights. Every run
records the commit of the weights it actually loaded. ``tinyasr:PACK@COMMIT``
runs a TinyASR language pack instead (tinyasr_engine.py); it needs the
library built with its C API, named by ``TINYASR_LIBRARY``.

Requirements: the backend package must be importable (``pip install -e
"backend[dev]"``), plus benchmarks/requirements.txt and the faster-whisper
models themselves, which are downloaded automatically on first use (~75 MB
for tiny, ~140 MB for base, ~460 MB for small).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import wave
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

import regression  # noqa: E402
import scoring  # noqa: E402
import stats  # noqa: E402
import tinyasr_engine  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from faster_whisper.audio import decode_audio  # noqa: E402
from faster_whisper.utils import download_model  # noqa: E402
from sokhan.core.transcribe import looks_like_wrong_language  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
MANIFEST = DATA_DIR / "manifest.csv"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
HELDOUT_DIR = DATA_DIR / "heldout"
HELDOUT_MANIFEST = HELDOUT_DIR / "manifest.csv"

# Test sets whose audio and references are public; sessions on them are
# committed. Any other manifest is private (issue #61).
PUBLIC_DATASETS = {
    MANIFEST: "Mozilla Common Voice (fa), clean subset, CC-0",
    HELDOUT_MANIFEST: "Mozilla Common Voice 26.0 (fa), held-out test clips "
    "(benchmarks/heldout.py), CC-0",
}

# Settings that decide which CPU kernels CTranslate2 runs. Prebuilt wheels
# pick Intel MKL on Intel CPUs and oneDNN elsewhere, and the int8 results
# differ slightly between them; the benchmark workflows pin both.
CT2_ENVIRONMENT = ("CT2_USE_MKL", "CT2_FORCE_CPU_ISA", "ONEDNN_MAX_CPU_ISA")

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
    # Persian fine-tunes of large-v3-turbo (givia v5 converted by Sokhan,
    # the default engine; givia v3 converted by a third party). They trained
    # on fixture sentences: quote their held-out WER (benchmarks/README.md)
    "Abol0pati/whisper-large-v3-turbo-persian-ct2": "809 M",
    "MohammadBeigi/faster-whisper-large-v3-turbo-persian-int8": "809 M",
}

# v3 decode configuration: mirrors the product engine
# (backend/sokhan/core/transcribe.py) — beam 5, no initial prompt by
# default (the orthography prompt is model-dependent: it helped small but
# measurably hurt the turbo default), the VAD filter on, and the
# language-drift guard active. Decode options live in run_model() below;
# keep the two in sync when you change the engine.
DECODE_PROMPT = ""
DECODING = (
    "beam_size=5, VAD filter on, no initial prompt, "
    "language-drift guard (mirrors the product engine), CPU int8"
)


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


def parse_model_spec(spec: str) -> tuple[str, str | None]:
    """``"repo/id@revision"`` -> ``("repo/id", "revision")``; no ``@`` -> no pin."""
    model_id, separator, revision = spec.partition("@")
    if not model_id or (separator and not revision):
        raise ValueError(f"invalid model spec {spec!r}: expected NAME or NAME@REVISION")
    return model_id, revision or None


def resolved_revision(model_path: str) -> str | None:
    """Commit of a Hub snapshot directory (``.../snapshots/<commit>``), if it is one."""
    path = Path(model_path)
    return path.name if path.parent.name == "snapshots" else None


def summarize(
    model_name: str,
    per_clip: list[dict],
    clips: list[dict],
    wall_time: float,
    language: str,
    **details: object,
) -> dict:
    """A run: what was decoded (``details``), then its rates with their interval."""
    ci_low, ci_high = stats.bootstrap_ci(per_clip)
    with_punctuation = scoring.corpus_wer_with_punctuation(per_clip)
    return {
        "model": model_name,
        **details,
        "language": language,
        "clips": len(per_clip),
        "audio_seconds": round(sum(c["duration"] for c in clips), 2),
        "wall_time_seconds": round(wall_time, 2),
        "wer": round(stats.corpus_wer(per_clip), 4),
        "wer_ci95": [round(ci_low, 4), round(ci_high, 4)],
        "cer": round(stats.corpus_cer(per_clip), 4),
        "wer_with_punctuation": (
            round(with_punctuation, 4) if with_punctuation is not None else None
        ),
        "per_clip": per_clip,
    }


def run_tinyasr(spec: str, clips: list[dict], language: str) -> dict:
    """A TinyASR language pack, on the same 16 kHz audio faster-whisper decodes."""
    pack, revision = tinyasr_engine.parse_spec(spec)
    library = os.environ.get("TINYASR_LIBRARY")
    if not library:
        raise SystemExit(f"{spec}: set TINYASR_LIBRARY to libtinyasr built with --features c-api")
    with tempfile.TemporaryDirectory() as directory:
        model_path, vad_path, digests = tinyasr_engine.fetch_model(pack, revision, Path(directory))
        engine = tinyasr_engine.TinyAsr(
            Path(library), model_path, vad_path, threads=os.cpu_count() or 1
        )
    per_clip: list[dict] = []
    wall_start = time.perf_counter()
    for clip in clips:
        hypothesis = engine.transcribe(decode_audio(str(clip["path"])), language)
        scored = scoring.score_clip(clip["reference"], hypothesis)
        per_clip.append({"audio": clip["audio"], "raw_hypothesis": hypothesis, **scored})
    wall_time = time.perf_counter() - wall_start
    engine.close()
    return summarize(
        spec,
        per_clip,
        clips,
        wall_time,
        language,
        model_revision=revision,
        params="?",
        compute_type="int4",
        decoding=tinyasr_engine.DECODING,
        tinyasr={
            "library_commit": os.environ.get("TINYASR_COMMIT"),
            "library_version": engine.version,
            "rustc": os.environ.get("TINYASR_RUSTC"),
            "files_sha256": digests,
        },
    )


def run_model(model_name: str, clips: list[dict], language: str) -> dict:
    if model_name.startswith("tinyasr:"):
        return run_tinyasr(model_name, clips, language)
    model_id, revision = parse_model_spec(model_name)
    # A local CTranslate2 directory is used as is; anything else is a size
    # name or Hub repo id, downloaded (or found in the cache) at `revision`.
    if Path(model_id).is_dir():
        model_path = model_id
    else:
        model_path = download_model(model_id, revision=revision)
    model = WhisperModel(model_path, device="cpu", compute_type="int8")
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
        scored = scoring.score_clip(clip["reference"], hypothesis)
        per_clip.append({"audio": clip["audio"], "raw_hypothesis": hypothesis, **scored})

    wall_time = time.perf_counter() - wall_start
    return summarize(
        model_name,
        per_clip,
        clips,
        wall_time,
        language,
        model_revision=resolved_revision(model_path) or revision,
        params=MODEL_PARAMS.get(model_id, "?"),
        compute_type="int8",
        decoding=DECODING,
    )


def archive_label(spec: str) -> str:
    """File-name-safe model label: ``org/name@abcdef0123456789`` -> ``org_name@abcdef012345``."""
    model_id, revision = parse_model_spec(spec)
    label = model_id.replace("/", "_").replace(":", "_")
    return f"{label}@{revision[:12]}" if revision else label


def dataset_paths(manifest: Path) -> tuple[Path, Path, bool]:
    """``(audio dir, results dir, private?)`` for a manifest.

    Audio paths are relative to the manifest. A manifest other than the two
    public test sets is private (issue #61: consented recordings that never
    leave the machine): its results, which contain per-clip transcripts,
    are written next to it, never into the repository.
    """
    manifest = manifest.resolve()
    if manifest == MANIFEST.resolve():
        return DATA_DIR, RESULTS_DIR, False
    if manifest == HELDOUT_MANIFEST.resolve():
        return HELDOUT_DIR, RESULTS_DIR / "heldout", False
    return manifest.parent, manifest.parent / "results", True


def dataset_label(manifest: Path) -> str:
    for known, label in PUBLIC_DATASETS.items():
        if known.resolve() == manifest.resolve():
            return label
    return "private manifest (not published)"


def cpu_description() -> dict:
    """The CPU a session ran on: int8 decoding is not bit-identical across them."""
    description: dict = {"logical_cpus": os.cpu_count()}
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8")
    except OSError:
        description["model"] = platform.processor() or None
        return description
    fields = {}
    for line in cpuinfo.split("\n\n", 1)[0].splitlines():
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip()] = value.strip()
    description["model"] = fields.get("model name")
    description["vendor"] = fields.get("vendor_id")
    flags = set(fields.get("flags", "").split())
    description["isa"] = [
        flag for flag in ("avx2", "avx512f", "avx512_vnni", "amx_int8") if flag in flags
    ]
    return description


def provenance(clips: list[dict], manifest: Path = MANIFEST) -> dict:
    """What exactly was measured: fixture hash, package versions, commit."""
    digest = hashlib.sha256(manifest.read_bytes())
    for clip in sorted(clips, key=lambda item: item["audio"]):
        digest.update(clip["audio"].encode("utf-8"))
        digest.update(Path(clip["path"]).read_bytes())
    packages = {}
    for name in ("faster-whisper", "ctranslate2", "av", "numpy"):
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
        "cpu": cpu_description(),
        "ct2_environment": {name: os.environ.get(name) for name in CT2_ENVIRONMENT},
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
        help="audio_file|reference manifest; one other than the fixture or the held-out "
        "set (benchmarks/heldout.py) is private: results stay next to it (issue #61)",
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
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="where to write the session (default: results.json next to the results)",
    )
    args = parser.parse_args()
    for spec in args.models:
        try:
            parse_model_spec(spec)
        except ValueError as error:
            parser.error(str(error))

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
        "dataset": dataset_label(args.manifest),
        "manifest": (
            str(args.manifest)
            if private
            else args.manifest.resolve().relative_to(REPO_ROOT).as_posix()
        ),
        "normalization": scoring.NORMALIZATION,
        "aggregation": "per-utterance corpus rate: summed edits / total reference words",
        # Whisper decoding; a TinyASR run carries its own ("decoding" per run).
        "decoding": DECODING,
        "total_audio_seconds": round(total_audio, 2),
        "provenance": provenance(clips, args.manifest),
        "runs": [],
    }

    out_path = args.output or results_dir / "results.json"
    for model_name in args.models:
        print(f"\n=== {model_name} ===", flush=True)
        run = run_model(model_name, clips, args.language)
        results["runs"].append(run)
        low, high = run["wer_ci95"]
        print(
            f"WER {run['wer'] * 100:.1f}% (95% CI {low * 100:.1f}-{high * 100:.1f})  |  "
            f"CER {run['cer'] * 100:.1f}%  |  "
            f"wall {run['wall_time_seconds']}s for {run['audio_seconds']}s audio",
            flush=True,
        )
        # Saved after every model: a crash in a later, slower model must not
        # throw away the runs that already finished.
        session = json.dumps(results, ensure_ascii=False, indent=2)
        out_path.write_text(session, encoding="utf-8", newline="\n")
    print(f"\nsaved: {out_path}")

    if args.archive:
        archive_dir = results_dir / "archive"
        archive_dir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe_models = "-".join(archive_label(name) for name in args.models)
        archive_path = archive_dir / f"{stamp}-{safe_models}.json"
        archive_path.write_text(session, encoding="utf-8", newline="\n")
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
