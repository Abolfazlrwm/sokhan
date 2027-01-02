#!/usr/bin/env python3
"""Processing time per minute of audio and peak memory on CPU.

Joins clips from a manifest into one long recording and runs it through
the same steps as POST /v1/audio/transcriptions: streaming decode,
pause-cut windows, the product engine with its configured decoding
settings, merge and post-processing. For each model it reports:

- ``load_seconds``: building the model from weights already on disk;
- ``seconds_per_audio_minute``: the median of ``--repeats`` passes, wall
  clock, with the CPU seconds of the same passes next to it;
- ``rss_after_load_mb`` and ``peak_rss_mb``: resident memory of the
  process once the model is loaded, and its peak over the whole run.

    python benchmarks/speed.py run --model small --out runs/small.json
    python benchmarks/speed.py report runs/a.json runs/b.json --out speed.json

``run`` measures one model per process, because peak memory belongs to the
process; run the models one after the other on the same machine. Linux
only: memory comes from /proc and getrusage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import sys
import time
import wave
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

SAMPLE_RATE = 16000


def build_recording(manifest: Path, minutes: float, out: Path) -> dict:
    """Join clips in manifest order up to ``minutes`` of audio; write a 16 kHz WAV."""
    import numpy as np

    parts = []
    total = 0
    for line in manifest.read_text(encoding="utf-8").splitlines()[1:]:
        audio_file = line.partition("|")[0]
        with wave.open(str(manifest.parent / audio_file), "rb") as handle:
            if handle.getframerate() != SAMPLE_RATE or handle.getnchannels() != 1:
                raise SystemExit(f"{audio_file}: expected 16 kHz mono")
            parts.append(np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2"))
        total += parts[-1].size
        if total >= minutes * 60 * SAMPLE_RATE:
            break
    else:
        raise SystemExit(f"{manifest} holds less than {minutes} minutes of audio")
    pcm = np.concatenate(parts)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm.tobytes())
    try:
        shown = manifest.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        shown = str(manifest)
    return {
        "manifest": shown,
        "clips": len(parts),
        "seconds": round(pcm.size / SAMPLE_RATE, 2),
        "frames": int(pcm.size),
        "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    }


def _rss_mb() -> float:
    for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
        if line.startswith("VmRSS:"):
            return round(int(line.split()[1]) / 1024, 1)
    raise RuntimeError("no VmRSS in /proc/self/status")


def _cpu_seconds() -> float:
    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


def transcribe_file(
    engine, path: Path, duration: float, language: str, windows: list | None = None
) -> list:
    """The steps of POST /v1/audio/transcriptions (sokhan/api/routes_openai.py).

    With ``windows``, the ``(start, end)`` seconds of every decoded window are
    appended to it.
    """
    from sokhan.config import get_settings
    from sokhan.core.audio import iter_mono_16k_blocks
    from sokhan.core.chunking import DEFAULT_OVERLAP_SECONDS, iter_chunks
    from sokhan.core.merge import merge_chunks
    from sokhan.core.postprocess import postprocess_segments

    chunk_segments = []
    chunk_starts = []
    chunks = iter_chunks(
        iter_mono_16k_blocks(path), SAMPLE_RATE, overlap_seconds=DEFAULT_OVERLAP_SECONDS
    )
    for chunk in chunks:
        chunk_segments.append(engine.transcribe(chunk.samples, SAMPLE_RATE, language))
        chunk_starts.append(chunk.start)
        if windows is not None:
            windows.append((chunk.start, chunk.end))
    merged = merge_chunks(chunk_segments, chunk_starts, DEFAULT_OVERLAP_SECONDS, duration)
    return postprocess_segments(merged, get_settings())


def build_engine(model: str) -> tuple:
    """The product engine over weights already on disk, and their commit.

    The weights are downloaded first, so loading them holds no network time.
    ``tinyasr:PACK@COMMIT`` builds the TinyASR engine (TINYASR_LIBRARY).
    """
    if model.startswith("tinyasr:"):
        from sokhan.config import get_settings
        from sokhan.core import tinyasr

        pack, revision = tinyasr.parse_spec(model)
        directory = Path(get_settings().data_dir) / "models" / "tinyasr" / revision
        tinyasr.fetch_model(pack, revision, directory)
        return tinyasr.TinyAsrTranscriber(pack=pack, revision=revision), revision

    import benchmark_wer
    from faster_whisper.utils import download_model
    from sokhan.core.transcribe import FasterWhisperTranscriber, model_revision

    model_id, pinned = benchmark_wer.parse_model_spec(model)
    revision = pinned or model_revision(model_id)
    model_path = download_model(model_id, revision=revision)
    engine = FasterWhisperTranscriber(model_size=model_path, revision=revision)
    return engine, benchmark_wer.resolved_revision(model_path) or revision


def measure(model: str, recording: Path, repeats: int, language: str) -> dict:
    import resource

    from sokhan.config import get_settings

    engine, revision = build_engine(model)
    started = time.perf_counter()
    engine._load()
    load_seconds = time.perf_counter() - started
    rss_after_load = _rss_mb()

    with wave.open(str(recording), "rb") as handle:
        duration = handle.getnframes() / handle.getframerate()
    passes = []
    for _ in range(repeats):
        wall_start, cpu_start = time.perf_counter_ns(), _cpu_seconds()
        segments = transcribe_file(engine, recording, duration, language)
        wall_ns = time.perf_counter_ns() - wall_start
        passes.append(
            {
                "wall_ns": wall_ns,
                "wall_seconds": round(wall_ns / 10**9, 2),
                "cpu_seconds": round(_cpu_seconds() - cpu_start, 2),
                "segments": len(segments),
            }
        )
    wall = statistics.median(item["wall_seconds"] for item in passes)
    cpu = statistics.median(item["cpu_seconds"] for item in passes)
    settings = get_settings()
    if model.startswith("tinyasr:"):
        from sokhan.core import tinyasr

        decoding = {
            "engine": "tinyasr",
            "beam_size": tinyasr.BEAM,
            "threads": engine.threads,
            "library_commit": os.environ.get("TINYASR_COMMIT"),
        }
    else:
        decoding = {
            "device": settings.whisper_device,
            "compute_type": settings.whisper_compute_type,
            "beam_size": settings.whisper_beam_size,
            "vad_filter": settings.whisper_vad_filter,
            "word_timestamps": settings.whisper_word_confidence,
        }
    peak_rss_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "model": model,
        "model_revision": revision,
        **decoding,
        "language": language,
        "load_seconds": round(load_seconds, 2),
        "passes": passes,
        "seconds_per_audio_minute": round(wall / (duration / 60), 2),
        "cpu_seconds_per_audio_minute": round(cpu / (duration / 60), 2),
        "real_time_factor": round(wall / duration, 3),
        "rss_after_load_mb": rss_after_load,
        "peak_rss_kib": peak_rss_kib,
        "peak_rss_mb": round(peak_rss_kib / 1024, 1),
    }


def run(args: argparse.Namespace) -> int:
    import benchmark_wer

    recording = args.workdir / "recording.wav"
    details = build_recording(args.manifest, args.minutes, recording)
    result = measure(args.model, recording, args.repeats, args.language)
    if args.model.startswith("tinyasr:"):
        from huggingface_hub import hf_hub_download
        from sokhan.core import tinyasr

        # Read the compressed files only after taking the process peak RSS sample.
        pack, revision = tinyasr.parse_spec(args.model)
        result["gzip_bytes"] = {}
        result["files_sha256"] = {}
        for name in (f"models/{pack}.tzf.gz", tinyasr.VAD_FILE):
            path = hf_hub_download(tinyasr.HUB_REPO, name, revision=revision, local_files_only=True)
            result["gzip_bytes"][name] = Path(path).stat().st_size
            result["files_sha256"][name] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    document = {
        "recording": details,
        "provenance": {
            "run_id": os.environ.get("GITHUB_RUN_ID"),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
            "job": os.environ.get("GITHUB_JOB"),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu": benchmark_wer.cpu_description(),
            "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
            "ct2_environment": {
                name: os.environ.get(name) for name in benchmark_wer.CT2_ENVIRONMENT
            },
            "packages": {
                name: metadata.version(name)
                for name in ("faster-whisper", "ctranslate2", "av", "numpy")
            },
        },
        "runs": [result],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, indent=2))
    return 0


def merge_runs(documents: list[dict], run_url: str | None = None) -> dict:
    """One document from per-model runs; refuses runs from different recordings or CPUs."""
    for key in ("recording", "provenance"):
        if len({json.dumps(document[key], sort_keys=True) for document in documents}) != 1:
            raise ValueError(f"the runs differ in {key}: measure them in one job")
    return {
        "recording": documents[0]["recording"],
        "provenance": documents[0]["provenance"],
        "run_url": run_url,
        "runs": [item for document in documents for item in document["runs"]],
    }


def markdown_table(document: dict) -> str:
    recording = document["recording"]
    cpu = document["provenance"]["cpu"]
    lines = [
        f"Recording: {recording['seconds'] / 60:.1f} min from {recording['clips']} clips. "
        f"CPU: {cpu.get('model')}, {cpu['logical_cpus']} logical CPUs.",
        "",
        "| Model | Load s | s per audio min | CPU s per audio min | RSS loaded MB | Peak RSS MB |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in document["runs"]:
        lines.append(
            f"| {item['model']} | {item['load_seconds']} | {item['seconds_per_audio_minute']} | "
            f"{item['cpu_seconds_per_audio_minute']} | {item['rss_after_load_mb']} | "
            f"{item['peak_rss_mb']} |"
        )
    return "\n".join(lines)


def report(paths: list[Path], out: Path, run_url: str | None) -> int:
    documents = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    try:
        merged = merge_runs(documents, run_url)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(markdown_table(merged))
    return 0


def main(argv: list[str] | None = None) -> int:
    import benchmark_wer

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="measure one model in this process")
    run_parser.add_argument("--model", required=True)
    run_parser.add_argument("--manifest", type=Path, default=benchmark_wer.HELDOUT_MANIFEST)
    run_parser.add_argument("--minutes", type=float, default=10.0)
    run_parser.add_argument("--repeats", type=int, default=3)
    run_parser.add_argument("--language", default="fa")
    run_parser.add_argument("--workdir", type=Path, default=Path("speed-work"))
    run_parser.add_argument("--out", type=Path, required=True)
    report_parser = commands.add_parser("report", help="merge runs measured on one machine")
    report_parser.add_argument("runs", nargs="+", type=Path)
    report_parser.add_argument("--out", type=Path, required=True)
    report_parser.add_argument("--run-url")
    args = parser.parse_args(argv)
    if args.command == "run":
        return run(args)
    return report(args.runs, args.out, args.run_url)


if __name__ == "__main__":
    raise SystemExit(main())
