"""The conditions benchmark's mixing, alignment and report, without a model."""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import conditions  # noqa: E402
import scoring  # noqa: E402

RATE = conditions.SAMPLE_RATE


def _tone(seconds, start, stop, amplitude=0.3):
    samples = np.zeros(int(seconds * RATE), dtype=np.float32)
    moments = np.arange(int(start * RATE), int(stop * RATE))
    samples[moments] = amplitude * np.sin(2 * np.pi * 220 * moments / RATE)
    return samples


def _snr_db(speech, noise, span):
    start, end = span
    return 10 * math.log10(np.mean(speech[start:end] ** 2) / np.mean(noise[start:end] ** 2))


def test_speech_bounds_skip_the_silence_around_a_clip():
    start, end = conditions.speech_bounds(_tone(2.0, 0.5, 1.5))

    assert abs(start - 0.5 * RATE) <= conditions.FRAME
    assert abs(end - 1.5 * RATE) <= conditions.FRAME


def test_a_silent_clip_counts_as_speech_throughout():
    assert conditions.speech_bounds(np.zeros(RATE, dtype=np.float32)) == (0, RATE)


def test_the_mix_reaches_the_requested_snr_over_the_speech():
    speech = _tone(2.0, 0.5, 1.5)
    noise = np.random.default_rng(7).normal(0, 0.05, speech.size).astype(np.float32)
    span = conditions.speech_bounds(speech)

    mixed = conditions.mix_at_snr(speech, noise, 10.0, span)

    assert _snr_db(speech, mixed - speech, span) == pytest.approx(10.0, abs=0.01)


def test_a_mix_that_would_clip_is_scaled_down_as_a_whole():
    speech = _tone(1.0, 0.0, 1.0, amplitude=0.9)
    noise = np.random.default_rng(3).normal(0, 1.0, speech.size).astype(np.float32)
    span = (0, speech.size)

    mixed = conditions.mix_at_snr(speech, noise, 0.0, span)

    assert np.max(np.abs(mixed)) <= conditions.PEAK + 1e-6
    # mixed = k * speech + k * gain * noise: the ratio survives the scaling.
    (scale, noise_scale), *_ = np.linalg.lstsq(
        np.stack([speech, noise], axis=1).astype(np.float64), mixed.astype(np.float64), rcond=None
    )
    assert scale < 1.0
    assert _snr_db(scale * speech, noise_scale * noise, span) == pytest.approx(0.0, abs=0.01)


class _ReadLog(dict):
    def __init__(self, *args):
        super().__init__(*args)
        self.read = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)


def test_babble_depends_only_on_the_target_and_never_uses_it():
    rng = np.random.default_rng(11)
    voices = _ReadLog({name: rng.normal(0, 0.1, RATE).astype(np.float32) for name in "abcdef"})

    first = conditions.babble("a", 3 * RATE, voices)
    again = conditions.babble("a", 3 * RATE, voices)
    other = conditions.babble("b", 3 * RATE, voices)

    assert np.array_equal(first, again)
    assert not np.array_equal(first[: RATE // 2], other[: RATE // 2])
    assert first.size == 3 * RATE
    voices.read.clear()
    conditions.babble("a", 3 * RATE, voices)
    assert "a" not in voices.read


def test_clips_are_grouped_by_length_and_a_short_tail_joins_the_last_group():
    durations = [("a", 300.0), ("b", 300.0), ("c", 300.0), ("d", 30.0)]
    assert conditions.group_clips(durations, 10) == [["a", "b"], ["c", "d"]]
    assert conditions.group_clips([("a", 600.0), ("b", 30.0)], 10) == [["a", "b"]]


@pytest.mark.parametrize(
    ("hypothesis", "errors", "words"),
    [
        ("a x c d y", [1, 1], [["a", "x"], ["c", "d", "y"]]),
        ("a b", [0, 2], [["a", "b"], []]),
        ("z a b c d", [1, 0], [["z", "a", "b"], ["c", "d"]]),
    ],
)
def test_errors_are_attributed_to_the_clip_they_happen_in(hypothesis, errors, words):
    reference = ["a", "b", "c", "d"]
    owners = [0, 0, 1, 1]

    counted, assigned = conditions.attribute(reference, owners, hypothesis.split(), 2)

    assert counted == errors
    assert assigned == words
    assert sum(counted) == scoring.edit_distance(reference, hypothesis.split())


def test_joint_records_score_with_the_benchmark_normalization():
    references = {
        "x": scoring.normalize_for_wer("سلام دنیا"),
        "y": scoring.normalize_for_wer("حالت خوبه"),
    }

    records = conditions.joint_records(["x", "y"], references, "سلام، دنیا! حالت خوبه؟")

    assert [record["errors"] for record in records] == [0, 0]
    assert [record["ref_words"] for record in records] == [2, 2]


def test_seams_and_windows():
    windows = [[0.0, 28.5], [28.5, 58.0], [57.0, 70.0]]

    assert conditions.seams(windows) == [(28.5, 28.5), (57.0, 58.0)]
    assert conditions.window_of(windows, 10.0) == 0
    assert conditions.window_of(windows, 57.5) == 1
    assert conditions.window_of(windows, 80.0) == 2


REFERENCES = {
    "c1.wav": "امروز هوا خوب است",
    "c2.wav": "فردا باران می‌بارد",
    "c3.wav": "کتاب را باز کن",
    "c4.wav": "این جمله کوتاه است",
}


def _clip_run(condition, hypotheses, snr_db=None, model="m@1"):
    per_clip = []
    for (audio, reference), duration in zip(REFERENCES.items(), (2.0, 4.0, 6.0, 9.0), strict=True):
        per_clip.append(
            {
                "audio": audio,
                "duration": duration,
                "raw_hypothesis": hypotheses[audio],
                **scoring.score_clip(reference, hypotheses[audio]),
            }
        )
    return {
        "dataset": "test clips",
        "condition": condition,
        "snr_db": snr_db,
        "model": model,
        "model_revision": "1",
        "settings": {"beam_size": 5},
        "manifest": "manifest.csv",
        "fixture_sha256": "abc",
        "audio_seconds": 21.0,
        "per_clip": per_clip,
    }


def _long_run(text):
    clips = []
    for index, audio in enumerate(REFERENCES):
        clips.append({"audio": audio, "speech": [index * 5.0 + 0.5, index * 5.0 + 4.5]})
    return {
        "dataset": "test clips",
        "condition": "long",
        "snr_db": None,
        "model": "m@1",
        "model_revision": "1",
        "settings": {"beam_size": 5},
        "manifest": "manifest.csv",
        "fixture_sha256": "abc",
        "recordings": [
            {"clips": clips, "seconds": 20.0, "windows": [[0.0, 10.0], [10.0, 20.0]], "text": text}
        ],
    }


def test_the_report_pairs_every_condition_with_the_clean_run():
    clean = _clip_run("clean", dict(REFERENCES))
    noisy = dict(REFERENCES, **{"c2.wav": "فردا بازار", "c4.wav": ""})
    long_text = " ".join(REFERENCES.values()) + " اضافه"

    session = conditions.build_session(
        [_long_run(long_text), _clip_run("babble", noisy, snr_db=10.0), clean], "url"
    )

    assert session["clean"]["wer"] == 0.0
    assert [row["clips"] for row in session["clean"]["by_duration"]] == [1, 1, 1, 1]
    assert session["clean"]["by_duration"][-1]["seconds"] == [7.0, None]
    babble = session["babble"][0]
    assert babble["snr_db"] == 10.0
    assert babble["wer"] == babble["wer_delta"] > 0
    long = session["long"]
    assert (long["windows"], long["forced_cuts"], long["cuts_in_speech"]) == (2, 0, 0)
    assert long["clean_joined_wer"] == 0.0
    assert long["wer"] == long["wer_delta"] == round(1 / 15, 4)
    table = conditions.markdown_tables(session)
    assert "| babble, 10 dB | 4 |" in table
    assert "2 windows, 0 cut without a pause, 0 inside speech" in table


def test_runs_of_different_models_are_refused():
    clean = _clip_run("clean", dict(REFERENCES))
    other = _clip_run("babble", dict(REFERENCES), snr_db=5.0, model="other@2")

    with pytest.raises(ValueError, match="model"):
        conditions.build_session([clean, other])


class _FakeEngine:
    """Hears every window and answers it with the same two words."""

    def __init__(self):
        self.windows = []

    def transcribe(self, samples, sample_rate, language):
        from sokhan.core.transcribe import Segment

        seconds = len(samples) / sample_rate
        self.windows.append(seconds)
        return [Segment(start=0.0, end=seconds, text="سلام دنیا")]


def _clips(directory, count, seconds=5.0):
    clips = []
    for index in range(count):
        path = directory / "clips" / f"c{index}.wav"
        conditions.heldout.write_wav(path, _tone(seconds, 1.0, seconds - 1.0))
        clips.append({"audio": f"clips/c{index}.wav", "reference": "سلام دنیا", "path": path})
    return clips


def test_a_long_recording_goes_through_the_product_windows(tmp_path):
    pytest.importorskip("faster_whisper")  # speed.py imports benchmark_wer
    engine = _FakeEngine()

    recordings = conditions.transcribe_long(engine, _clips(tmp_path, 14), 1.0, "fa", tmp_path)

    assert len(recordings) == 1
    recording = recordings[0]
    assert recording["seconds"] == 70.0
    assert len(recording["windows"]) == len(engine.windows) > 1
    assert recording["clips"][1]["start"] == 5.0
    assert recording["clips"][1]["speech"][0] == pytest.approx(6.0, abs=0.03)
    assert "سلام دنیا" in recording["text"]


def test_babble_runs_score_every_clip(tmp_path):
    pytest.importorskip("faster_whisper")
    clips = _clips(tmp_path, 3)

    records = conditions.transcribe_clips(_FakeEngine(), clips, "babble", 0.0, "fa", tmp_path)

    assert [record["audio"] for record in records] == [clip["audio"] for clip in clips]
    assert [record["duration"] for record in records] == [5.0, 5.0, 5.0]
    assert [record["errors"] for record in records] == [0, 0, 0]
