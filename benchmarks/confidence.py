"""Which confidence signal points a reviewer at the errors?

Sokhan flags segments below ``LOW_CONFIDENCE_THRESHOLD`` for human review.
This script decodes the fixture with word timestamps and compares three
per-clip confidence signals with each clip's word error rate:

- ``window``: exp(avg_logprob). faster-whisper computes it once per
  30-second window and copies it to every segment of that window; Sokhan
  stored it before 1.14 (and still does with WHISPER_WORD_CONFIDENCE off).
- ``words``: the mean probability of the clip's words, what Sokhan stores
  per segment since 1.14.
- ``min_word``: the probability of the least likely word.

For each signal it reports the Spearman rank correlation with WER (more
negative ranks erroneous clips lower, which is what a review flag needs)
and, per threshold, how many word errors sit in flagged clips and how many
error-free clips get flagged: on every clip and on the clips held out from
the model's training data (``--overlap`` / ``--trained-on``, as in
stats.py). It also times the decode with and without word timestamps and
checks that the text is the same.

Usage (from the repository root)::

    MODEL=Abol0pati/whisper-large-v3-turbo-persian-ct2@88ba02d39520c5aa3c4bf1c1b179dd1b5ab91afe
    python benchmarks/confidence.py --model "$MODEL" \
        --overlap benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json \
        --trained-on train validation \
        --out benchmarks/results/confidence-2026-12-10.json

``--analyse FILE`` recomputes the summary of a stored session from its
per-clip records without decoding anything (the tests do this).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher
from pathlib import Path

BENCHMARKS = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCHMARKS.parent / "backend"))

import scoring  # noqa: E402
import stats  # noqa: E402
from sokhan.core.persian import normalize_persian, strip_punctuation  # noqa: E402

SIGNALS = ("window", "words", "min_word")
THRESHOLDS = (0.85, 0.88, 0.9, 0.92, 0.95)
WORD_THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8)
MANIFEST = BENCHMARKS / "data" / "manifest.csv"


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Spearman rank correlation; tied values share their average rank."""

    def ranks(values: Sequence[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda index: values[index])
        result = [0.0] * len(values)
        start = 0
        while start < len(order):
            end = start
            while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
                end += 1
            for position in range(start, end + 1):
                result[order[position]] = (start + end) / 2
            start = end + 1
        return result

    rank_x, rank_y = ranks(xs), ranks(ys)
    mean_x = sum(rank_x) / len(rank_x)
    mean_y = sum(rank_y) / len(rank_y)
    covariance = sum((a - mean_x) * (b - mean_y) for a, b in zip(rank_x, rank_y, strict=True))
    spread_x = math.sqrt(sum((a - mean_x) ** 2 for a in rank_x))
    spread_y = math.sqrt(sum((b - mean_y) ** 2 for b in rank_y))
    return covariance / (spread_x * spread_y)


def flag_table(records: Sequence[dict], signal: str, thresholds: Iterable[float]) -> list[dict]:
    """Per threshold: errors inside flagged clips, and clean clips flagged."""
    with_errors = [record for record in records if record["errors"] > 0]
    clean = [record for record in records if record["errors"] == 0]
    rows = []
    for threshold in thresholds:
        flagged = [record for record in with_errors if record[signal] < threshold]
        rows.append(
            {
                "threshold": threshold,
                "error_clips_flagged": len(flagged),
                "error_clips": len(with_errors),
                "errors_in_flagged_clips": sum(record["errors"] for record in flagged),
                "errors": sum(record["errors"] for record in with_errors),
                "clean_clips_flagged": sum(1 for record in clean if record[signal] < threshold),
                "clean_clips": len(clean),
            }
        )
    return rows


def _word_key(token: str) -> str:
    """Comparable form: Persian-normalized, no ZWNJ, punctuation or spaces."""
    return "".join(strip_punctuation(normalize_persian(token)).split())


def token_probabilities(text: str, words: Sequence[tuple[str, float]]) -> list[float | None]:
    """The engine's probability for each whitespace token of `text`.

    The scored text is not the decoded word list: normalization joins and
    splits tokens ("می" + "کنم" -> "میکنم"). Tokens matching a decoded word
    take its probability; a joined or split block gives each token the
    lowest probability among the words its share covers; a token with no
    decoded counterpart gets None. Rounded to three decimals.
    """
    tokens = text.split()
    scores: list[float | None] = [None] * len(tokens)
    word_keys = [_word_key(word) for word, _ in words]
    token_keys = [_word_key(token) for token in tokens]
    matcher = SequenceMatcher(None, word_keys, token_keys, autojunk=False)
    for tag, w1, w2, t1, t2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(t2 - t1):
                scores[t1 + offset] = words[w1 + offset][1]
        elif tag == "replace":
            span_words, span_tokens = w2 - w1, t2 - t1
            for index in range(span_tokens):
                first = w1 + index * span_words // span_tokens
                last = max(first + 1, w1 + (index + 1) * span_words // span_tokens)
                scores[t1 + index] = min(probability for _, probability in words[first:last])
    return [None if score is None else round(score, 3) for score in scores]


def matched_words(reference: Sequence[str], hypothesis: Sequence[str]) -> list[bool]:
    """For each hypothesis word: does a minimal edit alignment pair it with itself?"""
    rows, cols = len(reference), len(hypothesis)
    cost = [
        [row + col if row == 0 or col == 0 else 0 for col in range(cols + 1)]
        for row in range(rows + 1)
    ]
    for row in range(1, rows + 1):
        for col in range(1, cols + 1):
            substitution = 0 if reference[row - 1] == hypothesis[col - 1] else 1
            cost[row][col] = min(
                cost[row - 1][col] + 1,
                cost[row][col - 1] + 1,
                cost[row - 1][col - 1] + substitution,
            )
    matched = [False] * cols
    row, col = rows, cols
    while row > 0 and col > 0:
        same = reference[row - 1] == hypothesis[col - 1]
        if cost[row][col] == cost[row - 1][col - 1] + (0 if same else 1):
            matched[col - 1] = same
            row, col = row - 1, col - 1
        elif cost[row][col] == cost[row][col - 1] + 1:
            col -= 1  # an inserted hypothesis word stays unmatched
        else:
            row -= 1
    return matched


def scored_words(reference: str, word_scores: Sequence[Sequence]) -> list[tuple[float, bool]]:
    """(probability, wrong?) for every word of the hypothesis, as the benchmark reads it.

    The hypothesis goes through the scoring normalization; each of its words
    takes its probability through `token_probabilities` and is wrong unless
    a minimal edit alignment pairs it with the same reference word.
    """
    words = [(str(word), float(probability)) for word, probability in word_scores]
    hypothesis = scoring.normalize_for_wer(" ".join(word for word, _ in words))
    probabilities = token_probabilities(hypothesis, words)
    matched = matched_words(scoring.normalize_for_wer(reference).split(), hypothesis.split())
    return [
        (probability, not ok)
        for probability, ok in zip(probabilities, matched, strict=True)
        if probability is not None
    ]


def word_flag_table(pairs: Sequence[tuple[float, bool]], thresholds: Iterable[float]) -> list[dict]:
    """Per threshold: words flagged, and how many of them (and of all wrong words) are wrong."""
    wrong = sum(1 for _, is_wrong in pairs if is_wrong)
    rows = []
    for threshold in thresholds:
        flagged = [is_wrong for probability, is_wrong in pairs if probability < threshold]
        rows.append(
            {
                "threshold": threshold,
                "words": len(pairs),
                "wrong_words": wrong,
                "flagged": len(flagged),
                "wrong_flagged": sum(flagged),
            }
        )
    return rows


def analyse(
    records: Sequence[dict],
    held_out: set[str],
    thresholds: Iterable[float] = THRESHOLDS,
    references: dict[str, str] | None = None,
) -> dict:
    """Rank correlations and flag tables, on all clips and the held-out ones.

    With `references` and per-word scores in the records (sessions from
    2026-12-10 on), it adds the word-level flag table too.
    """
    thresholds = tuple(thresholds)
    subsets = {"all": list(records)}
    if held_out:
        subsets["held_out"] = [record for record in records if record["audio"] in held_out]
    summary = {}
    for name, subset in subsets.items():
        wers = [record["wer"] for record in subset]
        summary[name] = {
            "clips": len(subset),
            "spearman_vs_wer": {
                signal: round(spearman([record[signal] for record in subset], wers), 3)
                for signal in SIGNALS
            },
            "flags": {signal: flag_table(subset, signal, thresholds) for signal in SIGNALS},
        }
        if references and subset and all("word_scores" in record for record in subset):
            pairs = [
                pair
                for record in subset
                for pair in scored_words(references[record["audio"]], record["word_scores"])
            ]
            summary[name]["word_flags"] = word_flag_table(pairs, WORD_THRESHOLDS)
    return summary


def load_clips(manifest: Path = MANIFEST) -> list[dict]:
    with manifest.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="|"))
    return [{"audio": row["audio_file"], "reference": row["reference"]} for row in rows]


def decode(model_spec: str, clips: Sequence[dict], language: str = "fa") -> dict:
    """Decode every clip twice (plain, then with word timestamps)."""
    from faster_whisper import WhisperModel

    model_id, _, revision = model_spec.partition("@")
    options = {"device": "cpu", "compute_type": "int8"}
    if revision:
        options["revision"] = revision
    model = WhisperModel(model_id, **options)
    decode_options = {"language": language, "beam_size": 5, "vad_filter": True}
    records = []
    seconds = {"plain": 0.0, "word_timestamps": 0.0}
    for clip in clips:
        path = str(BENCHMARKS / "data" / clip["audio"])
        started = time.perf_counter()
        plain = list(model.transcribe(path, **decode_options)[0])
        seconds["plain"] += time.perf_counter() - started
        started = time.perf_counter()
        worded = list(model.transcribe(path, word_timestamps=True, **decode_options)[0])
        seconds["word_timestamps"] += time.perf_counter() - started
        hypothesis = " ".join(segment.text.strip() for segment in worded)
        scored = scoring.score_clip(clip["reference"], hypothesis)
        words = [word for segment in worded for word in (segment.words or [])]
        mean_logprob = sum(segment.avg_logprob for segment in worded) / max(1, len(worded))
        records.append(
            {
                "audio": clip["audio"],
                "hypothesis": hypothesis,
                "errors": scored["errors"],
                "ref_words": scored["ref_words"],
                "wer": round(scored["errors"] / max(1, scored["ref_words"]), 4),
                "window": round(math.exp(mean_logprob), 4),
                "words": round(sum(word.probability for word in words) / max(1, len(words)), 4),
                "min_word": round(min((word.probability for word in words), default=0.0), 4),
                "word_scores": [[word.word.strip(), round(word.probability, 4)] for word in words],
                "same_text": " ".join(segment.text.strip() for segment in plain) == hypothesis,
            }
        )
        print(clip["audio"], records[-1]["wer"], records[-1]["window"], records[-1]["words"])
    return {
        "records": records,
        "decode_seconds": {name: round(value, 1) for name, value in seconds.items()},
        "identical_text": sum(record["same_text"] for record in records),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--model", help="faster-whisper model, optionally @revision")
    source.add_argument("--analyse", type=Path, help="re-analyse a stored session")
    parser.add_argument("--overlap", type=Path, help="overlap.py report of the model's data")
    parser.add_argument("--trained-on", nargs="+", default=[], help="splits the model saw")
    parser.add_argument("--out", type=Path, help="write the session JSON here")
    args = parser.parse_args(argv)

    held_out: set[str] = set()
    if args.overlap:
        report = json.loads(args.overlap.read_text(encoding="utf-8"))
        held_out = stats.held_out_audio(report, args.trained_on)

    if args.analyse:
        session = json.loads(args.analyse.read_text(encoding="utf-8"))
    else:
        session = {
            "model": args.model,
            "dataset": "Mozilla Common Voice (fa), clean subset, CC-0",
            "manifest": "benchmarks/data/manifest.csv",
            "normalization": scoring.NORMALIZATION,
            "decoding": "CPU int8, beam_size=5, VAD filter on, language fa",
            "trained_on": args.trained_on,
            **decode(args.model, load_clips()),
        }
    references = {clip["audio"]: clip["reference"] for clip in load_clips()}
    session["summary"] = analyse(session["records"], held_out, references=references)
    text = json.dumps(session, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(session["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
