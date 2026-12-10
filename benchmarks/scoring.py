"""Scoring rules shared by every WER tool in ``benchmarks/``.

One module owns the two things a word error rate depends on besides the
transcripts themselves, so ``benchmark_wer.py``, ``rescore.py``,
``extend_fixture.py`` and the tests cannot drift apart:

- **Normalization v3** (since 1.13). Both sides go through
  ``polish_transcript`` (orthography only, never rewording), then
  ``normalize_persian`` (Arabic look-alikes, ZWNJ, tatweel), then every
  Unicode punctuation character (category ``P*``) becomes a space and
  whitespace collapses. Up to v2 punctuation stayed in the words, so
  ``هست`` against ``هست؟`` counted as a substituted *word*: on the
  2026-12-08 session that was 13 of turbo's 96 word edits. A model that
  punctuates was penalised wherever the crowd-sourced reference did not,
  and the server numbers could not be compared with the browser benchmark,
  which already ignored punctuation. The v2 figure is still recorded as
  ``wer_with_punctuation``.

  The polish runs with ``join_clitics=False``: joining clitics written
  apart ("خسته ام" -> "خسته‌ام") reached the product after v3 was fixed
  and moves word boundaries. The polish's later changes either place
  ZWNJs, which ``normalize_persian`` removes, or keep punctuation that a
  suffix used to swallow ("کشور (های)"), which no stored transcript
  contains: every archived session still re-scores to its stored numbers
  (the tests replay them).
- **Edit counts.** Unit-cost Levenshtein distance (substitutions +
  deletions + insertions) over words for WER and over characters
  (spaces included) for CER: the counts jiwer reported for every stored
  session, now computed here without a third-party dependency; the tests
  replay the archived per-clip counts to prove it.

Importing this module is cheap (no model, no jiwer), so CI tests it.
"""

from __future__ import annotations

import sys
import unicodedata
from collections.abc import Sequence
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sokhan.core.fa_polish import polish_transcript  # noqa: E402
from sokhan.core.persian import normalize_persian  # noqa: E402

NORMALIZATION = (
    "v3: polish + normalize_persian + Unicode punctuation removed, "
    "applied to both reference and hypothesis"
)


def strip_punctuation(text: str) -> str:
    """Replace every Unicode punctuation character with a space.

    ``؟ ، ؛ « » … .`` and their Latin counterparts are all category ``P*``;
    word characters, digits (including the Persian decimal digits) and
    symbols are kept.
    """
    return "".join(" " if unicodedata.category(char).startswith("P") else char for char in text)


def _polish(text: str) -> str:
    """The orthographic polish as normalization v2/v3 defined it."""
    return polish_transcript(text, join_clitics=False)


def normalize_with_punctuation(text: str) -> str:
    """Normalization v2: polish, Persian normalizer, whitespace collapsed."""
    return " ".join(normalize_persian(_polish(text)).split())


def normalize_for_wer(text: str) -> str:
    """Normalization v3: v2 with punctuation removed (see module docstring)."""
    return " ".join(strip_punctuation(normalize_persian(_polish(text))).split())


def edit_distance(reference: Sequence[str], hypothesis: Sequence[str]) -> int:
    """Unit-cost Levenshtein distance between two token sequences."""
    if not reference:
        return len(hypothesis)
    if not hypothesis:
        return len(reference)
    previous = list(range(len(hypothesis) + 1))
    for row, reference_token in enumerate(reference, start=1):
        current = [row]
        for column, hypothesis_token in enumerate(hypothesis, start=1):
            current.append(
                min(
                    previous[column] + 1,  # deletion
                    current[column - 1] + 1,  # insertion
                    previous[column - 1] + (reference_token != hypothesis_token),
                )
            )
        previous = current
    return previous[-1]


def edit_counts(reference: str, hypothesis: str) -> tuple[int, int]:
    """(word edits, character edits) of one normalized utterance.

    An empty reference scores nothing (the manifest never contains one);
    an empty hypothesis deletes every reference word and character.
    """
    if not reference:
        return 0, 0
    return (
        edit_distance(reference.split(), hypothesis.split()),
        edit_distance(reference, hypothesis.strip()),
    )


def score_clip(reference_text: str, hypothesis_text: str) -> dict[str, object]:
    """Per-clip record under normalization v3, plus the v2 word edits."""
    reference = normalize_for_wer(reference_text)
    hypothesis = normalize_for_wer(hypothesis_text)
    word_edits, char_edits = edit_counts(reference, hypothesis)
    ref_words = len(reference.split())
    punctuated_reference = normalize_with_punctuation(reference_text)
    punctuated_edits, _ = edit_counts(
        punctuated_reference, normalize_with_punctuation(hypothesis_text)
    )
    return {
        "reference": reference,
        "hypothesis": hypothesis,
        "wer": round(word_edits / ref_words, 4) if ref_words else 0.0,
        "cer": round(char_edits / len(reference), 4) if reference else 0.0,
        "errors": word_edits,
        "char_errors": char_edits,
        "ref_words": ref_words,
        "ref_chars": len(reference),
        "hyp_words": len(hypothesis.split()),
        "errors_with_punctuation": punctuated_edits,
        "ref_words_with_punctuation": len(punctuated_reference.split()),
    }


def corpus_wer_with_punctuation(per_clip: Sequence[dict]) -> float | None:
    """Corpus WER under normalization v2, when every clip recorded it."""
    if not per_clip or any("errors_with_punctuation" not in clip for clip in per_clip):
        return None
    words = sum(int(clip["ref_words_with_punctuation"]) for clip in per_clip)
    errors = sum(int(clip["errors_with_punctuation"]) for clip in per_clip)
    return errors / words if words else 0.0
