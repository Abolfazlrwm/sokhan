"""The TinyASR binding of the benchmarks, without the native library."""

import sys
from pathlib import Path

import pytest

BENCHMARKS_DIR = Path(__file__).resolve().parents[2] / "benchmarks"
if str(BENCHMARKS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCHMARKS_DIR))

import tinyasr_engine  # noqa: E402


def test_a_spec_names_a_language_pack_at_a_hub_commit():
    assert tinyasr_engine.parse_spec("tinyasr:en-fa@0b8ad96c") == ("en-fa", "0b8ad96c")


@pytest.mark.parametrize("spec", ["tinyasr:fa", "tinyasr:@0b8ad96c", "fa@0b8ad96c", "tinyasr:fa@"])
def test_a_spec_without_a_pack_or_a_commit_is_refused(spec):
    with pytest.raises(ValueError):
        tinyasr_engine.parse_spec(spec)


def test_words_are_joined_with_spaces_unless_marked():
    pieces = [
        [{"text": "سلام،", "start": 0.1, "end": 0.5}, {"text": "خوبی؟", "start": 0.6, "end": 1.0}],
        [
            {"text": "ممنون", "start": 1.5, "end": 1.9},
            {"text": ".", "start": 1.9, "end": 1.9, "join": True},
        ],
    ]

    assert tinyasr_engine.join_words(pieces) == "سلام، خوبی؟ ممنون."
    assert tinyasr_engine.join_words([]) == ""
