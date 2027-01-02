"""Controlled mono turn attribution on all disjoint pairs in the Persian held-out set."""

import hashlib
import json
import os
import sys
import wave
from fractions import Fraction
from pathlib import Path

import numpy as np
import stats

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "backend"))
from sokhan.diarization.energy import EnergyClusterDiarizer  # noqa: E402

RATE = 16000
DATA = ROOT / "data/heldout"


def load(path):
    with wave.open(str(path), "rb") as audio:
        if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) != (1, RATE, 2):
            raise ValueError(f"expected 16 kHz PCM16 mono: {path}")
        return np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype("f4") / 32768


def interleave(left, right):
    a, b = np.array_split(left, 2), np.array_split(right, 2)
    gap = np.zeros(RATE // 2, dtype="f4")
    pieces, spans = [], []
    cursor = 0
    for chunk in (a[0], b[0], a[1], b[1]):
        if not len(chunk):
            raise ValueError("empty source half")
        spans.append((cursor / RATE, (cursor + len(chunk)) / RATE))
        pieces.extend([chunk, gap])
        cursor += len(chunk) + len(gap)
    return np.concatenate(pieces[:-1]), spans


def attribute(turns, spans):
    labels = []
    for start, end in spans:
        overlap = [0.0, 0.0]
        for turn in turns:
            channel = ("SPK_1", "SPK_2").index(turn.speaker)
            overlap[channel] += max(0, min(end, turn.end) - max(start, turn.start))
        if abs(overlap[0] - overlap[1]) < 1e-6:
            labels.append(None)
        else:
            labels.append(int(overlap[1] > overlap[0]))
    direct = sum(label == i % 2 for i, label in enumerate(labels))
    swapped = sum(label == 1 - i % 2 for i, label in enumerate(labels))
    return {"correct": max(direct, swapped), "unassigned": labels.count(None), "labels": labels}


def main():
    selection = json.loads((DATA / "selection.json").read_text(encoding="utf-8"))
    manifest = (DATA / "manifest.csv").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != selection["manifest_sha256"]:
        raise ValueError("manifest changed")
    clips = selection["clips"]
    paths = [row.partition("|")[0] for row in manifest.decode().splitlines()[1:]]
    if len(clips) != 500 or len({c["speaker"] for c in clips}) != 500:
        raise ValueError("expected one clip per speaker")
    if paths != [clip["audio_file"] for clip in clips] or len(set(paths)) != len(paths):
        raise ValueError("manifest order or membership changed")
    engine = EnergyClusterDiarizer()
    pairs = []
    for left, right in zip(paths[::2], paths[1::2], strict=True):
        signal, spans = interleave(load(DATA / left), load(DATA / right))
        outcome = attribute(engine.diarize(signal, RATE), spans)
        pairs.append({"source": [left, right], **outcome})

    def rate(rows):
        return Fraction(sum(row["correct"] for row in rows), 4 * len(rows))

    interval = stats.bootstrap_ci(pairs, metric=rate)
    result = {
        "protocol": "mono-abab-v1, 500 ms gaps, split at sample midpoint; not DER or meetings",
        "engine": engine.name,
        "run_url": os.environ.get("RUN_URL"),
        "commit": os.environ.get("GITHUB_SHA"),
        "manifest_sha256": selection["manifest_sha256"],
        "turn_accuracy": str(rate(pairs)),
        "pair_bootstrap_ci95": list(map(str, interval)),
        "seed": stats.DEFAULT_SEED,
        "iterations": stats.DEFAULT_ITERATIONS,
        "unassigned": sum(row["unassigned"] for row in pairs),
        "pairs": pairs,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
