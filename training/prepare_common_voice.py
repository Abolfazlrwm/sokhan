"""Prepare a Common Voice (fa) training manifest for Whisper fine-tuning.

Reads a Common Voice release directory (the layout every CV release ships:
``clips/`` plus ``validated.tsv``), filters the usable rows, and writes a
JSONL manifest consumed by ``train_whisper_lora.py``.

Usage:

    python training/prepare_common_voice.py \
        --cv-root ~/datasets/cv-corpus-XX/fa \
        --output training/data/common-voice-fa \
        --max-hours 100

Durations come from the TSV's ``duration`` column when the release ships one;
Common Voice releases do not, so the script falls back to reading audio
headers with soundfile (no full decode - fast enough for the whole corpus).

No evaluation leakage (audit TRN-01): ``validated.tsv`` also lists every clip
of Common Voice's official ``test``/``dev`` splits. When those TSVs are present
the script drops their clips, every clip of their speakers, and every
recording of their sentences, so a model trained on the manifest can be
evaluated on the official splits honestly. ``--allow-eval-overlap`` turns the
guard off (not recommended).

Duplicate sentences (TRN-03): popular prompts are recorded by many speakers;
``--max-per-sentence`` (default 2) caps how often one sentence enters the
manifest so the model does not overfit the text. Records carry ``client_id``
for the speaker-disjoint eval split in ``train_whisper_lora.py``.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

from sokhan.core.persian import normalize_for_search  # noqa: E402

VALIDATED_TSV = "validated.tsv"
EVAL_TSVS = ("test.tsv", "dev.tsv")
MIN_UPVOTES = 2  # Common Voice convention: two positive votes to trust a clip


def sentence_key(text: str) -> str:
    """Spelling-insensitive identity of a sentence (Persian-aware)."""
    return normalize_for_search(text)


@dataclass
class EvalHoldout:
    """Clips, speakers and sentences of the official test/dev splits."""

    paths: set[str] = field(default_factory=set)
    speakers: set[str] = field(default_factory=set)
    sentences: set[str] = field(default_factory=set)

    def reason(self, row: dict) -> str | None:
        if (row.get("path") or "") in self.paths:
            return "eval_clip"
        if row.get("client_id") and row["client_id"] in self.speakers:
            return "eval_speaker"
        if sentence_key(row.get("sentence") or "") in self.sentences:
            return "eval_sentence"
        return None


def load_eval_holdout(cv_root: Path) -> EvalHoldout:
    holdout = EvalHoldout()
    for name in EVAL_TSVS:
        path = cv_root / name
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as source:
            for row in csv.DictReader(source, delimiter="\t"):
                holdout.paths.add(row.get("path") or "")
                if row.get("client_id"):
                    holdout.speakers.add(row["client_id"])
                holdout.sentences.add(sentence_key(row.get("sentence") or ""))
    holdout.paths.discard("")
    holdout.sentences.discard("")
    return holdout


def select_rows(
    rows: Iterable[dict],
    cv_root: Path,
    holdout: EvalHoldout | None,
    *,
    min_text_chars: int,
    min_seconds: float,
    max_seconds: float,
    max_hours: float,
    max_per_sentence: int,
    duration_of: Callable[[Path], float],
) -> tuple[list[dict], Counter]:
    """Filter validated rows into manifest records; returns (records, skip counts)."""
    records: list[dict] = []
    skipped: Counter = Counter()
    per_sentence: Counter = Counter()
    total_seconds = 0.0
    for row in rows:
        sentence = (row.get("sentence") or "").strip()
        if len(sentence) < min_text_chars:
            skipped["text"] += 1
            continue
        up_votes = int(row.get("up_votes") or 0)
        down_votes = int(row.get("down_votes") or 0)
        if down_votes > 0 or up_votes < MIN_UPVOTES:
            skipped["votes"] += 1
            continue
        if holdout is not None:
            reason = holdout.reason(row)
            if reason:
                skipped[reason] += 1
                continue
        key = sentence_key(sentence)
        if max_per_sentence and per_sentence[key] >= max_per_sentence:
            skipped["duplicate_sentence"] += 1
            continue
        audio_path = cv_root / "clips" / (row.get("path") or "")
        raw_duration = (row.get("duration") or "").strip()
        try:
            if raw_duration:
                duration = float(raw_duration)
            elif audio_path.exists():
                duration = duration_of(audio_path)
            else:
                skipped["duration"] += 1
                continue
        except Exception:  # noqa: BLE001 - unreadable clip or bad value, drop the row
            skipped["duration"] += 1
            continue
        if duration < min_seconds or duration > max_seconds:
            skipped["duration"] += 1
            continue
        if max_hours and total_seconds + duration > max_hours * 3600:
            break
        per_sentence[key] += 1
        records.append(
            {
                "audio": str(audio_path),
                "text": sentence,
                "duration_seconds": round(duration, 3),
                "client_id": row.get("client_id") or "",
            }
        )
        total_seconds += duration
    return records, skipped


def probe_duration(audio_path: Path) -> float:
    """Read the clip duration from the audio header (no full decode)."""
    try:
        import soundfile as sf
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise SystemExit(
            "soundfile is required to probe clip durations; pip install soundfile"
        ) from exc
    info = sf.info(str(audio_path))
    return info.frames / info.samplerate


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cv-root", type=Path, required=True, help="Common Voice fa release directory"
    )
    parser.add_argument("--output", type=Path, required=True, help="JSONL manifest output path")
    parser.add_argument("--min-seconds", type=float, default=1.0, help="drop shorter clips")
    parser.add_argument("--max-seconds", type=float, default=30.0, help="drop longer clips")
    parser.add_argument(
        "--max-hours", type=float, default=0.0, help="stop after this many hours (0 = all)"
    )
    parser.add_argument(
        "--min-text-chars", type=int, default=4, help="drop transcripts shorter than this"
    )
    parser.add_argument(
        "--max-per-sentence",
        type=int,
        default=2,
        help="keep at most this many recordings of one sentence (0 = unlimited)",
    )
    parser.add_argument(
        "--allow-eval-overlap",
        action="store_true",
        help="keep clips, speakers and sentences of test.tsv/dev.tsv (leaks the eval splits)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    tsv_path = args.cv_root / VALIDATED_TSV
    if not tsv_path.exists():
        raise SystemExit(
            f"missing {tsv_path} — point --cv-root at a Common Voice release directory"
        )
    holdout = None if args.allow_eval_overlap else load_eval_holdout(args.cv_root)
    if holdout is not None and not holdout.paths:
        print("note: no test.tsv/dev.tsv found - nothing to hold out")

    with tsv_path.open(encoding="utf-8", newline="") as source:
        records, skipped = select_rows(
            csv.DictReader(source, delimiter="\t"),
            args.cv_root,
            holdout,
            min_text_chars=args.min_text_chars,
            min_seconds=args.min_seconds,
            max_seconds=args.max_seconds,
            max_hours=args.max_hours,
            max_per_sentence=args.max_per_sentence,
            duration_of=probe_duration,
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as sink:
        for record in records:
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")

    hours = sum(record["duration_seconds"] for record in records) / 3600
    speakers = len({record["client_id"] for record in records})
    print(f"kept: {len(records)} clips ({hours:.2f} h, {speakers} speakers)")
    print(
        "skipped: "
        + (", ".join(f"{count} {reason}" for reason, count in sorted(skipped.items())) or "none")
    )
    print(f"manifest: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
