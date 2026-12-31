#!/usr/bin/env python3
"""Accuracy away from clean single sentences, built from the held-out clips.

Issue #61 asks for voice notes, interviews and noisy meetings recorded with
the speakers' consent. Until such a set exists, three conditions made from
the 500 held-out clips show how the product behaves outside the clean
one-sentence case. Every condition goes through the steps of
POST /v1/audio/transcriptions (``speed.transcribe_file``) with the
product's decoding and post-processing settings:

- ``clean``: each clip as its own file, the way a short voice note arrives.
  The report also splits this run by clip length.
- ``long``: the clips joined in manifest order into recordings of about
  ``--minutes`` each and transcribed as one file, so the pause-cut windows
  and the merge step do the work. Each recording's transcript is aligned
  with its joined references, and the clean transcripts of the same clips
  are joined and aligned the same way, so the paired difference measures
  the long-file path rather than the scoring.
- ``babble``: each clip mixed with four overlapping voices taken from other
  held-out clips, at ``--snr`` dB measured over the clip's speech.

    python benchmarks/conditions.py run --condition clean --model M --out runs/clean.json
    python benchmarks/conditions.py run --condition long --model M --out runs/long.json
    python benchmarks/conditions.py run --condition babble --snr 10 --model M --out runs/b10.json
    python benchmarks/conditions.py report runs/*.json --out session.json

``--model tinyasr:PACK@COMMIT`` measures a TinyASR pack (TINYASR_LIBRARY).

Read sentences joined with their own pauses are easier than a conversation,
and mixed-in voices are not a meeting room: these runs show where the
product breaks down; they do not replace the recordings #61 asks for.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import time
import wave
from itertools import pairwise
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

import heldout  # noqa: E402
import scoring  # noqa: E402
import stats  # noqa: E402

SAMPLE_RATE = 16000
CONDITIONS = ("clean", "long", "babble")

# A 25 ms frame is speech when it is louder than a tenth of the clip's
# 90th-percentile frame, the threshold of the product's pause search.
FRAME = 400
SPEECH_RELATIVE_LEVEL = 0.1

BABBLE_VOICES = 4
PEAK = 0.99

# A last recording shorter than this joins the one before it.
MIN_RECORDING_SECONDS = 60.0

# Clip-length buckets of the clean run, in seconds.
DURATION_EDGES = (3.0, 5.0, 7.0)


def read_wav(path: Path) -> np.ndarray:
    """A 16 kHz mono 16-bit WAV as float32 in [-1, 1]."""
    with wave.open(str(path), "rb") as handle:
        if (
            handle.getframerate() != SAMPLE_RATE
            or handle.getnchannels() != 1
            or handle.getsampwidth() != 2
        ):
            raise SystemExit(f"{path}: expected 16 kHz mono 16-bit PCM")
        pcm = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2")
    return pcm.astype(np.float32) / 32768.0


def speech_bounds(samples: np.ndarray) -> tuple[int, int]:
    """First and last sample of speech; a clip without a loud frame is all speech."""
    frames = len(samples) // FRAME
    if frames == 0:
        return 0, len(samples)
    blocks = samples[: frames * FRAME].astype(np.float64).reshape(frames, FRAME)
    level = np.sqrt(np.mean(blocks * blocks, axis=1))
    loud = np.flatnonzero(level > SPEECH_RELATIVE_LEVEL * np.percentile(level, 90))
    if loud.size == 0:
        return 0, len(samples)
    return int(loud[0]) * FRAME, min(len(samples), (int(loud[-1]) + 1) * FRAME)


def mix_at_snr(
    speech: np.ndarray, noise: np.ndarray, snr_db: float, span: tuple[int, int]
) -> np.ndarray:
    """``speech`` plus ``noise`` scaled so that their power ratio over ``span`` is ``snr_db``.

    A mix that would clip is scaled down as a whole, which keeps the ratio.
    """
    start, end = span
    speech_power = float(np.mean(np.square(speech[start:end], dtype=np.float64)))
    noise_power = float(np.mean(np.square(noise[start:end], dtype=np.float64)))
    if speech_power == 0.0 or noise_power == 0.0:
        raise ValueError("speech and noise need energy inside the span")
    gain = math.sqrt(speech_power / (noise_power * 10 ** (snr_db / 10)))
    mixed = speech.astype(np.float64) + gain * noise[: len(speech)].astype(np.float64)
    peak = float(np.max(np.abs(mixed)))
    if peak > PEAK:
        mixed *= PEAK / peak
    return mixed.astype(np.float32)


def babble(target: str, length: int, voices: dict[str, np.ndarray]) -> np.ndarray:
    """``BABBLE_VOICES`` overlapping voices from clips other than ``target``.

    ``voices`` maps clip names to their speech-trimmed samples. Each voice
    plays randomly chosen clips back to back from a random point, at equal
    loudness. The choice depends only on the target's name, so every SNR
    gets the same babble at a different level.
    """
    rng = random.Random(int.from_bytes(hashlib.sha256(target.encode("utf-8")).digest()[:8], "big"))
    names = sorted(name for name, samples in voices.items() if name != target and samples.size)
    mixture = np.zeros(length, dtype=np.float64)
    for _ in range(BABBLE_VOICES):
        parts = []
        total = 0
        while total < 2 * length:
            part = voices[names[rng.randrange(len(names))]]
            parts.append(part)
            total += part.size
        voice = np.concatenate(parts).astype(np.float64)
        offset = rng.randrange(voice.size - length + 1)
        voice = voice[offset : offset + length]
        level = math.sqrt(float(np.mean(voice * voice)))
        if level > 0.0:
            mixture += voice / level
    return mixture.astype(np.float32)


def group_clips(durations: list[tuple[str, float]], minutes: float) -> list[list[str]]:
    """Consecutive clips in groups of at least ``minutes``.

    A last group shorter than ``MIN_RECORDING_SECONDS`` joins the one before.
    """
    groups: list[list[str]] = []
    current: list[str] = []
    seconds = 0.0
    for name, duration in durations:
        current.append(name)
        seconds += duration
        if seconds >= minutes * 60:
            groups.append(current)
            current, seconds = [], 0.0
    if current:
        if groups and seconds < MIN_RECORDING_SECONDS:
            groups[-1].extend(current)
        else:
            groups.append(current)
    return groups


def align(reference: list[str], hypothesis: list[str]) -> list[tuple[int | None, int | None]]:
    """A minimum-edit alignment as (reference index, hypothesis index) pairs; None is a gap.

    Of equally cheap paths the backtrace prefers a match or substitution,
    then a deletion, then an insertion.
    """
    columns = len(hypothesis) + 1
    cost = [list(range(columns))]
    for row, reference_word in enumerate(reference, start=1):
        previous = cost[-1]
        current = [row]
        for column, hypothesis_word in enumerate(hypothesis, start=1):
            current.append(
                min(
                    previous[column - 1] + (reference_word != hypothesis_word),
                    previous[column] + 1,
                    current[column - 1] + 1,
                )
            )
        cost.append(current)
    pairs: list[tuple[int | None, int | None]] = []
    row, column = len(reference), len(hypothesis)
    while row or column:
        if (
            row
            and column
            and cost[row][column]
            == cost[row - 1][column - 1] + (reference[row - 1] != hypothesis[column - 1])
        ):
            row, column = row - 1, column - 1
            pairs.append((row, column))
        elif row and cost[row][column] == cost[row - 1][column] + 1:
            row -= 1
            pairs.append((row, None))
        else:
            column -= 1
            pairs.append((None, column))
    pairs.reverse()
    return pairs


def attribute(
    reference: list[str], owners: list[int], hypothesis: list[str], clips: int
) -> tuple[list[int], list[list[str]]]:
    """Word errors and hypothesis words of each clip in one joint alignment.

    A substituted or deleted word belongs to the clip of its reference word;
    an inserted word belongs to the clip of the reference word before it,
    or to the first clip at the very start.
    """
    errors = [0] * clips
    words: list[list[str]] = [[] for _ in range(clips)]
    current = 0
    for reference_index, hypothesis_index in align(reference, hypothesis):
        if reference_index is not None:
            current = owners[reference_index]
            if (
                hypothesis_index is None
                or reference[reference_index] != hypothesis[hypothesis_index]
            ):
                errors[current] += 1
        else:
            errors[current] += 1
        if hypothesis_index is not None:
            words[current].append(hypothesis[hypothesis_index])
    return errors, words


def joint_records(names: list[str], references: dict[str, str], text: str) -> list[dict]:
    """Per-clip counts of one recording's transcript aligned with its joined references.

    ``references`` holds normalized references; ``text`` is the raw
    transcript of the whole recording.
    """
    words: list[str] = []
    owners: list[int] = []
    for index, name in enumerate(names):
        clip_words = references[name].split()
        words.extend(clip_words)
        owners.extend([index] * len(clip_words))
    errors, assigned = attribute(words, owners, scoring.normalize_for_wer(text).split(), len(names))
    records = []
    for index, name in enumerate(names):
        reference = references[name]
        hypothesis = " ".join(assigned[index])
        records.append(
            {
                "audio": name,
                "hypothesis": hypothesis,
                "errors": errors[index],
                "ref_words": len(reference.split()),
                "char_errors": scoring.edit_distance(reference, hypothesis),
                "ref_chars": len(reference),
            }
        )
    return records


def seams(windows: list[list[float]]) -> list[tuple[float, float]]:
    """Where each window hands over to the next: a point for a cut in a pause, else the overlap."""
    return [(following[0], current[1]) for current, following in pairwise(windows)]


def window_of(windows: list[list[float]], moment: float) -> int:
    for index, (start, end) in enumerate(windows):
        if start <= moment < end:
            return index
    return len(windows) - 1


def by_window(records: list[dict]) -> list[dict]:
    """One record per window holding its clips' summed counts, to resample windows."""
    totals: dict[str, dict] = {}
    for record in records:
        total = totals.setdefault(
            record["window"], {"audio": record["window"], "errors": 0, "ref_words": 0}
        )
        total["errors"] += record["errors"]
        total["ref_words"] += record["ref_words"]
    return list(totals.values())


def _rate(value: float) -> float:
    return round(value, 4)


def _interval(low: float, high: float) -> list[float]:
    return [round(low, 4), round(high, 4)]


def summarize(records: list[dict]) -> dict:
    low, high = stats.bootstrap_ci(records)
    return {
        "clips": len(records),
        "ref_words": sum(int(record["ref_words"]) for record in records),
        "wer": _rate(stats.corpus_wer(records)),
        "wer_ci95": _interval(low, high),
        "cer": _rate(stats.corpus_cer(records)),
    }


def by_duration(records: list[dict], edges: tuple[float, ...] = DURATION_EDGES) -> list[dict]:
    bounds = (0.0, *edges, math.inf)
    rows = []
    for low, high in pairwise(bounds):
        chosen = [record for record in records if low <= record["duration"] < high]
        row = {"seconds": [low, None if math.isinf(high) else high]}
        rows.append({**row, **summarize(chosen)} if chosen else {**row, "clips": 0})
    return rows


def long_summary(long_run: dict, clean_run: dict) -> dict:
    references = {clip["audio"]: clip["reference"] for clip in clean_run["per_clip"]}
    clean_text = {clip["audio"]: clip["raw_hypothesis"] for clip in clean_run["per_clip"]}
    long_records: list[dict] = []
    clean_records: list[dict] = []
    windows = forced = in_speech = 0
    for number, recording in enumerate(long_run["recordings"]):
        names = [clip["audio"] for clip in recording["clips"]]
        speech = [clip["speech"] for clip in recording["clips"]]
        handovers = seams(recording["windows"])
        windows += len(recording["windows"])
        forced += sum(1 for start, end in handovers if start < end)
        in_speech += sum(
            1 for start, end in handovers if any(low < end and start < high for low, high in speech)
        )
        groups = [
            f"{number}:{window_of(recording['windows'], (low + high) / 2)}" for low, high in speech
        ]
        joined_clean = " ".join(clean_text[name] for name in names)
        for records, text in ((long_records, recording["text"]), (clean_records, joined_clean)):
            for record, group in zip(joint_records(names, references, text), groups, strict=True):
                records.append({**record, "window": group})
    low, high = stats.bootstrap_ci(by_window(long_records))
    delta, delta_low, delta_high = stats.paired_delta_ci(
        by_window(clean_records), by_window(long_records)
    )
    return {
        "recordings": len(long_run["recordings"]),
        "audio_seconds": round(sum(item["seconds"] for item in long_run["recordings"]), 2),
        "windows": windows,
        "forced_cuts": forced,
        "cuts_in_speech": in_speech,
        "clips": len(long_records),
        "wer": _rate(stats.corpus_wer(long_records)),
        "wer_ci95": _interval(low, high),
        "cer": _rate(stats.corpus_cer(long_records)),
        "clean_joined_wer": _rate(stats.corpus_wer(clean_records)),
        "clean_joined_cer": _rate(stats.corpus_cer(clean_records)),
        "wer_delta": _rate(delta),
        "delta_ci95": _interval(delta_low, delta_high),
        "per_clip": long_records,
    }


def babble_summary(run: dict, clean_run: dict) -> dict:
    delta, low, high = stats.paired_delta_ci(clean_run["per_clip"], run["per_clip"])
    return {
        "snr_db": run["snr_db"],
        **summarize(run["per_clip"]),
        "wer_delta": _rate(delta),
        "delta_ci95": _interval(low, high),
    }


# Fields every run of one session must share.
SHARED_FIELDS = ("dataset", "manifest", "fixture_sha256", "model", "model_revision", "settings")


def build_session(runs: list[dict], run_url: str | None = None) -> dict:
    """The report: clean by clip length, long against clean, babble against clean."""
    for field in SHARED_FIELDS:
        if len({json.dumps(run[field], sort_keys=True) for run in runs}) != 1:
            raise ValueError(f"the runs differ in {field}")
    clean = [run for run in runs if run["condition"] == "clean"]
    long = [run for run in runs if run["condition"] == "long"]
    noisy = sorted(
        (run for run in runs if run["condition"] == "babble"), key=lambda run: -run["snr_db"]
    )
    if len(clean) != 1 or len(long) > 1:
        raise ValueError("a session needs exactly one clean run and at most one long run")
    if len({run["snr_db"] for run in noisy}) != len(noisy):
        raise ValueError("two babble runs share an SNR")
    clean_run = clean[0]
    return {
        "dataset": clean_run["dataset"],
        "manifest": clean_run["manifest"],
        "normalization": scoring.NORMALIZATION,
        "model": clean_run["model"],
        "model_revision": clean_run["model_revision"],
        "settings": clean_run["settings"],
        "run_url": run_url,
        "clean": {
            **summarize(clean_run["per_clip"]),
            "audio_seconds": clean_run["audio_seconds"],
            "by_duration": by_duration(clean_run["per_clip"]),
        },
        "long": long_summary(long[0], clean_run) if long else None,
        "babble": [babble_summary(run, clean_run) for run in noisy],
        "runs": runs,
    }


def _percent(value: float) -> str:
    return f"{value * 100:.2f}%"


def _points(delta: float, interval: list[float]) -> str:
    return f"{delta * 100:+.2f} ({interval[0] * 100:+.2f} to {interval[1] * 100:+.2f})"


def markdown_tables(session: dict) -> str:
    clean = session["clean"]
    lines = [
        f"Model: {session['model']} at {session['model_revision']}",
        "",
        "| Condition | Clips | WER | 95% CI | CER | WER minus clean, points (95% CI) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        f"| clean, one file per clip | {clean['clips']} | {_percent(clean['wer'])} | "
        f"{clean['wer_ci95'][0] * 100:.2f}-{clean['wer_ci95'][1] * 100:.2f} | "
        f"{_percent(clean['cer'])} | |",
    ]
    for item in session["babble"]:
        lines.append(
            f"| babble, {item['snr_db']:g} dB | {item['clips']} | {_percent(item['wer'])} | "
            f"{item['wer_ci95'][0] * 100:.2f}-{item['wer_ci95'][1] * 100:.2f} | "
            f"{_percent(item['cer'])} | {_points(item['wer_delta'], item['delta_ci95'])} |"
        )
    lines += [
        "",
        "| Clean clips by length | Clips | Words | WER | 95% CI |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in clean["by_duration"]:
        low, high = row["seconds"]
        label = f"{low:g} s and longer" if high is None else f"{low:g} to {high:g} s"
        if not row["clips"]:
            lines.append(f"| {label} | 0 | | | |")
            continue
        lines.append(
            f"| {label} | {row['clips']} | {row['ref_words']} | {_percent(row['wer'])} | "
            f"{row['wer_ci95'][0] * 100:.2f}-{row['wer_ci95'][1] * 100:.2f} |"
        )
    long = session["long"]
    if long:
        lines += [
            "",
            f"Long recordings: {long['recordings']} recordings, "
            f"{long['audio_seconds'] / 60:.1f} min, {long['windows']} windows, "
            f"{long['forced_cuts']} cut without a pause, {long['cuts_in_speech']} inside speech. "
            f"Joint WER {_percent(long['wer'])} "
            f"({long['wer_ci95'][0] * 100:.2f}-{long['wer_ci95'][1] * 100:.2f}, over windows) "
            f"against {_percent(long['clean_joined_wer'])} for the clean transcripts joined; "
            f"difference {_points(long['wer_delta'], long['delta_ci95'])} points.",
        ]
    return "\n".join(lines)


def transcribe_clips(
    engine, clips: list[dict], condition: str, snr_db: float | None, language: str, workdir: Path
) -> list[dict]:
    import speed

    voices: dict[str, np.ndarray] = {}
    if condition == "babble":
        for clip in clips:
            samples = read_wav(clip["path"])
            start, end = speech_bounds(samples)
            voices[clip["audio"]] = samples[start:end]
    records = []
    for clip in clips:
        path = clip["path"]
        samples = read_wav(path)
        if condition == "babble":
            noise = babble(clip["audio"], samples.size, voices)
            path = workdir / "mixed.wav"
            heldout.write_wav(path, mix_at_snr(samples, noise, snr_db, speech_bounds(samples)))
        duration = samples.size / SAMPLE_RATE
        segments = speed.transcribe_file(engine, path, duration, language)
        hypothesis = " ".join(segment.text for segment in segments).strip()
        records.append(
            {
                "audio": clip["audio"],
                "duration": round(duration, 3),
                "raw_hypothesis": hypothesis,
                **scoring.score_clip(clip["reference"], hypothesis),
            }
        )
    return records


def transcribe_long(
    engine, clips: list[dict], minutes: float, language: str, workdir: Path
) -> list[dict]:
    import speed

    loaded = {clip["audio"]: read_wav(clip["path"]) for clip in clips}
    groups = group_clips(
        [(name, samples.size / SAMPLE_RATE) for name, samples in loaded.items()], minutes
    )
    recordings = []
    for number, names in enumerate(groups):
        spans = []
        offset = 0
        for name in names:
            samples = loaded[name]
            start, end = speech_bounds(samples)
            spans.append(
                {
                    "audio": name,
                    "start": round(offset / SAMPLE_RATE, 3),
                    "end": round((offset + samples.size) / SAMPLE_RATE, 3),
                    "speech": [
                        round((offset + start) / SAMPLE_RATE, 3),
                        round((offset + end) / SAMPLE_RATE, 3),
                    ],
                }
            )
            offset += samples.size
        path = workdir / f"recording-{number}.wav"
        heldout.write_wav(path, np.concatenate([loaded[name] for name in names]))
        duration = offset / SAMPLE_RATE
        windows: list[tuple[float, float]] = []
        started = time.perf_counter()
        segments = speed.transcribe_file(engine, path, duration, language, windows)
        recordings.append(
            {
                "clips": spans,
                "seconds": round(duration, 2),
                "windows": [[round(start, 3), round(end, 3)] for start, end in windows],
                "text": " ".join(segment.text for segment in segments).strip(),
                "wall_seconds": round(time.perf_counter() - started, 2),
            }
        )
    return recordings


def run(args: argparse.Namespace) -> int:
    import benchmark_wer
    import speed
    from sokhan.config import get_settings

    if args.condition == "babble" and args.snr is None:
        raise SystemExit("--condition babble needs --snr")
    clips = [
        {**entry, "path": args.manifest.parent / entry["audio"]}
        for entry in benchmark_wer.load_manifest(args.manifest)
    ]
    missing = [str(clip["path"]) for clip in clips if not clip["path"].exists()]
    if missing:
        raise SystemExit(f"{len(missing)} clips are missing, first {missing[0]}")
    args.workdir.mkdir(parents=True, exist_ok=True)

    engine, revision = speed.build_engine(args.model)
    engine._load()
    started = time.perf_counter()
    if args.condition == "long":
        result = {
            "recordings": transcribe_long(engine, clips, args.minutes, args.language, args.workdir)
        }
    else:
        result = {
            "per_clip": transcribe_clips(
                engine, clips, args.condition, args.snr, args.language, args.workdir
            )
        }
    wall_seconds = time.perf_counter() - started

    settings = get_settings()
    if args.model.startswith("tinyasr:"):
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
    provenance = benchmark_wer.provenance(clips, args.manifest)
    try:
        manifest = args.manifest.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        manifest = str(args.manifest)
    document = {
        "dataset": benchmark_wer.dataset_label(args.manifest),
        "condition": args.condition,
        "snr_db": args.snr if args.condition == "babble" else None,
        "minutes": args.minutes if args.condition == "long" else None,
        "model": args.model,
        "model_revision": revision,
        "settings": {
            **decoding,
            "punctuation": settings.punctuation_enabled,
            "fa_polish": settings.fa_polish,
            "language": args.language,
        },
        "manifest": manifest,
        "fixture_sha256": provenance["fixture_sha256"],
        "audio_seconds": round(
            sum(benchmark_wer.audio_duration(clip["path"]) for clip in clips), 2
        ),
        "wall_seconds": round(wall_seconds, 2),
        "provenance": provenance,
        **result,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    if "per_clip" in result:
        print(json.dumps(summarize(result["per_clip"]), indent=2))
    else:
        recordings = result["recordings"]
        print(
            f"{len(recordings)} recordings, "
            f"{sum(len(item['windows']) for item in recordings)} windows, "
            f"{wall_seconds:.0f} s"
        )
    return 0


def report(paths: list[Path], out: Path, run_url: str | None) -> int:
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    try:
        session = build_session(runs, run_url)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(session, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(markdown_tables(session))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="transcribe and score one condition")
    run_parser.add_argument("--condition", choices=CONDITIONS, required=True)
    run_parser.add_argument("--model", required=True)
    run_parser.add_argument("--snr", type=float, help="babble level in dB (babble only)")
    run_parser.add_argument(
        "--minutes", type=float, default=10.0, help="length of each long recording"
    )
    run_parser.add_argument("--manifest", type=Path, default=heldout.HELDOUT_DIR / "manifest.csv")
    run_parser.add_argument("--language", default="fa")
    run_parser.add_argument("--workdir", type=Path, default=Path("conditions-work"))
    run_parser.add_argument("--out", type=Path, required=True)
    report_parser = commands.add_parser("report", help="pair every condition with the clean run")
    report_parser.add_argument("runs", nargs="+", type=Path)
    report_parser.add_argument("--out", type=Path, required=True)
    report_parser.add_argument("--run-url")
    args = parser.parse_args(argv)
    if args.command == "run":
        return run(args)
    return report(args.runs, args.out, args.run_url)


if __name__ == "__main__":
    raise SystemExit(main())
