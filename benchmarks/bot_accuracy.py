"""Compare the live ZeroGPU bot with a CPU run of the same transcription path."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import overlap
import scoring
import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
sys.path.insert(0, str(ROOT / "bot" / "space"))

import bot_fixture  # noqa: E402

CLIPS = overlap.MANIFEST.parent / "clips"
REPORT = ROOT / "benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json"
TRAINED_ON = ["train", "validation"]
SPACE = "Abol0pati/sokhan-bot"


def fixture():
    rows = overlap.load_fixture()
    files = bot_fixture.recordings(CLIPS)
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    manifest = hashlib.sha256(overlap.MANIFEST.read_bytes()).hexdigest()
    names = {name for name, _ in rows}
    if len(rows) != 37 or len(names) != 37 or names != {f"clips/{name}" for name in files}:
        raise ValueError("incomplete or duplicate fixture")
    if (
        report["fixture_manifest_sha256"] != manifest
        or report["matching"] != overlap.MATCHING
        or len(report["fixture"]) != len(rows)
        or {entry["audio"] for entry in report["fixture"]} != names
    ):
        raise ValueError("overlap.py report does not cover this manifest")
    keep = stats.held_out_audio(report, TRAINED_ON)
    if len(keep) != 14:
        raise ValueError("the held-out set changed; review the protocol")
    return rows, files, keep


def cpu_run(fingerprint, *, voice=False):
    from benchmark_wer import cpu_description
    from sokhan.core.transcribe import (
        DEFAULT_ENGINE,
        PINNED_MODEL_REVISIONS,
        FasterWhisperTranscriber,
    )

    engine = FasterWhisperTranscriber(
        model_size=DEFAULT_ENGINE,
        revision=PINNED_MODEL_REVISIONS[DEFAULT_ENGINE],
        device="cpu",
        compute_type="int8",
    )
    description = cpu_description()

    def decode(windows, language):
        from transcription import SAMPLE_RATE

        return [engine.transcribe(window, SAMPLE_RATE, language) for window in windows], description

    result = bot_fixture.measure(CLIPS, fingerprint, decode, "int8", voice=voice)
    result["source"] = os.environ["GITHUB_SHA"]
    result["kernels"] = {
        key: os.getenv(key) for key in ("CT2_USE_MKL", "CT2_FORCE_CPU_ISA", "ONEDNN_MAX_CPU_ISA")
    }
    return result


def gpu_run(fingerprint, endpoint="/fixture"):
    from gradio_client import Client

    client = Client(SPACE, token=os.environ["HF_TOKEN"], verbose=False)
    return json.loads(client.predict(fingerprint, api_name=endpoint))


def score_run(run, rows, files):
    clips = {item["audio"]: item for item in run["per_clip"]}
    if len(clips) != len(rows) or len(run["per_clip"]) != len(rows):
        raise ValueError("missing or duplicate transcript")
    scored = []
    for audio, reference in rows:
        clip = clips[audio]
        if clip["sha256"] != files[Path(audio).name]:
            raise ValueError(f"wrong recording: {audio}")
        scored.append({**clip, **scoring.score_clip(reference, clip["raw_hypothesis"])})
    return {**run, "per_clip": scored}


def comparison(cpu, gpu, *, labels=("cpu", "gpu")):
    baseline, candidate = labels
    result = {
        "clips": len(cpu),
        "same_normalized_text": sum(
            a["hypothesis"] == b["hypothesis"] for a, b in zip(cpu, gpu, strict=True)
        ),
    }
    for name, metric, counts in (
        ("wer", stats.corpus_wer, stats.clip_counts),
        ("cer", stats.corpus_cer, stats.clip_char_counts),
    ):
        scores = {}
        for device, clips in ((baseline, cpu), (candidate, gpu)):
            errors, units = zip(*(counts(clip) for clip in clips), strict=True)
            scores[device] = {
                "errors": sum(errors),
                "units": sum(units),
                "rate": metric(clips),
                "ci95": list(stats.bootstrap_ci(clips, metric=metric)),
            }
        delta, low, high = stats.paired_delta_ci(cpu, gpu, metric=metric)
        scores[f"{candidate}_minus_{baseline}"] = {"delta": delta, "ci95": [low, high]}
        result[name] = scores
    return result


def session(cpu, gpu):
    rows, files, keep = fixture()
    for key in ("settings", "revision", "model"):
        if cpu[key] != gpu[key]:
            raise ValueError(f"mismatched {key}")
    if (cpu["compute_type"], gpu["compute_type"]) != ("int8", "int8_float16"):
        raise ValueError("unexpected compute types")
    for package in ("faster-whisper", "ctranslate2", "av"):
        if cpu["versions"][package] != gpu["versions"][package]:
            raise ValueError(f"mismatched {package}")
    cpu, gpu = (score_run(run, rows, files) for run in (cpu, gpu))
    for a, b in zip(cpu["per_clip"], gpu["per_clip"], strict=True):
        if a["pcm_sha256"] != b["pcm_sha256"]:
            raise ValueError(f"different input samples: {a['audio']}")
    return {
        "space": SPACE,
        "normalization": scoring.NORMALIZATION,
        "overlap_report_sha256": hashlib.sha256(REPORT.read_bytes()).hexdigest(),
        "trained_on": TRAINED_ON,
        "held_out_audio": sorted(keep),
        "resamples": stats.DEFAULT_ITERATIONS,
        "seed": stats.DEFAULT_SEED,
        "held_out": comparison(*(stats.restrict_to(run, keep)["per_clip"] for run in (cpu, gpu))),
        "full_fixture_includes_training_overlap": comparison(cpu["per_clip"], gpu["per_clip"]),
        "cpu": cpu,
        "gpu": gpu,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("cpu", "gpu", "score", "verify"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "verify":
        saved = json.loads(args.path.read_text(encoding="utf-8"))
        rebuilt = session(saved["cpu"], saved["gpu"])
        if {**rebuilt, "run_id": saved["run_id"]} != saved:
            raise ValueError("the stored session no longer reproduces")
        print(json.dumps(rebuilt["held_out"], indent=2))
        return
    if args.action == "score":
        cpu, gpu = [json.loads(Path(f"{device}.json").read_text()) for device in ("cpu", "gpu")]
        result = session(cpu, gpu)
        result["run_id"] = os.environ["GITHUB_RUN_ID"]
        print(json.dumps(result["held_out"], indent=2))
    else:
        _, files, _ = fixture()
        measure = cpu_run if args.action == "cpu" else gpu_run
        result = measure(bot_fixture.fingerprint(files))
    args.path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
