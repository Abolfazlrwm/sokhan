#!/usr/bin/env python3
"""A held-out Common Voice test set for the Persian engines.

The 37-clip fixture overlaps the default engine's training data, which
leaves 14 clips (100 words) for an honest number. This set comes from the
test split of the Common Voice 26.0 mirror whose train and validation splits
the default engine (givia/whisper-large-v3-turbo-persian v5) trained on. The
rules were fixed before any model ran on it:

1. drop a clip whose speaker (``client_id``) is in that mirror's train or
   validation split;
2. drop a clip whose sentence, after ``normalize_for_search``, occurs in any
   of ``TEXT_SOURCES``, the datasets on the engine's model card;
3. keep one clip per speaker, so a few prolific speakers cannot dominate the
   score and clip-level bootstrap intervals stay meaningful;
4. take the first ``--size`` clips in SHA-256 order of their file name.

    python benchmarks/heldout.py select   # data/heldout/manifest.csv, selection.json
    python benchmarks/heldout.py fetch    # data/heldout/clips/*.wav
    python benchmarks/heldout.py report runs/a.json runs/b.json --out session.json

``select`` reads text columns only; ``fetch`` downloads the test split once
(about 376 MB). givia also trained on YouTube subtitles that are not public;
those sentences cannot be checked.

The other Common Voice 26.0 mirror, the one Sokhan's own fine-tunes trained
on, is deliberately not a filter: it is a cleaned subset whose train split
holds most of these test sentences, so filtering on it would keep mainly
what its cleaning removed. To score those fine-tunes, restrict a session
with ``overlap.py --manifest`` and ``stats.py --overlap``.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import wave
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

import regression  # noqa: E402
import stats  # noqa: E402
from sokhan.core.persian import normalize_for_search  # noqa: E402

HELDOUT_DIR = Path(__file__).resolve().parent / "data" / "heldout"
SAMPLE_RATE = 16000
DEFAULT_SIZE = 500

SOURCE = "aliyzd95/common_voice_26_0_fa"
SOURCE_REVISION = "842a58201a36b4618d9e1ed42f2ed88af59e57f3"


@dataclass(frozen=True)
class TextSource:
    """Sentences a model may have trained on: parquet text columns, or YODAS2 JSON."""

    label: str
    dataset: str
    revision: str
    prefixes: tuple[str, ...]
    columns: tuple[str, ...] = ()


TEXT_SOURCES = (
    TextSource(
        "common voice 26 (aliyzd95) train+validation",
        SOURCE,
        SOURCE_REVISION,
        ("data/train-", "data/validation-"),
        ("sentence",),
    ),
    TextSource(
        "fleurs fa_ir",
        "google/fleurs",
        "d5f215a493cfee7cb1c6cf53fca907904cd02f61",  # refs/convert/parquet
        ("fa_ir/",),
        ("transcription", "raw_transcription"),
    ),
    TextSource(
        "neyshekar",
        "shekar-ai/Neyshekar",
        "781130530b8e229699122d4eba89721d1e5e521a",
        ("data/",),
        ("text",),
    ),
    TextSource(
        "mana-tts",
        "MahtaFetrat/Mana-TTS",
        "698f7f7bfe7a8fc665e9c4c0ca9eea7e0d49f64f",
        ("dataset/",),
        ("transcript",),
    ),
    TextSource(
        "yodas2 fa000",
        "espnet/yodas2",
        "1b8ee741784192802c676d3a168eb5f6bbda5059",
        ("data/fa000/text/",),
    ),
)

RULES = (
    "speaker (client_id) absent from the source's train and validation splits",
    "sentence absent from every text source after normalize_for_search",
    "one clip per speaker",
    "first SIZE clips in SHA-256 order of the clip file name",
)

# The fields benchmark_wer.py copies from each per-model session.
SESSION_FIELDS = (
    "dataset",
    "manifest",
    "normalization",
    "aggregation",
    "decoding",
    "total_audio_seconds",
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def yodas_texts(handle: IO[bytes]) -> Iterator[str]:
    """Utterance texts of one YODAS2 text file: ``[{"audio_id", "text": {utt: text}}]``."""
    for entry in json.load(handle):
        yield from entry["text"].values()


def choose_clips(
    test_rows: Iterable[dict],
    training_speakers: set[str],
    seen: dict[str, set[str]],
    size: int,
) -> tuple[list[dict], dict]:
    """Apply the module's four rules; returns the clips and the counts behind them.

    `seen` maps a ``normalize_for_search`` key to the labels of the text
    sources that contain it.
    """
    dropped_for_speaker = 0
    dropped_for_sentence = 0
    matches: Counter[str] = Counter()
    candidates = []
    for row in test_rows:
        if row["client_id"] in training_speakers:
            dropped_for_speaker += 1
            continue
        labels = seen.get(normalize_for_search(row["sentence"]))
        if labels:
            dropped_for_sentence += 1
            matches.update(labels)
            continue
        candidates.append(row)

    candidates.sort(key=lambda row: _digest(row["path"]))
    chosen = []
    speakers: set[str] = set()
    for row in candidates:
        if row["client_id"] not in speakers:
            speakers.add(row["client_id"])
            chosen.append(row)
    counts = {
        "dropped_for_speaker": dropped_for_speaker,
        "dropped_for_sentence": dropped_for_sentence,
        "sentence_matches_by_source": dict(sorted(matches.items())),
        "candidates": len(candidates),
        "candidate_speakers": len(speakers),
    }
    return chosen[:size], counts


def manifest_lines(rows: Iterable[dict]) -> list[str]:
    """``audio_file|reference`` lines, the format rescore.py and benchmark_wer.py read.

    The format has no quoting, so double quotes are dropped from references
    (scoring ignores punctuation anyway) and a pipe is refused.
    """
    lines = ["audio_file|reference"]
    for row in rows:
        reference = " ".join(row["sentence"].replace('"', " ").split())
        if "|" in reference:
            raise ValueError(f"{row['path']}: a reference may not contain '|'")
        lines.append(f"clips/{PurePosixPath(row['path']).stem}.wav|{reference}")
    return lines


def merge_sessions(sessions: list[dict], run_url: str | None = None) -> dict:
    """One session from the per-model sessions of a CI matrix, with paired deltas.

    The first run is the reference: every other run gets the interval of its
    WER minus the reference's, resampled over the clips both share.
    """
    first = sessions[0]
    merged = {field: first[field] for field in SESSION_FIELDS}
    merged["run_url"] = run_url
    merged["provenance"] = first["provenance"]
    merged["runs"] = [
        {**run, "provenance": session["provenance"]}
        for session in sessions
        for run in session["runs"]
    ]
    reference = merged["runs"][0]
    merged["paired"] = []
    for run in merged["runs"][1:]:
        delta, low, high = stats.paired_delta_ci(reference["per_clip"], run["per_clip"])
        merged["paired"].append(
            {
                "reference": reference["model"],
                "model": run["model"],
                "wer_delta": round(delta, 4),
                "ci95": [round(low, 4), round(high, 4)],
            }
        )
    return merged


def markdown_table(session: dict) -> str:
    paired = {item["model"]: item for item in session["paired"]}
    lines = [
        "| Model | Clips | WER | 95% CI | CER | WER minus the first model (95% CI) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for run in session["runs"]:
        low, high = run["wer_ci95"]
        delta = ""
        if run["model"] in paired:
            item = paired[run["model"]]
            delta = (
                f"{item['wer_delta'] * 100:+.1f} "
                f"({item['ci95'][0] * 100:+.1f} to {item['ci95'][1] * 100:+.1f})"
            )
        lines.append(
            f"| {run['model']} | {run['clips']} | {run['wer'] * 100:.1f}% | "
            f"{low * 100:.1f}-{high * 100:.1f} | {run['cer'] * 100:.1f}% | {delta} |"
        )
    return "\n".join(lines)


def _repo_files(api, dataset: str, revision: str, prefixes: tuple[str, ...], suffix: str):
    files = sorted(
        name
        for name in api.list_repo_files(dataset, repo_type="dataset", revision=revision)
        if name.startswith(prefixes) and name.endswith(suffix)
    )
    if not files:
        raise SystemExit(f"no {suffix} files under {prefixes} in {dataset}@{revision}")
    return files


def _read_columns(filesystem, dataset: str, revision: str, path: str, columns: list[str]):
    import pyarrow.parquet as pq

    with filesystem.open(f"datasets/{dataset}@{revision}/{path}", "rb") as handle:
        return pq.read_table(handle, columns=columns)


def _source_texts(api, filesystem, source: TextSource) -> Iterator[str]:
    suffix = ".parquet" if source.columns else ".json"
    for path in _repo_files(api, source.dataset, source.revision, source.prefixes, suffix):
        if source.columns:
            table = _read_columns(
                filesystem, source.dataset, source.revision, path, list(source.columns)
            )
            for column in source.columns:
                yield from (str(value or "") for value in table.column(column).to_pylist())
        else:
            with filesystem.open(
                f"datasets/{source.dataset}@{source.revision}/{path}", "rb"
            ) as handle:
                yield from yodas_texts(handle)


def select(size: int, out_dir: Path) -> int:
    from huggingface_hub import HfApi, HfFileSystem

    api, filesystem = HfApi(), HfFileSystem()
    seen: dict[str, set[str]] = defaultdict(set)
    sources = []
    for source in TEXT_SOURCES:
        texts = 0
        for text in _source_texts(api, filesystem, source):
            texts += 1
            key = normalize_for_search(text)
            if key:
                seen[key].add(source.label)
        sources.append(
            {
                "label": source.label,
                "dataset": source.dataset,
                "revision": source.revision,
                "texts": texts,
            }
        )
        print(f"{source.label}: {texts} texts", flush=True)

    training_speakers: set[str] = set()
    for path in _repo_files(
        api, SOURCE, SOURCE_REVISION, ("data/train-", "data/validation-"), ".parquet"
    ):
        table = _read_columns(filesystem, SOURCE, SOURCE_REVISION, path, ["client_id"])
        training_speakers.update(table.column("client_id").to_pylist())

    test_rows = []
    for path in _repo_files(api, SOURCE, SOURCE_REVISION, ("data/test-",), ".parquet"):
        table = _read_columns(
            filesystem, SOURCE, SOURCE_REVISION, path, ["path", "client_id", "sentence"]
        )
        test_rows.extend(table.to_pylist())

    chosen, counts = choose_clips(test_rows, training_speakers, seen, size)
    if len(chosen) < size:
        raise SystemExit(f"only {len(chosen)} clips pass the rules; asked for {size}")

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = out_dir / "manifest.csv"
    manifest.write_text("\n".join(manifest_lines(chosen)) + "\n", encoding="utf-8", newline="\n")
    report = {
        "source": {
            "dataset": SOURCE,
            "revision": SOURCE_REVISION,
            "split": "test",
            "clips": len(test_rows),
        },
        "size": size,
        "rules": list(RULES),
        "training_speakers": len(training_speakers),
        "text_sources": sources,
        "unchecked": ["YouTube subtitles in givia's training data (not public)"],
        **counts,
        "chosen": len(chosen),
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "clips": [
            {
                "audio_file": f"clips/{PurePosixPath(row['path']).stem}.wav",
                "cv_path": row["path"],
                "speaker": _digest(row["client_id"])[:12],
            }
            for row in chosen
        ],
    }
    (out_dir / "selection.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps({key: value for key, value in report.items() if key != "clips"}, indent=2))
    return 0


def write_wav(path: Path, samples) -> None:
    """16-bit mono WAV; `samples` are float32 in [-1, 1] as faster-whisper decodes them."""
    import numpy as np

    pcm = np.clip(np.round(samples * 32768.0), -32768, 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm.tobytes())


def fetch(manifest: Path) -> int:
    import pyarrow.parquet as pq
    from faster_whisper.audio import decode_audio
    from huggingface_hub import HfApi, hf_hub_download

    lines = manifest.read_text(encoding="utf-8").splitlines()[1:]
    targets = {
        PurePosixPath(audio_file).stem: manifest.parent / audio_file
        for audio_file, _, _ in (line.partition("|") for line in lines)
    }
    written = 0
    for name in _repo_files(HfApi(), SOURCE, SOURCE_REVISION, ("data/test-",), ".parquet"):
        local = hf_hub_download(SOURCE, name, repo_type="dataset", revision=SOURCE_REVISION)
        for batch in pq.ParquetFile(local).iter_batches(columns=["path", "audio"], batch_size=256):
            paths = batch.column("path").to_pylist()
            audios = batch.column("audio").to_pylist()
            for path, audio in zip(paths, audios, strict=True):
                target = targets.get(PurePosixPath(path).stem)
                if target is not None:
                    write_wav(target, decode_audio(io.BytesIO(audio["bytes"]), SAMPLE_RATE))
                    written += 1
    if written != len(targets):
        raise SystemExit(f"found {written} of {len(targets)} clips in {SOURCE}@{SOURCE_REVISION}")
    print(f"wrote {written} clips under {manifest.parent / 'clips'}")
    return 0


def report(
    paths: list[Path],
    out: Path,
    run_url: str | None,
    baseline: Path | None,
    max_regression: float,
) -> int:
    sessions = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    session = merge_sessions(sessions, run_url)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(session, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(markdown_table(session))
    if baseline is None or not baseline.exists():
        print("\nno baseline: regression gate skipped")
        return 0
    problems = regression.check_regression(
        session["runs"], regression.load_baseline(baseline), max_regression
    )
    for problem in problems:
        print(f"REGRESSION: {problem}", file=sys.stderr)
    return 2 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    select_parser = commands.add_parser("select", help="write manifest.csv and selection.json")
    select_parser.add_argument("--size", type=int, default=DEFAULT_SIZE)
    select_parser.add_argument("--out", type=Path, default=HELDOUT_DIR)
    fetch_parser = commands.add_parser("fetch", help="write the manifest's clips as 16 kHz WAV")
    fetch_parser.add_argument("--manifest", type=Path, default=HELDOUT_DIR / "manifest.csv")
    report_parser = commands.add_parser(
        "report", help="merge per-model sessions, first is reference"
    )
    report_parser.add_argument("sessions", nargs="+", type=Path)
    report_parser.add_argument("--out", type=Path, required=True)
    report_parser.add_argument("--run-url")
    report_parser.add_argument("--baseline", type=Path)
    report_parser.add_argument("--max-regression", type=float, default=1.0)
    args = parser.parse_args(argv)

    if args.command == "select":
        return select(args.size, args.out)
    if args.command == "fetch":
        return fetch(args.manifest)
    return report(args.sessions, args.out, args.run_url, args.baseline, args.max_regression)


if __name__ == "__main__":
    raise SystemExit(main())
