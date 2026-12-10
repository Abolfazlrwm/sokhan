"""Property-based tests: invariants that must hold for *any* input.

Example tests pin known cases; these let Hypothesis search for the cases
nobody thought of (control characters, bidi marks, unpaired surrogates,
blank lines in recognized text, extreme timestamps).
"""

import re
from urllib.parse import unquote

from hypothesis import given, settings
from hypothesis import strategies as st
from sokhan.core.filenames import MAX_FILENAME_CHARS, content_disposition, display_filename
from sokhan.core.formats import to_srt, to_vtt
from sokhan.core.merge import MIN_SEGMENT_SECONDS, merge_chunks
from sokhan.core.persian import normalize_for_search
from sokhan.core.transcribe import Segment

# Any code point, surrogates included: multipart parsers and JSON can both
# hand the application such strings.
any_text = st.text(st.characters(codec=None, exclude_categories=()), max_size=400)
# Recognized text: words joined by the separators engines actually emit,
# line breaks and blank lines included (Whisper has newline tokens).
_words = st.text(
    st.one_of(
        st.characters(min_codepoint=0x0621, max_codepoint=0x064A),
        st.characters(min_codepoint=0x21, max_codepoint=0x7E),
    ),
    min_size=1,
    max_size=8,
)
_separators = st.sampled_from([" ", "  ", "\n", "\n\n", "\r\n", "\t", "\n \n", "\u200c"])
recognized_text = st.lists(st.tuples(_words, _separators), max_size=12).map(
    lambda pairs: "".join(word + separator for word, separator in pairs)
)
_UNSAFE_IN_NAMES = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff/\\\\]"
)
_HEADER = re.compile(
    r'^attachment; filename="(?P<fallback>[A-Za-z0-9._()+-]+)"; '
    r"filename\*=UTF-8''(?P<encoded>[A-Za-z0-9%._~-]+)$"
)


@given(any_text)
def test_display_filename_is_always_safe_bounded_and_stable(raw):
    name = display_filename(raw)
    assert 0 < len(name) <= MAX_FILENAME_CHARS
    assert not _UNSAFE_IN_NAMES.search(name)
    assert name == name.strip()
    name.encode("utf-8")  # storable as text everywhere
    assert display_filename(name) == name


@given(any_text, st.sampled_from(["txt", "srt", "vtt", "json", "docx"]))
def test_content_disposition_is_always_a_valid_header(base, extension):
    header = content_disposition(base, extension)
    match = _HEADER.match(header)
    assert match, header
    assert match["fallback"].endswith(f".{extension}")
    assert unquote(match["encoded"]).endswith(f".{extension}")


def _segments(texts):
    return [
        Segment(start=index * 2.0, end=index * 2.0 + 1.5, text=text)
        for index, text in enumerate(texts)
    ]


@given(st.lists(recognized_text, min_size=1, max_size=8))
def test_srt_has_one_well_formed_block_per_segment(texts):
    srt = to_srt(_segments(texts))
    blocks = srt.strip("\n").split("\n\n")
    assert len(blocks) == len(texts)
    for number, block in enumerate(blocks, start=1):
        lines = block.split("\n")
        assert lines[0] == str(number)
        assert " --> " in lines[1]
        assert all(line.strip() for line in lines[2:])


@given(st.lists(recognized_text, min_size=1, max_size=8))
def test_vtt_has_one_cue_per_segment_and_no_stray_arrows(texts):
    vtt = to_vtt(_segments(texts))
    assert vtt.startswith("WEBVTT\n\n")
    cues = vtt[len("WEBVTT\n\n") :].strip("\n").split("\n\n")
    assert len(cues) == len(texts)
    for cue in cues:
        timing, *payload = cue.split("\n")
        assert " --> " in timing
        assert payload and all("-->" not in line and line.strip() for line in payload)


@given(any_text)
def test_search_normalization_is_idempotent(text):
    once = normalize_for_search(text)
    assert normalize_for_search(once) == once


timestamps = st.floats(min_value=-5.0, max_value=200.0, allow_nan=False)
chunk_segment = st.builds(
    lambda start, length, text, logprob: Segment(
        start=start, end=start + length, text=text, avg_logprob=logprob
    ),
    timestamps,
    st.floats(min_value=0.0, max_value=30.0, allow_nan=False),
    # Engines never emit blank segments; merging must not create one.
    st.text(st.sampled_from(list("سلام بر تو دنیا ")), min_size=1, max_size=40).filter(str.strip),
    st.floats(min_value=-3.0, max_value=0.0, allow_nan=False),
)


@settings(max_examples=300)
@given(
    st.lists(st.lists(chunk_segment, max_size=6), min_size=1, max_size=5),
    st.floats(min_value=0.0, max_value=5.0, allow_nan=False),
    st.floats(min_value=1.0, max_value=300.0, allow_nan=False),
)
def test_merged_timeline_is_sorted_clamped_and_never_empty_text(chunks, overlap, duration):
    starts = [index * 28.0 for index in range(len(chunks))]
    merged = merge_chunks(chunks, starts, overlap, duration)
    assert merged == sorted(merged, key=lambda item: (item.start, item.end))
    for segment in merged:
        assert 0.0 <= segment.start < segment.end <= round(duration, 3) + 1e-9
        assert segment.end - segment.start >= MIN_SEGMENT_SECONDS - 0.001
        assert segment.text.strip()
    # Cues never overlap: a player would stack them on top of each other.
    for earlier, later in zip(merged, merged[1:], strict=False):
        assert later.start >= earlier.end - 1e-9
