"""Replay the fuzz targets (backend/fuzz) inside the normal test suite.

Coverage-guided fuzzing needs Atheris (Linux only) and runs in the Fuzz
workflow. Here every target sees hand-written seeds - including inputs
the fuzzer found - plus deterministic pseudo-random bytes, so a broken
contract fails on every platform and Python version CI tests.
"""

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "fuzz"))

from targets import TARGETS  # noqa: E402

SEEDS: dict[str, list[bytes]] = {
    # The first four bytes pick the export extension; the rest is the name.
    "filenames": [
        b"\x00\x00\x00\x00voice.wav",
        b"\x01\x00\x00\x00" + "ضبط جلسه\u200cی دوم.m4a".encode(),
        b"\x02\x00\x00\x00../../etc/passwd",
        b'\x03\x00\x00\x00report "final".docx',
        b"\x04\x00\x00\x00" + "\u202egpj.exe".encode(),
        b"\x00\x00\x00\x00" + b"a" * 400 + b".mp3",
        # Found by the fuzzer: removing a bidi override after NFC left a
        # combining sequence unnormalized, so the name changed on re-cleaning.
        b"\x00\x00\x00\x00" + "e\u202a\u0301.wav".encode(),
        b"\x00\x00\x00\x00uL\xcc\xcc\xb1|",  # Atheris' own find: L + junk + U+0331
        b"\x00\x00\x00\x00\xed\xa0\x80.wav",  # an encoded lone surrogate
    ],
    "cursor": [
        b"\x01\x00\x00\x00MjAyNi0wMS0wMVQwMDowMDowMHxhYmM",
        b"\x01\x00\x00\x00!!!",
        b"\x01\x00\x00\x00\xff\xfe",
        b"\x00" * 40,
        b"\x00\x00\x00\x00" + b"\xff" * 60,
    ],
    "exports": [
        b"",
        b"\x02\x00\x00\x00" + "سلام\n\nدنیا --> <b>".encode() * 3,
        b"\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x20\x00\x00\x00\x1b\x00\x0b\x0c",
    ],
    "docx": [
        b"",
        b"\x02\x00\x00\x00" + "\x1b\x0b\ufffe\ud7ff سلام".encode("utf-8", "surrogatepass") * 4,
        b"\x01\x00\x00\x00" + b"\x00" * 40 + "عنوان\x07".encode(),
    ],
    "text": [
        "سلام. این یک آزمایش است؟ بله!".encode(),
        "ك ي ۱۲۳ 123 \u200c\u200c".encode(),
        "!!!...؟؟؟،،،".encode(),
        b"\xff\xfe\x00",
    ],
    "webhooks": [
        b"",
        b"secret" + b"\x00" * 20 + b"http://127.0.0.1/hook",
        b"\x04\x00\x00\x00abcd" + b"\x00" * 16 + b"http://[::ffff:10.0.0.1]/x",
        b"\x01\x00\x00\x00s" + b"\x00" * 16 + b"https://user@[fe80::1%25eth0]:8443/",
        b"\x01\x00\x00\x00s" + b"\x00" * 16 + b"https://example.com:99999/",
    ],
}


@pytest.mark.parametrize("name", sorted(TARGETS))
def test_seeds_satisfy_the_contract(name):
    for seed in SEEDS[name]:
        TARGETS[name](seed)


@pytest.mark.parametrize("name", sorted(TARGETS))
def test_pseudo_random_inputs_satisfy_the_contract(name):
    generator = random.Random(f"sokhan-{name}")
    rounds = 60 if name == "docx" else 300  # a Word package per input is slow
    for _ in range(rounds):
        size = generator.randrange(0, 160)
        TARGETS[name](generator.randbytes(size))


def test_every_target_has_seeds():
    assert set(SEEDS) == set(TARGETS)
