"""Build the Pages history from public CI sessions, without audio or model downloads."""

import argparse
import json
import re
from fractions import Fraction
from html import escape
from pathlib import Path

import scoring
import stats

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SLOT = "<!-- benchmark-history -->"


def source(document, path):
    url = document["run_url"]
    if not re.fullmatch(r"https://github[.]com/Abolfazlrwm/sokhan/actions/runs/[0-9]+", url):
        raise ValueError(f"missing CI provenance: {path}")
    raw = f"https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/{path.parent.name}/{path.name}"
    return f'<a href="{url}">اجرای CI</a> · <a href="{escape(raw)}">دادهٔ ثبت‌شده</a>'


def model(run):
    name = run["model"].split("@")[0].split("/")[-1]
    revision = run.get("model_revision") or ""
    return f"<bdi>{escape(name)}</bdi> <small>{escape(revision[:8])}</small>"


def interval(clips, mistakes, units):
    def rate(sample):
        return Fraction(sum(c[mistakes] for c in sample), sum(c[units] for c in sample))

    low, high = stats.bootstrap_ci(clips, metric=rate)
    point = rate(clips)
    return (
        f'<td dir="ltr"><strong>{point}</strong><br><small>[{low}, {high}]</small>'
        f'<meter aria-label="نرخ خطا" min="0" max="{max(1, float(point))}" '
        f'value="{float(point)}"></meter></td>'
    )


def validate(run, references, fixture):
    clips = run["per_clip"]
    if run["provenance"]["fixture_sha256"] != fixture or run["clips"] != len(references):
        raise ValueError("inconsistent fixture")
    if [clip["audio"] for clip in clips] != list(references):
        raise ValueError("expected the complete manifest in order")
    for clip in clips:
        score = scoring.score_clip(references[clip["audio"]], clip["raw_hypothesis"])
        if any(
            clip[key] != score[key] for key in ("errors", "ref_words", "char_errors", "ref_chars")
        ):
            raise ValueError(f"inconsistent edit counts for {clip['audio']}")
    return clips


def accuracy(document, references, fixture):
    if document["normalization"] != scoring.NORMALIZATION:
        raise ValueError("unknown scoring protocol")
    if document["provenance"]["fixture_sha256"] != fixture:
        raise ValueError("changed audio: start a new series")
    rows = []
    for run in document["runs"]:
        clips = validate(run, references, fixture)
        rows.append(
            f'<tr><th scope="row">{model(run)}</th>'
            + interval(clips, "errors", "ref_words")
            + interval(clips, "char_errors", "ref_chars")
            + "</tr>"
        )
    return (
        '<div class="table-wrap"><table><thead><tr><th>مدل و نسخه</th>'
        "<th>خطای واژه · WER</th><th>خطای نویسه · CER</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def speed(document):
    cpu = escape(document["provenance"]["cpu"]["model"])
    recording = document["recording"]
    rows = []
    for run in document["runs"]:
        passes = " · ".join(str(float(item["wall_seconds"])) for item in run["passes"])
        rows.append(
            f'<tr><th scope="row">{model(run)}</th><td dir="ltr">{passes}</td>'
            f"<td>{float(run['seconds_per_audio_minute'])}</td>"
            f"<td>{float(run['peak_rss_mb'])}</td></tr>"
        )
    return (
        f"<p><bdi>{cpu}</bdi> · {int(recording['clips'])} کلیپ پیوسته، "
        f"{float(recording['seconds'])} ثانیه</p>"
        '<div class="table-wrap"><table><thead><tr><th>مدل و نسخه</th>'
        "<th>زمان هر اجرا (ثانیه)</th><th>ثانیه برای یک دقیقه</th><th>اوج حافظه (MiB)</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
    )


def report():
    manifest = ROOT / "data/heldout/manifest.csv"
    references = dict(
        row.split("|", 1) for row in manifest.read_text(encoding="utf-8").splitlines()[1:]
    )
    if len(references) != 500:
        raise ValueError("expected the 500-clip manifest")
    sections = []
    for folder, title in (("heldout", "دقت"), ("speed", "سرعت و حافظه")):
        paths = sorted((RESULTS / folder).glob("20??-??-??*.json"), reverse=True)
        if not paths:
            raise ValueError(f"no public sessions for {folder}")
        identity = None
        for index, path in enumerate(paths):
            document = json.loads(path.read_text(encoding="utf-8"))
            links = source(document, path)
            if folder == "heldout":
                identity = identity or document["provenance"]["fixture_sha256"]
                body = accuracy(document, references, identity)
            else:
                recording = document["recording"]["sha256"]
                identity = identity or recording
                if not recording or identity != recording:
                    raise ValueError("different speed recordings")
                body = speed(document)
            opened = " open" if not index else ""
            sections.append(
                f"<details{opened}><summary>{title} · <bdi>{escape(path.stem)}</bdi></summary>"
                f"<p>{links}</p>{body}</details>"
            )
    return "\n".join(sections)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, help="inject into a disposable Pages checkout")
    args = parser.parse_args()
    html = report()
    if args.site:
        template = args.site.read_text(encoding="utf-8")
        if template.count(SLOT) != 1:
            raise ValueError("expected one history slot")
        args.site.write_text(template.replace(SLOT, html), encoding="utf-8")
    else:
        print(html)
