#!/usr/bin/env python3
"""Which fixture sentences does a training corpus already contain?

A Persian checkpoint fine-tuned on Common Voice may have trained on the very
sentences the fixture scores it on — a different recording of the same text
is still a sentence the decoder has learned to expect. Before a third-party
model's fixture WER means anything, its training splits are checked here:

    python benchmarks/overlap.py aliyzd95/common_voice_26_0_fa@842a5820 \\
        --column sentence --splits train validation test \\
        --out benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json

Only the text column of each parquet shard is read (column chunks over HTTP
range requests), never the audio. A fixture clip matches a row when both
texts are equal after ``normalize_for_search`` — punctuation, diacritics,
digit forms and look-alike letters folded — so spelling variants of the same
sentence still count as seen.

``stats.py --overlap REPORT --trained-on train validation`` then scores a
model only on the clips whose sentence is absent from the splits it trained
on.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

from sokhan.core.persian import normalize_for_search  # noqa: E402

MANIFEST = Path(__file__).resolve().parent / "data" / "manifest.csv"
MATCHING = "exact text after sokhan.core.persian.normalize_for_search"


def load_fixture(manifest: Path = MANIFEST) -> list[tuple[str, str]]:
    """``(audio, reference)`` rows of an ``audio_file|reference`` manifest."""
    with manifest.open(encoding="utf-8") as handle:
        return [
            (row["audio_file"], row["reference"].strip())
            for row in csv.DictReader(handle, delimiter="|")
            if row["reference"].strip()
        ]


def find_overlap(
    fixture: Sequence[tuple[str, str]], split_texts: Mapping[str, Iterable[str]]
) -> dict[str, object]:
    """Per clip, the splits whose rows contain the clip's sentence.

    `split_texts` maps a split name to the texts of its rows; each iterable
    is consumed once. Returns ``{"splits": {name: {"rows": n}}, "fixture":
    [{"audio", "found_in", "matches"}], "summary": {label: clips}}`` where
    `matches` counts the matching rows per split and a clip found nowhere
    is summarized as ``"none"``.
    """
    keys = {audio: normalize_for_search(reference) for audio, reference in fixture}
    wanted = set(keys.values())
    counts: dict[str, dict[str, int]] = {key: {} for key in wanted}
    splits: dict[str, dict[str, int]] = {}
    for split, texts in split_texts.items():
        rows = 0
        for text in texts:
            rows += 1
            key = normalize_for_search(text or "")
            if key in counts:
                counts[key][split] = counts[key].get(split, 0) + 1
        splits[split] = {"rows": rows}

    clips = []
    summary: dict[str, int] = {}
    for audio, _reference in fixture:
        matches = counts[keys[audio]]
        found_in = sorted(matches)
        clips.append(
            {"audio": audio, "found_in": found_in, "matches": dict(sorted(matches.items()))}
        )
        label = "+".join(found_in) or "none"
        summary[label] = summary.get(label, 0) + 1
    return {"splits": splits, "fixture": clips, "summary": dict(sorted(summary.items()))}


def split_of(path: str, splits: Sequence[str]) -> str | None:
    """The split a parquet shard belongs to (``data/train-00000-of-00002.parquet``)."""
    posix = PurePosixPath(path)
    if posix.suffix != ".parquet":
        return None
    for split in splits:
        if posix.name.startswith(f"{split}-") or posix.parent.name == split:
            return split
    return None


def _remote_texts(dataset: str, revision: str, files: Sequence[str], column: str) -> Iterable[str]:
    import pyarrow.parquet as pq
    from huggingface_hub import HfFileSystem

    filesystem = HfFileSystem()
    for path in files:
        with filesystem.open(f"datasets/{dataset}@{revision}/{path}", "rb") as handle:
            table = pq.read_table(handle, columns=[column])
        yield from (str(value or "") for value in table.column(column).to_pylist())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset", help="Hub dataset id, optionally @revision")
    parser.add_argument("--column", default="sentence", help="text column (default: sentence)")
    parser.add_argument("--splits", nargs="+", default=["train", "validation", "test"])
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--out", type=Path, help="write the JSON report here")
    args = parser.parse_args(argv)

    from huggingface_hub import HfApi

    dataset, _, requested = args.dataset.partition("@")
    api = HfApi()
    revision = api.dataset_info(dataset, revision=requested or None).sha
    if revision is None:
        parser.error(f"could not resolve a commit for {args.dataset}")
    shards: dict[str, list[str]] = {split: [] for split in args.splits}
    for path in sorted(api.list_repo_files(dataset, repo_type="dataset", revision=revision)):
        split = split_of(path, args.splits)
        if split is not None:
            shards[split].append(path)
    missing = [split for split, paths in shards.items() if not paths]
    if missing:
        parser.error(f"no parquet shards for split(s) {', '.join(missing)} in {dataset}")

    fixture = load_fixture(args.manifest)
    report = find_overlap(
        fixture,
        {
            split: _remote_texts(dataset, revision, paths, args.column)
            for split, paths in shards.items()
        },
    )
    document = {
        "dataset": dataset,
        "revision": revision,
        "column": args.column,
        "shards": shards,
        "matching": MATCHING,
        "fixture_manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        **report,
    }
    for split, info in document["splits"].items():
        print(f"{split}: {info['rows']} rows")
    print("fixture sentences found in:", json.dumps(document["summary"]))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"saved: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
