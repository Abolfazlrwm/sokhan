"""Build a static, Persian listening gallery from an archived browser benchmark.

Write it next to benchmarks/data for offline use, or publish it with data/clips.
There is no runtime fetch of transcripts, model or analytics.
"""

import argparse
import csv
import hashlib
import json
import re
from html import escape
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "results" / "browser-live-37.json"
PERSIAN = "armantee/whisper-base-persian-onnx"
SMALL = "Xenova/whisper-small"
DIGITS = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")


def fa(value: object) -> str:
    return str(value).translate(DIGITS)


def fixture(data: Path) -> tuple[dict[str, str], str]:
    manifest = data / "manifest.csv"
    # The browser runner fingerprints the manifest followed by each path and WAV.
    digest = hashlib.sha256(manifest.read_bytes())
    references = {}
    with manifest.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="|"):
            name = row["audio_file"]
            if not re.fullmatch(r"clips/[\w-]+\.wav", name, re.ASCII) or name in references:
                raise ValueError(f"invalid or duplicate clip name: {name!r}")
            references[name] = row["reference"]
            digest.update(name.encode())
            digest.update((data / name).read_bytes())
    if not references:
        raise ValueError("empty fixture")
    return references, digest.hexdigest()


def indexed_run(run: dict, references: dict[str, str], fingerprint: str) -> dict:
    if run["fixture_sha256"] != fingerprint or run["device"] != "wasm":
        raise ValueError("recording fixture or browser device differs from the archive")
    rows = {row["audio"]: row for row in run["per_clip"]}
    if len(rows) != len(run["per_clip"]) or rows.keys() != references.keys():
        raise ValueError("missing, duplicate or extra benchmark rows")
    for name, row in rows.items():
        if row["reference"] != references[name] or row["ref_words"] <= 0 or row["errors"] < 0:
            raise ValueError(f"invalid reference or counts: {name}")
    for field in ("errors", "ref_words"):
        if sum(row[field] for row in rows.values()) != run[field]:
            raise ValueError(f"inconsistent corpus total: {field}")
    return rows


def prediction(label: str, row: dict) -> str:
    words = fa(row["ref_words"])
    hypothesis = escape(row["hypothesis"]) if row["hypothesis"].strip() else "(بدون متن)"
    return (
        f'<div><h3>{label}</h3><p dir="auto">{hypothesis}</p>'
        f"<small>{fa(row['errors'])} خطای واژه‌ای · {words} واژهٔ مرجع</small></div>"
    )


def render(report: dict, data: Path) -> str:
    references, fingerprint = fixture(data)
    runs = {run["model"]: run for run in report["results"]}
    if len(report["results"]) != 2 or set(runs) != {PERSIAN, SMALL}:
        raise ValueError("expected one archived run of each browser model")
    default, multilingual = runs[PERSIAN], runs[SMALL]
    if (default["browser"], default["normalization"]) != (
        multilingual["browser"],
        multilingual["normalization"],
    ):
        raise ValueError("browser or scoring rules differ")
    left = indexed_run(default, references, fingerprint)
    right = indexed_run(multilingual, references, fingerprint)
    cards = []
    for number, (name, reference) in enumerate(references.items(), 1):
        a, b = left[name], right[name]
        if a["ref_words"] != b["ref_words"]:
            raise ValueError(f"reference word counts differ: {name}")
        clip_id = Path(name).stem
        tags = ["exact" if a["errors"] == 0 else "errors"]
        if b["errors"] < a["errors"]:
            tags.append("small-wins")
        cards.append(
            f'<article id="{clip_id}" data-tags="{" ".join(tags)}">'
            f'<header><h2>کلیپ {fa(number)}</h2><a href="#{clip_id}" '
            f'aria-label="پیوند مستقیم به کلیپ {fa(number)}">پیوند این کلیپ</a></header>'
            f"<p><b>مرجع انسانی:</b> {escape(reference)}</p>"
            f'<audio controls preload="none" aria-label="صدای کلیپ {fa(number)}" '
            f'src="data/{name}"></audio><div class="pair">'
            + prediction("مدل فارسی پیش‌فرض", a)
            + prediction("مدل چندزبانهٔ small", b)
            + "</div></article>"
        )
    return Template((HERE / "listening.template.html").read_text(encoding="utf-8")).substitute(
        count=fa(len(cards)),
        words=fa(default["ref_words"]),
        persian_wer=fa(f"{100 * default['errors'] / default['ref_words']:.1f}"),
        small_wer=fa(f"{100 * multilingual['errors'] / multilingual['ref_words']:.1f}"),
        run_url=escape(report["run_url"], quote=True),
        cards="\n".join(cards),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    document = render(json.loads(ARCHIVE.read_text(encoding="utf-8")), HERE / "data")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8", newline="\n")
