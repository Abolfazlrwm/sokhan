---
title: Sokhan سخن
emoji: "\U0001F3A4"
colorFrom: indigo
colorTo: purple
sdk: static
pinned: false
license: other
license_name: PolyForm Noncommercial 1.0.0
license_link: https://github.com/Abolfazlrwm/sokhan/blob/main/LICENSE
short_description: تبدیل گفتار فارسی به نوشتار — اجرا کامل درون مرورگر
---

# Sokhan — Persian speech-to-text, in your browser

A live demo of [Sokhan](https://github.com/Abolfazlrwm/sokhan)'s speech
engine that runs **entirely client-side**: Whisper (ONNX) executes on
the visitor's own machine via
[transformers.js](https://huggingface.co/docs/transformers.js) — nothing
is uploaded, no backend, no compute cost. Persian RTL UI, mic recording,
file upload, and three bundled Common Voice (fa) sample clips that each
carry a human-verified reference — every sample run ends with its own
word error rate next to that reference, an honest per-run number instead
of a marketing claim. Export a live result as TXT or, when timings are
available, as SRT or WebVTT subtitles.

**Just comparing models?** Switch clips to read the human reference and two
saved outputs from the [37-clip browser benchmark](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/browser-live-37.json).
Previewing these examples does not download a model or create a live result.

Speed and reliability: the demo picks the fastest backend the browser
offers — WebGPU (fp32 encoder + q4 decoder) on Chrome/Edge, WASM q8
everywhere else — and owns the 30 s/5 s windowing itself, so it reports
per-window progress with an ETA, shows an elapsed timer, enforces a
duration cap (30 min on WebGPU, 10 min on WASM) and offers a real cancel
button that terminates the worker. Audio is decoded at the context's
natural rate and resampled offline to 16 kHz, avoiding a Chromium hang
on opus/webm inputs.

**Short Persian messages.** With the Persian CPU checkpoint, an audible
single clip of up to ten seconds is decoded for words first. If the model
returns no text it is tried once with timestamps. A text-first result has
one cue covering the recording, explicitly labelled in the UI. Select
**خط‌به‌خط با زمان** *before* recording or uploading if phrase-level subtitle
times matter. Toggling it afterwards changes the display, not the decode.
Long recordings still use timed windows and the existing overlap handling.

Every run also gets the production text passes: the same Persian
orthography polish (ZWNJ repair, Arabic look-alikes, split imperatives)
and rule-based punctuation restoration the backend ships. The polish is a
port of `backend/sokhan/core/fa_polish.py`; `check_demo_ui.js` holds it to
the backend's output on every case in
`backend/tests/data/fa_polish_parity.json`.

The multilingual **base** and **small** work on CPU. The **Persian speech**
option uses the Apache-2.0 [C1Tech Persian base checkpoint](https://huggingface.co/C1Tech/whisper_base_persian)
via [armantee's ONNX export](https://huggingface.co/armantee/whisper-base-persian-onnx).
It downloads ~105 MB of INT8 weights (versus ~249 MB for multilingual small)
and runs on WASM. Sokhan did not train these weights. There is also a WebGPU **large-v3-turbo**
([`onnx-community/whisper-large-v3-turbo`](https://huggingface.co/onnx-community/whisper-large-v3-turbo),
fp16 encoder + q4 decoder, ~1.5 GB download) that runs only on WebGPU.
The server numbers belong to the self-hosted **faster-whisper** engines,
not to the WebGPU export: the multilingual turbo measures 31.6% WER on the
37 clips, and the server's default Persian fine-tune of it 22.0% on the 14
clips held out from its training data. On the same 37 clips in the **live CPU browser demo**,
the Persian default measured 19.6% WER versus 74.3% for multilingual small;
on the 14 clips held out from the public Common Voice training splits,
27.7% versus 81.2% (its own training data is not published).
[Inspect both browser transcripts for every clip](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/browser-live-37.json).
The **fine-tuned** browser build
(`Abol0pati/whisper-small-fa-sokhan-web`, WER 68.8% vs 72.5% untuned small
under the v3 decode stack) is wired in but never shown until it exists:
on every visit the page probes the Hub for that repo's `config.json`, and
only when the ONNX export (produced by notebook cell 11 via
`training/export_web_onnx.py`) is actually published does the option
appear for manual comparison. The pinned Persian base model is the CPU default. Until then the
fine-tuned checkpoint keeps serving through the production engine
(faster-whisper) — the A/B app for that lives in
[`space/gradio/`](https://github.com/Abolfazlrwm/sokhan/tree/main/space/gradio)
for self-hosting, because HF's 2026 pricing gates hosted Gradio/Docker
Spaces behind a PRO subscription and only **static** Spaces (like this
page) remain free.

Persian Common Voice is colloquial and noisy — expect real mistakes, from
every Whisper size.
