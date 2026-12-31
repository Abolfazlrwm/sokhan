"""Selection rules and session merging of the held-out Common Voice set."""

import io
import json
import sys
from pathlib import Path

import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import heldout  # noqa: E402
import rescore  # noqa: E402
from sokhan.core.persian import normalize_for_search  # noqa: E402

RESULTS = BENCHMARKS_DIR / "results" / "heldout"


def _row(path, speaker, sentence):
    return {"path": path, "client_id": speaker, "sentence": sentence}


def test_training_speakers_and_seen_sentences_are_dropped():
    rows = [
        _row("a.mp3", "trained-speaker", "جمله‌ی تازه"),
        _row("b.mp3", "new-speaker", "سلام، دنیا!"),
        _row("c.mp3", "another-speaker", "جمله‌ای که کسی نخوانده"),
    ]
    seen = {normalize_for_search("سلام دنیا"): {"fleurs fa_ir", "neyshekar"}}

    chosen, counts = heldout.choose_clips(rows, {"trained-speaker"}, seen, size=10)

    assert [row["path"] for row in chosen] == ["c.mp3"]
    assert counts["dropped_for_speaker"] == 1
    assert counts["dropped_for_sentence"] == 1
    assert counts["sentence_matches_by_source"] == {"fleurs fa_ir": 1, "neyshekar": 1}


def test_one_clip_per_speaker_in_hash_order_up_to_size():
    rows = [_row(f"clip{index}.mp3", f"speaker{index % 3}", f"جمله {index}") for index in range(9)]

    chosen, counts = heldout.choose_clips(rows, set(), {}, size=2)
    again, _ = heldout.choose_clips(list(reversed(rows)), set(), {}, size=2)

    assert len(chosen) == 2
    assert len({row["client_id"] for row in chosen}) == 2
    assert chosen == again  # input order does not matter
    paths = [row["path"] for row in chosen]
    assert paths == sorted(paths, key=heldout._digest)
    assert counts["candidates"] == 9
    assert counts["candidate_speakers"] == 3


def test_manifest_lines_match_what_rescore_reads(tmp_path):
    rows = [_row("cv/common_voice_fa_1.mp3", "s", 'او گفت "سلام"  و رفت.')]
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("\n".join(heldout.manifest_lines(rows)) + "\n", encoding="utf-8")

    references = rescore.load_references(manifest)

    assert references == {"clips/common_voice_fa_1.wav": "او گفت سلام و رفت."}


def test_a_pipe_in_a_reference_is_refused():
    with pytest.raises(ValueError):
        heldout.manifest_lines([_row("a.mp3", "s", "این | آن")])


def test_yodas_texts_reads_every_utterance():
    document = [
        {"audio_id": "a", "text": {"a-1": "سلام به همه", "a-2": "خداحافظ"}},
        {"audio_id": "b", "text": {"b-1": "جمله"}},
    ]
    handle = io.BytesIO(json.dumps(document, ensure_ascii=False).encode("utf-8"))

    assert list(heldout.yodas_texts(handle)) == ["سلام به همه", "خداحافظ", "جمله"]


def _session(model, errors, platform):
    per_clip = [
        {"audio": f"clips/{index}.wav", "errors": count, "ref_words": 10}
        for index, count in enumerate(errors)
    ]
    run = {"model": model, "clips": len(per_clip), "wer": sum(errors) / (10 * len(errors))}
    run.update({"wer_ci95": [0.0, 1.0], "cer": 0.1, "per_clip": per_clip})
    fields = {field: field for field in heldout.SESSION_FIELDS}
    return {**fields, "provenance": {"platform": platform}, "runs": [run]}


def test_merged_session_keeps_each_run_provenance_and_pairs_with_the_first():
    sessions = [_session("default", [1, 2, 1, 0], "aws"), _session("small", [5, 6, 4, 5], "azure")]

    merged = heldout.merge_sessions(sessions, "https://example.invalid/run")

    assert [run["model"] for run in merged["runs"]] == ["default", "small"]
    assert [run["provenance"]["platform"] for run in merged["runs"]] == ["aws", "azure"]
    assert merged["run_url"] == "https://example.invalid/run"
    (paired,) = merged["paired"]
    assert paired["reference"] == "default" and paired["model"] == "small"
    assert paired["wer_delta"] == pytest.approx(0.4)
    assert paired["ci95"][0] > 0  # every clip is worse, so the interval excludes zero
    assert "| small | 4 |" in heldout.markdown_table(merged)


def test_the_baseline_is_the_committed_session():
    baseline = json.loads((RESULTS / "baseline.json").read_text(encoding="utf-8"))
    session = json.loads((BENCHMARKS_DIR.parent / baseline["session"]).read_text(encoding="utf-8"))

    assert baseline["run_url"] == session["run_url"]
    assert baseline["models"] == {run["model"]: {"wer": run["wer"]} for run in session["runs"]}


def test_the_committed_session_rescores_to_its_numbers():
    references = rescore.load_references(BENCHMARKS_DIR / "data" / "heldout" / "manifest.csv")
    baseline = json.loads((RESULTS / "baseline.json").read_text(encoding="utf-8"))
    session = json.loads((BENCHMARKS_DIR.parent / baseline["session"]).read_text(encoding="utf-8"))

    rescored = rescore.rescore_document(session, references)

    for stored, again in zip(session["runs"], rescored["runs"], strict=True):
        assert len(stored["per_clip"]) == len(references)
        assert (again["wer"], again["wer_ci95"], again["cer"]) == (
            stored["wer"],
            stored["wer_ci95"],
            stored["cer"],
        )


def test_both_engines_are_measured_at_their_pinned_commits():
    from sokhan.config import Settings
    from sokhan.core.tinyasr import PINNED_REVISION
    from sokhan.core.transcribe import DEFAULT_ENGINE, PINNED_MODEL_REVISIONS

    pack = Settings.model_fields["tinyasr_pack"].default
    baseline = json.loads((RESULTS / "baseline.json").read_text(encoding="utf-8"))
    workflow = BENCHMARKS_DIR.parent / ".github" / "workflows" / "benchmark-heldout.yml"

    for spec in (
        f"tinyasr:{pack}@{PINNED_REVISION}",
        f"{DEFAULT_ENGINE}@{PINNED_MODEL_REVISIONS[DEFAULT_ENGINE]}",
    ):
        assert spec in baseline["models"]
        assert spec in workflow.read_text(encoding="utf-8")
