"""Sokhan live demo — Persian speech-to-text in the browser.

Runs the exact engine Sokhan serves in production (faster-whisper on CPU,
int8) over the LoRA fine-tuned Whisper checkpoint published on the Hub,
with the same two Persian post-processing passes the backend pipeline
applies: `fa_polish` (ZWNJ repair, Arabic look-alikes, split imperatives)
and rule-based punctuation restoration. Raw Whisper output goes in —
publishable Persian text comes out.

Designed to be deployed as a Hugging Face Space (sdk: gradio), but it is a
plain Gradio app: `python app.py` runs it locally too. The A/B radio lets
anyone transcribe the same clip through the fine-tuned model and the
untuned baseline, which is the honest way to hear what a fine-tune changes.
Downloads: the polished transcript as SRT subtitles alongside the text.

Numbers first: under the repo's v3 measurement stack the fine-tuned
checkpoint measures WER 66.2% vs 70.0% for untuned small on the 12-clip
Common Voice (fa) fixture (benchmarks/README.md) — the backend's default
engine, large-v3-turbo, is further ahead at 37.5%. Persian Common Voice is
colloquial and noisy, so every model still makes mistakes; this demo exists
so people can try the engine without self-hosting anything.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import gradio as gr
from faster_whisper import WhisperModel

# The post-processing passes live in the backend package. When the app runs
# from a repo checkout (the documented way), add backend/ to sys.path; when
# someone copies space/gradio elsewhere, the demo still works — it just
# serves the raw Whisper text instead of the polished one.
_BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if (_BACKEND_DIR / "sokhan").is_dir():
    sys.path.insert(0, str(_BACKEND_DIR))

try:
    from sokhan.core.fa_polish import polish_transcript
    from sokhan.core.punctuation import restore_punctuation
except ImportError:  # copied standalone — degrade gracefully, stay honest
    polish_transcript = None
    restore_punctuation = None


def post_process(text: str) -> str:
    """fa_polish -> punctuation, the same order the backend pipeline uses."""
    if polish_transcript:
        text = polish_transcript(text)
    if restore_punctuation:
        text = restore_punctuation(text)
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


def transcribe(
    audio_path: str | None, label: str
) -> tuple[str, str, str | None]:
    """Transcribe one clip; returns (transcript, stats line, srt filepath)."""
    if not audio_path or not Path(audio_path).exists():
        return "", "یک فایل صوتی انتخاب یا ضبط کنید.", None

    audio_path = str(Path(audio_path))
    model = get_model(LABEL_TO_KEY.get(label, "finetuned"))

    start = time.perf_counter()
    segments, info = model.transcribe(audio_path, language="fa", beam_size=5)
    demo_segments: list[DemoSegment] = []
    for segment in segments:
        text = post_process(segment.text.strip())
        if text:
            demo_segments.append(
                DemoSegment(start=segment.start, end=segment.end, text=text)
            )
    elapsed = time.perf_counter() - start

    transcript = " ".join(seg.text for seg in demo_segments).strip()
    if not transcript:
        transcript = "(متنی تشخیص داده نشد — شاید صدا بیش‌ازحد کوتاه یا نویزی بود.)"

    srt_path: str | None = None
    if demo_segments:
        srt_file = Path(tempfile.gettempdir()) / "sokhan-transcript.srt"
        srt_file.write_text(build_srt(demo_segments), encoding="utf-8")
        srt_path = str(srt_file)

    audio_s = info.duration
    rtf = elapsed / audio_s if audio_s else 0.0
    stats = (
        f"مدت صدا: {audio_s:.1f} ثانیه | زمان پردازش: {elapsed:.1f} ثانیه "
        f"(≈ {rtf:.1f} برابرِ زمان واقعی، CPU int8)"
    )
    return transcript, stats, srt_path


TITLE = "سخن · تبدیل گفتار فارسی به نوشتار"
DESCRIPTION = """
دموی زنده‌ی موتور **Sokhan** — همان موتور faster-whisper که در خودِ محصول
روی CPU سرو می‌شود، اینجا با چک‌پوینت ریزتنظیم‌شده با LoRA روی ۵۰۰ کلیپ
Common Voice فارسی (آموزش رایگان روی T4 کولب) و با همان دو پست‌پروس متنی
نسخهٔ سرور: پولیش ارتوگرافی فارسی (نیم‌فاصله، حروف عربی، فعل‌های شکسته) و
بازگردانی نشانه‌گذاری.

مدل ریزتنظیم‌شده در اندازه‌گیری ثابت پروژه به **WER 66.2%** رسیده
(پایه‌ی بدون تنظیم: ۷۰٪؛ موتور پیش‌فرض محصول، large-v3-turbo: ۳۷.۵٪) —
اما داده‌ی آموزش کم است و Common Voice فارسی محاوره‌ای و پرنویز است؛
همه‌ی مدل‌ها اشتباه می‌کنند. برای مقایسه، همان صدا را با هر دو مدل اجرا کنید.
متن و زیرنویس SRT را می‌توانید دانلود کنید.
کد کامل: [github.com/Abolfazlrwm/sokhan](https://github.com/Abolfazlrwm/sokhan)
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
            label="صدا — ضبط با میکروفن یا انتخاب فایل",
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
    stats_out = gr.Markdown("(نخستین اجرا مدل را دانلود می‌کند — چند دقیقه صبر کنید.)")
    srt_out = gr.File(label="زیرنویس SRT", interactive=False)

    transcribe_btn.click(
        fn=transcribe,
        inputs=[audio_in, model_choice],
        outputs=[transcript_out, stats_out, srt_out],
    )

if __name__ == "__main__":
    if polish_transcript is None:
        print(
            "note: sokhan.core post-processing not importable — serving raw "
            "Whisper text (run this app from a repo checkout for the polished output)"
        )
    demo.launch(**LAUNCH_KWARGS)
