from sokhan.core.merge import merge_chunks, offset_segments
from sokhan.core.transcribe import Segment


def test_offset_segments_shifts_times():
    shifted = offset_segments([Segment(start=0, end=1, text="سلام", avg_logprob=-0.1)], 30)
    assert shifted[0].start == 30
    assert shifted[0].end == 31
    assert shifted[0].text == "سلام"


def test_merge_drops_boundary_duplicate():
    left = Segment(start=28.0, end=29.9, text="متن آزمایشی طولانی برای تست", avg_logprob=-0.2)
    duplicate = Segment(start=0.5, end=2.0, text="متن آزمایشی طولانی برای تست", avg_logprob=-0.9)
    tail = Segment(start=2.5, end=4.0, text="ادامه گفتار", avg_logprob=-0.3)
    merged = merge_chunks([[left], [duplicate, tail]], [0.0, 29.0], overlap_seconds=1.0)

    assert [segment.text for segment in merged] == ["متن آزمایشی طولانی برای تست", "ادامه گفتار"]
    assert merged[0].start == 28.0
    assert merged[1].start == 31.5


def test_merge_keeps_higher_confidence_duplicate():
    left = Segment(start=28.0, end=29.9, text="متن آزمایشی طولانی برای تست", avg_logprob=-0.9)
    duplicate = Segment(start=0.5, end=2.0, text="متن آزمایشی طولانی برای تست", avg_logprob=-0.2)
    merged = merge_chunks([[left], [duplicate]], [0.0, 29.0], overlap_seconds=1.0)

    assert len(merged) == 1
    assert merged[0].start == 29.5
    assert merged[0].avg_logprob == -0.2


def test_merge_keeps_dissimilar_boundary_segments():
    left = Segment(start=28.5, end=29.9, text="جمله اول گفتار", avg_logprob=-0.2)
    fresh = Segment(start=0.2, end=1.8, text="مطلب تازه آغاز می‌شود", avg_logprob=-0.3)
    merged = merge_chunks([[left], [fresh]], [0.0, 29.0], overlap_seconds=1.0)

    assert len(merged) == 2


def test_merge_clamps_overflowing_and_negative_times():
    negative = Segment(start=-0.3, end=0.5, text="شروع", avg_logprob=-0.1)
    overflowing = Segment(start=9.0, end=10.5, text="پایان", avg_logprob=-0.1)
    merged = merge_chunks([[negative, overflowing]], [0.0], 0.0, total_duration=10.0)

    assert merged[0].start == 0.0
    assert merged[1].end == 10.0


def test_merge_sorts_segments_by_start():
    late = Segment(start=20.0, end=21.0, text="دیر", avg_logprob=-0.1)
    early = Segment(start=1.0, end=2.0, text="زود", avg_logprob=-0.1)
    merged = merge_chunks([[late, early]], [0.0], 0.0)

    assert [segment.text for segment in merged] == ["زود", "دیر"]


def test_merge_preserves_unique_words_after_a_partial_seam_repeat():
    left = Segment(26, 30, "گفتیم فردا به تهران می‌رویم", avg_logprob=-0.1)
    right = Segment(0, 4, "تهران می رویم اما برنمی‌گردیم", avg_logprob=-0.9)
    # Different tokenisation is ambiguous: do not cut words on a guess.
    untouched = merge_chunks([[left], [right]], [0, 29], 1)
    assert [s.text for s in untouched] == [left.text, right.text]
    right.text = "تهران می‌رویم، اما برنمی‌گردیم"
    merged = merge_chunks([[left], [right]], [0, 29], 1)
    assert [s.text for s in merged] == [left.text, "اما برنمی‌گردیم"]
    assert (merged[1].start, merged[1].end) == (30, 33)
    assert merged[1].avg_logprob == right.avg_logprob
    assert right.start == 0  # input spans are never rewritten


def test_merge_does_not_drop_new_tail_of_a_nearly_identical_sentence():
    left = Segment(25, 30, "این یادداشت برای فردا آماده است", avg_logprob=-0.1)
    right = Segment(0, 3, left.text + " یا نه؟", avg_logprob=-0.8)
    merged = merge_chunks([[left], [right]], [0, 29], 1)
    assert [s.text for s in merged] == [left.text, "یا نه؟"]


def test_repeated_phrase_outside_temporal_overlap_is_preserved():
    left = Segment(25, 29, "گفتیم بعد از ظهر")
    right = Segment(1.5, 4, "از ظهر تا شب")
    merged = merge_chunks([[left], [right]], [0, 29], 1)
    assert [s.text for s in merged] == [left.text, right.text]


def test_timeline_order_is_decided_after_clamping():
    # Found by Hypothesis: sorting by raw times put the segment clamped from
    # -1 s to 0 s (ending at 2 s) ahead of one that starts at 0 s and ends at 1 s.
    merged = merge_chunks(
        [[Segment(start=0.0, end=1.0, text="اول"), Segment(start=-1.0, end=2.0, text="دوم")]],
        [0.0],
        overlap_seconds=0.0,
        total_duration=2.0,
    )
    # ... and since cues may not overlap, the later one starts where the first ends.
    assert [(segment.start, segment.end) for segment in merged] == [(0.0, 1.0), (1.0, 2.0)]


def test_boundary_duplicate_is_dropped_when_the_last_timestamp_overshoots_its_window():
    # Found on a 94-second recording with both turbo engines: the previous
    # window's last segment ended at 30.01 s of a 30-second window, which
    # pushed the duplicate check past the next chunk's first segment, and
    # the phrase heard twice in the overlap was transcribed twice.
    left = Segment(26.70, 30.01, "ما بنزین تمام کردیم.", avg_logprob=-0.13)
    duplicate = Segment(0.0, 1.64, "تا بنزین تمام کرده‌ایم.", avg_logprob=-0.12)
    tail = Segment(2.76, 5.60, "چیزی که می‌خواهم", avg_logprob=-0.12)
    merged = merge_chunks([[left], [duplicate, tail]], [58.0, 87.0], overlap_seconds=1.0)

    texts = [segment.text for segment in merged]
    assert sum("بنزین" in text for text in texts) == 1
    assert texts[-1] == "چیزی که می‌خواهم"
    assert merged[-1].start == 89.76


def test_previous_segment_that_ends_before_the_overlap_is_never_a_duplicate():
    left = Segment(20.0, 28.5, "متن آزمایشی طولانی برای تست", avg_logprob=-0.2)
    same_words = Segment(0.1, 1.5, "متن آزمایشی طولانی برای تست", avg_logprob=-0.1)
    merged = merge_chunks([[left], [same_words]], [0.0, 29.0], overlap_seconds=1.0)

    assert len(merged) == 2  # the speaker really said it twice


def test_cues_from_overlapping_windows_never_overlap():
    # Observed with a 106-second recording: two windows both reported speech
    # in their shared second, and the SRT showed two cues at once.
    left = Segment(26.52, 30.08, "نمردی ما معنی عدالت نیست.", avg_logprob=-0.2)
    right = Segment(0.20, 1.92, "مردم حسابی قاطی کردی.", avg_logprob=-0.2)  # 29.20-30.92
    merged = merge_chunks([[left], [right]], [0.0, 29.0], 1.0)
    assert [segment.text for segment in merged] == [left.text, right.text]
    assert merged[1].start == merged[0].end == 30.08
    assert merged[1].end == 30.92


def test_a_cue_with_no_room_left_keeps_its_words_in_the_previous_one():
    first = Segment(0.0, 10.0, "اول")
    late = Segment(9.0, 9.5, "دوم")
    merged = merge_chunks([[first, late]], [0.0], 0.0, total_duration=10.0)
    assert [segment.text for segment in merged] == ["اول دوم"]
