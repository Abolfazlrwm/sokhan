"""Dataset splits for fine-tuning that do not leak speakers (audit TRN-02).

Common Voice speakers record many clips. Splitting a manifest by position
(the previous behaviour: the unshuffled tail became the eval set) puts the
same voices on both sides, so the in-loop eval WER rewards memorising
speakers and looks better than the model is. ``speaker_disjoint_split``
assigns whole speakers to one side, in a seeded order, so runs are
reproducible and eval voices are never trained on.

Pure Python - importable without torch, so it is unit-tested in CI.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Sequence


def speaker_disjoint_split(
    rows: Sequence[dict],
    eval_fraction: float,
    seed: int,
    speaker_key: str = "client_id",
) -> tuple[list[dict], list[dict]]:
    """Split ``rows`` into (train, eval) with no speaker on both sides.

    Speakers are shuffled with ``seed`` and moved to eval until it holds at
    least ``eval_fraction`` of the rows (at least one row, never all of
    them). Rows without a speaker id are treated as their own speaker.
    """
    if not 0.0 < eval_fraction < 1.0:
        raise ValueError("eval_fraction must be between 0 and 1")
    if len(rows) < 2:
        raise ValueError("need at least two rows to split")
    groups: dict[str, list[dict]] = defaultdict(list)
    for index, row in enumerate(rows):
        speaker = str(row.get(speaker_key) or f"__row_{index}")
        groups[speaker].append(row)
    speakers = sorted(groups)
    random.Random(seed).shuffle(speakers)

    target = max(1, round(len(rows) * eval_fraction))
    eval_speakers: set[str] = set()
    eval_count = 0
    for speaker in speakers:
        if eval_count >= target:
            break
        if eval_count + len(groups[speaker]) >= len(rows):
            continue  # never move every row to eval
        eval_speakers.add(speaker)
        eval_count += len(groups[speaker])
    if not eval_speakers:
        raise ValueError("a single speaker holds every row; cannot split by speaker")

    train = [row for speaker in speakers if speaker not in eval_speakers for row in groups[speaker]]
    held_out = [row for speaker in speakers if speaker in eval_speakers for row in groups[speaker]]
    return train, held_out
