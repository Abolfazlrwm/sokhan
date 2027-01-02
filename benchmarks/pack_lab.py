"""Compare the Persian TinyASR packs from saved CI transcripts, without loading a model."""

import argparse
import gzip
import hashlib
import json
import lzma
import unicodedata
import zlib
from fractions import Fraction
from pathlib import Path

import scoring
import stats

ROOT = Path(__file__).resolve().parent
SESSION = ROOT / "results/heldout/2026-12-31.json"
MANIFEST = ROOT / "data/heldout/manifest.csv"
PACKS = ("fa", "en-fa")
REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
VAD = "models/silero_vad.onnx.gz"


def select(document: dict, pack: str) -> dict:
    model = f"tinyasr:{pack}@{REVISION}"
    matches = [run for run in document["runs"] if run["model"] == model]
    if len(matches) != 1:
        raise ValueError(f"expected one run for {model}")
    run = matches[0]
    if run["model_revision"] != REVISION or run["language"] != "fa":
        raise ValueError(f"unexpected revision or language for {pack}")
    return run


def checked_clips(run: dict, references: dict[str, str]) -> list[dict]:
    clips = {clip["audio"]: clip for clip in run["per_clip"]}
    if (
        len(clips) != len(run["per_clip"])
        or len(clips) != run["clips"]
        or clips.keys() != references.keys()
    ):
        raise ValueError(f"missing, duplicate or extra clips in {run['model']}")
    for audio, reference in references.items():
        clip = clips[audio]
        score = scoring.score_clip(reference, clip["raw_hypothesis"])
        if any(clip.get(key) != value for key, value in score.items()):
            raise ValueError(f"{run['model']}: inconsistent score for {audio}")
    return [clips[audio] for audio in references]


def accuracy(session: dict) -> dict:
    rows = MANIFEST.read_text(encoding="utf-8").splitlines()[1:]
    references = dict(row.split("|", 1) for row in rows)
    if len(rows) != 500 or len(references) != len(rows):
        raise ValueError("expected the complete 500-clip manifest")
    if session["normalization"] != scoring.NORMALIZATION:
        raise ValueError("normalization changed")
    fixture = session["provenance"]["fixture_sha256"]
    runs = [select(session, pack) for pack in PACKS]
    for run in runs:
        if not fixture or run["provenance"]["fixture_sha256"] != fixture:
            raise ValueError("fixture changed")
    first, second = runs
    a, b = first["tinyasr"], second["tinyasr"]
    if (
        first["decoding"] != second["decoding"]
        or a["library_commit"] != b["library_commit"]
        or a["library_version"] != b["library_version"]
        or a["files_sha256"][VAD] != b["files_sha256"][VAD]
    ):
        raise ValueError("incompatible decoder, library or VAD")
    left, right = [checked_clips(run, references) for run in runs]
    return {
        "accuracy_run": session["run_url"],
        "fixture_sha256": fixture,
        "clips": len(rows),
        "revision": REVISION,
        "normalization": scoring.NORMALIZATION,
        "overlap": "TinyASR training overlap unknown; Common Voice 26.0 Persian read speech",
        "bootstrap": {"samples": stats.DEFAULT_ITERATIONS, "seed": stats.DEFAULT_SEED},
        "disagreement_review": review(left, right),
        "wer": compare(left, right, "errors", "ref_words"),
        "cer": compare(left, right, "char_errors", "ref_chars"),
    }


def review_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().translate(str.maketrans("يىك", "ییک"))
    return "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c
        for c in text
        if c.isalnum() and c != "ـ"
    )


def review(primary: list[dict], secondary: list[dict]) -> dict:
    # The flag sees only hypotheses. The reference is used afterwards to score it.
    outcomes = []
    for first, other in zip(primary, secondary, strict=True):
        if first["audio"] != other["audio"]:
            raise ValueError("unaligned review clips")
        flagged = review_key(first["raw_hypothesis"]) != review_key(other["raw_hypothesis"])
        outcomes.append((flagged, first["errors"] > 0))

    def ratio(index):
        def metric(sample):
            denominator = sum(pair[index] for pair in sample)
            if not denominator:
                raise ValueError("undefined review interval: too few positive examples")
            return Fraction(sum(flag and error for flag, error in sample), denominator)

        interval = stats.bootstrap_ci(outcomes, metric=metric)
        return {"rate": str(metric(outcomes)), "ci95": list(map(str, interval))}

    return {
        "unit": "complete clip; any normalized word edit in fa is positive",
        "flagged_wrong": outcomes.count((True, True)),
        "flagged_correct": outcomes.count((True, False)),
        "missed_wrong": outcomes.count((False, True)),
        "unflagged_correct": outcomes.count((False, False)),
        "precision": ratio(0),
        "recall": ratio(1),
    }


def repack(packed: bytes, expected: str) -> dict:
    if hashlib.sha256(packed).hexdigest() != expected:
        raise ValueError("unexpected Persian pack")
    raw = gzip.decompress(packed)
    sizes = {"original_gzip": len(packed), "uncompressed": len(raw)}
    for key, encode, decode in (
        ("gzip_9", lambda data: gzip.compress(data, compresslevel=9, mtime=0), gzip.decompress),
        ("xz_6", lambda data: lzma.compress(data, preset=6), lzma.decompress),
    ):
        candidate = encode(raw)
        if decode(candidate) != raw:
            raise ValueError(f"{key} changed model bytes")
        sizes[key] = len(candidate)
    return {"bytes": sizes, "source_sha256": expected, "zlib": zlib.ZLIB_RUNTIME_VERSION}


def compare(left: list[dict], right: list[dict], errors: str, units: str) -> dict:
    # Keep ratios exact through percentile selection, including the paired subtraction.
    def rate(clips):
        return Fraction(sum(c[errors] for c in clips), sum(c[units] for c in clips))

    result = {}
    for pack, clips in zip(PACKS, (left, right), strict=True):
        interval = stats.bootstrap_ci(clips, metric=rate)
        result[pack] = {"rate": str(rate(clips)), "ci95": list(map(str, interval))}
    delta, low, high = stats.paired_delta_ci(left, right, metric=rate)
    result["en-fa_minus_fa"] = {"delta": str(delta), "ci95": [str(low), str(high)]}
    return result


def resources(session: dict, speed: dict) -> dict:
    recording = speed["recording"]
    result = {"run": speed["run_url"], "recording": recording, "cpu": speed["provenance"]["cpu"]}
    baseline = select(speed, "fa")
    provenance = speed["provenance"]
    if not all(provenance.get(key) for key in ("run_id", "run_attempt", "job")):
        raise ValueError("expected a single Actions job with run and attempt IDs")
    if not recording["sha256"] or recording["frames"] <= 0:
        raise ValueError("missing recording identity or duration")
    for pack in PACKS:
        run = select(speed, pack)
        source = select(session, pack)["tinyasr"]
        if (
            run["library_commit"] != source["library_commit"]
            or run["files_sha256"] != source["files_sha256"]
            or run["threads"] != baseline["threads"]
            or run["beam_size"] != 4
            or len(run["passes"]) != 3
        ):
            raise ValueError(f"incompatible speed settings for {pack}")
        if run["gzip_bytes"][VAD] != baseline["gzip_bytes"][VAD]:
            raise ValueError("inconsistent VAD size")
        median_ns = sorted(item["wall_ns"] for item in run["passes"])[1]
        result[pack] = {
            "threads": run["threads"],
            "pack_gzip_bytes": run["gzip_bytes"][f"models/{pack}.tzf.gz"],
            "vad_gzip_bytes": run["gzip_bytes"][VAD],
            "peak_rss_kib": run["peak_rss_kib"],
            "seconds_per_audio_minute": str(
                Fraction(median_ns * 60 * 16000, recording["frames"] * 10**9)
            ),
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speed", type=Path, help="merged speed session from the same-runner job")
    parser.add_argument("--repack", action="store_true", help="compare cached fa transports only")
    args = parser.parse_args()
    session = json.loads(SESSION.read_text(encoding="utf-8"))
    report = accuracy(session)
    if args.speed:
        report["resources"] = resources(session, json.loads(args.speed.read_text(encoding="utf-8")))
    if args.repack:
        from huggingface_hub import hf_hub_download

        name = "models/fa.tzf.gz"
        path = hf_hub_download(
            "TelegramMessenger/TinyASR", name, revision=REVISION, local_files_only=True
        )
        expected = select(session, "fa")["tinyasr"]["files_sha256"][name]
        report["transport"] = repack(Path(path).read_bytes(), expected)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
