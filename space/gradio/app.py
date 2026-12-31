"""A self-hostable Gradio app: Sokhan's small fine-tune next to untuned small.

It runs faster-whisper on CPU with int8 weights, as the server does, over
the LoRA fine-tune of Whisper small published on the Hub
(Abol0pati/whisper-small-fa-sokhan), and applies the server's two Persian
text passes, the orthography polish and rule-based punctuation. A radio
switches the same clip between the fine-tune and untuned small, and the
transcript can be downloaded as SRT.

The server's default engine is a different model, a Persian fine-tune of
large-v3-turbo; the measured numbers of both are in benchmarks/. Run it from
a repository checkout with `python app.py`. Copied elsewhere, it serves the
raw Whisper text without the text passes.
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import gradio as gr
from faster_whisper import WhisperModel

# The text passes live in the backend package: from a repository checkout
# backend/ goes on sys.path; a copy of space/gradio elsewhere serves the raw
# Whisper text instead.
_BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if (_BACKEND_DIR / "sokhan").is_dir():
    sys.path.insert(0, str(_BACKEND_DIR))

from demo_files import resolve_upload, write_srt  # noqa: E402  (next to this file)

try:
    from sokhan.core.fa_polish import polish_transcript
    from sokhan.core.punctuation import restore_punctuation
except ImportError:  # copied without the backend: serve the raw text
    polish_transcript = None
    restore_punctuation = None


def post_process(text: str) -> str:
    """Punctuation, then the orthography polish: the order of sokhan.core.postprocess."""
    if restore_punctuation:
        text = restore_punctuation(text)
    if polish_transcript:
        text = polish_transcript(text)
    return text


# The fine-tuned checkpoint to showcase; override for forked Spaces.
SOKHAN_MODEL_ID = os.environ.get("SOKHAN_MODEL_ID", "Abol0pati/whisper-small-fa-sokhan")
BASELINE_MODEL_ID = os.environ.get("BASELINE_MODEL_ID", "small")

MODELS: dict[str, WhisperModel] = {}

# Display label -> internal key. Plain strings keep this app portable
# across Gradio versions (no (value, label) tuple magic).
CHOICE_LABELS = {
    "finetuned": "مدل ریزتنظیم‌شده (Sokhan)",
    "baseline": "مدل پایه (whisper-small)",
}
MODEL_IDS = {
    "finetuned": SOKHAN_MODEL_ID,
    "baseline": BASELINE_MODEL_ID,
}
LABEL_TO_KEY = {label: key for key, label in CHOICE_LABELS.items()}


@dataclass
class DemoSegment:
    """Just enough of a segment for the SRT builder."""

    start: float
    end: float
    text: str


def get_model(key: str) -> WhisperModel:
    """Lazily build one WhisperModel per choice; reused across requests."""
    if key not in MODELS:
        MODELS[key] = WhisperModel(MODEL_IDS[key], device="cpu", compute_type="int8")
    return MODELS[key]


def _srt_time(seconds: float) -> str:
    """SubRip timecode HH:MM:SS,mmm (negatives clamp to zero)."""
    total_ms = int(round(max(0.0, seconds) * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def build_srt(segments: list[DemoSegment]) -> str:
    blocks = []
    for position, seg in enumerate(segments, start=1):
        text = seg.text.strip() or "..."
        blocks.append(f"{position}\n{_srt_time(seg.start)} --> {_srt_time(seg.end)}\n{text}\n")
    return "\n".join(blocks)


def transcribe(audio_path: str | None, label: str) -> tuple[str, str, str | None]:
    """Transcribe one clip; returns (transcript, stats line, srt filepath)."""
    audio_file = resolve_upload(audio_path)
    if audio_file is None:
        return "", "یک فایل صوتی انتخاب یا ضبط کنید.", None

    model = get_model(LABEL_TO_KEY.get(label, "finetuned"))

    start = time.perf_counter()
    segments, info = model.transcribe(audio_file, language="fa", beam_size=5)
    demo_segments: list[DemoSegment] = []
    for segment in segments:
        text = post_process(segment.text.strip())
        if text:
            demo_segments.append(DemoSegment(start=segment.start, end=segment.end, text=text))
    elapsed = time.perf_counter() - start

    transcript = " ".join(seg.text for seg in demo_segments).strip()
    if not transcript:
        transcript = "(متنی تشخیص داده نشد؛ شاید صدا خیلی کوتاه یا پرنویز بود.)"

    srt_path = write_srt(build_srt(demo_segments)) if demo_segments else None

    audio_s = info.duration
    rtf = elapsed / audio_s if audio_s else 0.0
    stats = (
        f"مدت صدا: {audio_s:.1f} ثانیه | زمان پردازش: {elapsed:.1f} ثانیه "
        f"(≈ {rtf:.1f} برابرِ زمان واقعی، CPU int8)"
    )
    return transcript, stats, srt_path


TITLE = "سخن · تبدیل گفتار فارسی به نوشتار"
DESCRIPTION = """
این اپ موتور faster-whisper سرور سخن را روی CPU و با وزن‌های int8 اجرا می‌کند،
با چک‌پوینت small که سخن با LoRA روی ۵۰۰ کلیپ Common Voice فارسی ریزتنظیم کرده
است، و همان دو پس‌پردازش متن سرور را روی خروجی می‌گذارد: اصلاح املای فارسی
(نیم‌فاصله، حروف عربی، فعل‌های جداشده) و نشانه‌گذاری.

دادهٔ آموزش این مدل کم است و Common Voice فارسی محاوره‌ای و پرنویز است، پس
اشتباه خواهد داشت. موتور پیش‌فرض سرور مدل دیگری است؛ عددهای سنجیده‌شدهٔ هر
دو در benchmarks/ آمده‌اند. برای مقایسه، همان صدا را با هر دو مدل اجرا کنید.
متن و زیرنویس SRT قابل دانلود است.
کد: [github.com/Abolfazlrwm/sokhan](https://github.com/Abolfazlrwm/sokhan)
"""

CSS = """
.gradio-container {direction: rtl; text-align: right;}
.transcript textarea {font-size: 1.05rem; line-height: 1.9;}
"""

# Gradio 6.0 moved the css parameter from Blocks() to launch(); support both
# so the Space builds on whatever SDK version HF ships.
GRADIO_MAJOR = int(gr.__version__.split(".")[0])
BLOCKS_CSS = {"css": CSS} if GRADIO_MAJOR < 6 else {}
LAUNCH_KWARGS = {"css": CSS} if GRADIO_MAJOR >= 6 else {}

with gr.Blocks(title=TITLE, **BLOCKS_CSS) as demo:
    gr.Markdown(f"# {TITLE}")
    gr.Markdown(DESCRIPTION)

    with gr.Row():
        audio_in = gr.Audio(
            sources=["microphone", "upload"],
            type="filepath",
            label="صدا: ضبط با میکروفن یا انتخاب فایل",
        )
        model_choice = gr.Radio(
            choices=list(CHOICE_LABELS.values()),
            value=CHOICE_LABELS["finetuned"],
            label="کدام مدل؟",
        )

    transcribe_btn = gr.Button("پیاده‌سازی", variant="primary")

    transcript_out = gr.Textbox(
        label="متن پیاده‌شده",
        lines=6,
        rtl=True,
        elem_classes=["transcript"],
        placeholder="بعد از پردازش اینجا نوشته می‌شود…",
    )
    stats_out = gr.Markdown("(اولین اجرا مدل را دانلود می‌کند و چند دقیقه طول می‌کشد.)")
    srt_out = gr.File(label="زیرنویس SRT", interactive=False)

    transcribe_btn.click(
        fn=transcribe,
        inputs=[audio_in, model_choice],
        outputs=[transcript_out, stats_out, srt_out],
    )

if __name__ == "__main__":
    if polish_transcript is None:
        print(
            "note: sokhan.core is not importable, so the raw Whisper text is served "
            "(run the app from a repository checkout for the text passes)"
        )
    demo.launch(**LAUNCH_KWARGS)
