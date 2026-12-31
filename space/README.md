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
short_description: تبدیل گفتار فارسی به متن، اجراشده درون مرورگر
---

# Sokhan: Persian speech-to-text in the browser

The browser demo of [Sokhan](https://github.com/Abolfazlrwm/sokhan). Whisper
runs on the visitor's device through
[transformers.js](https://huggingface.co/docs/transformers.js); the audio is
not uploaded and there is no server behind the page.

- Record with the microphone or open a file, in a right-to-left Persian
  interface.
- Three Common Voice (fa) sample clips carry a human-checked reference; a
  run on a sample ends with its word error rate against that reference.
- Without downloading a model, a sample can be compared with two saved
  outputs from the [37-clip browser benchmark](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/browser-live-37.json).
- A result can be saved as TXT, or as SRT or WebVTT when it has timings.

## Models

| Option | Weights | Download | Runs on |
| --- | --- | --- | --- |
| Persian speech (default on CPU) | [C1Tech/whisper_base_persian](https://huggingface.co/C1Tech/whisper_base_persian) (Apache-2.0) through [armantee's ONNX export](https://huggingface.co/armantee/whisper-base-persian-onnx), INT8 | about 105 MB | WASM |
| Multilingual base and small | Whisper base and small, q8 | about 249 MB for small | WASM or WebGPU |
| large-v3-turbo | [onnx-community/whisper-large-v3-turbo](https://huggingface.co/onnx-community/whisper-large-v3-turbo), fp16 encoder and q4 decoder | about 1.5 GB | WebGPU only |

Sokhan did not train these weights. The page also knows
`Abol0pati/whisper-small-fa-sokhan-web` and offers it for manual comparison
only once that export exists on the Hub (it checks for its `config.json` on
every visit); it has not been published.

## Accuracy in the browser

On the 37 fixture clips, in the live demo on CPU, the Persian model scored
19.6% WER against 74.3% for multilingual small. On the 14 of those clips
held out from the public Common Voice training splits it scored 27.7%
against 81.2%; its own training data is not published, so overlap with the
other clips cannot be ruled out.
[Both transcripts of every clip](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/browser-live-37.json).
The server engine is a different model and decoder; its numbers are in the
[main README](https://github.com/Abolfazlrwm/sokhan#accuracy).

## How it runs

- WebGPU (fp32 encoder, q4 decoder) on Chrome and Edge, WASM q8 elsewhere.
- The page cuts the audio into 30-second windows with 5 seconds of overlap,
  shows progress per window, the elapsed time and an estimate of the time
  left, refuses recordings over 30 minutes on WebGPU or 10 on WASM, and
  cancels by stopping its worker.
- Audio is decoded at its own sample rate and resampled to 16 kHz
  offline, which avoids a Chromium hang on Opus and WebM input.
- With the Persian CPU model, a clip of up to ten seconds is decoded for
  text first and tried once more with timestamps if nothing comes back.
  Such a result has one cue for the whole recording, marked in the
  interface. Choose **خط‌به‌خط با زمان** before recording or uploading when
  phrase timings matter; switching it afterwards changes the display only.
- Every result goes through the server's text passes: the Persian
  orthography polish (ZWNJ, Arabic look-alikes, split imperatives), ported
  from `backend/sokhan/core/fa_polish.py` and checked against the backend on
  every case in `backend/tests/data/fa_polish_parity.json`, and rule-based
  punctuation.

Persian Common Voice is colloquial and noisy, and every Whisper size makes
mistakes on it.
