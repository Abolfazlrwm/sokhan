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

The browser demo of [Sokhan](https://github.com/Abolfazlrwm/sokhan). The
model runs on the visitor's device: by default TinyASR's Persian pack, the
engine Sokhan's server uses by default, through TinyASR's WebAssembly
build; Whisper models through
[transformers.js](https://huggingface.co/docs/transformers.js) for
comparison. The audio is not uploaded and there is no server behind the
page.

- Record with the microphone or open a file, in a right-to-left Persian
  interface.
- Three Common Voice (fa) sample clips carry a human-checked reference; a
  run on a sample ends with its word error rate against that reference.
- Without downloading a model, a sample can be compared with three saved
  outputs from the [37-clip browser benchmark](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/browser-37-2027-01-01.json).
- Save plain text as TXT. Timed results also support SRT, WebVTT and ASS.

## Video, projects and memory

Choose a recording or a video with an audio track the browser can decode.
The player and ASS export use the project's font, size, colour and position.
ASS uses centiseconds and references fonts by name; install the selected
font in the playback environment. Braces and backslashes in spoken text
become full-width characters to avoid interpreting them as ASS commands.
SRT and WebVTT keep the original cue layout and millisecond timing.

The 9:16 preview centre-crops the video. Portrait ASS and the preview show
up to three words at a time and highlight the current word only where
TinyASR timings align with the whole line. Pauses have no highlight.
Missing or inconsistent timings, edits to text or boundaries, splits and
merges fall back to a full cue. Undo restores the previous timings.

Review flags overlapping cues, durations outside 0.7–7 seconds, and by
default more than 17 characters per second, more than 42 per cue or a
positive gap below 80 ms. Those last three limits are adjustable. Counts
include spaces but not combining marks or format characters. These are
editing prompts on the current cues, not a score or an automatic rewrite.

**ویدیو با زیرنویس چسبیده** records a separate WebM locally in real time
(VP8 and Opus). It requires a browser with canvas capture, Web Audio and
MediaRecorder support. Use an audible clip up to three minutes, leave the
tab visible and disable low-memory mode. A hidden tab, cancellation, silence
throughout or output over 80 MiB discards the recording. Export snapshots
the current committed cues and style. Standard layout fits within 1280 by
720 or its rotation; portrait crops to 720 by 1280. Mixed Latin or numeric
lines may omit the active-word accent. Check sync before sharing: real-time
recording may drop frames. No media is uploaded.

Native fullscreen and picture-in-
picture players may omit the overlay. If a container will not decode, use
an audio copy for transcription and attach the playable video afterwards.

**ذخیرهٔ پروژه** downloads a versioned JSON document (up to 4 MiB). It
contains filenames, original text, original and edited cues, duration and
subtitle style. For an active batch it saves the completed entries and the
selected result. A separate single recording saves only that result. It
never includes media, the glossary, uncommitted drafts or undo history.
The file is plain text: keep it private. **باز کردن پروژه** validates it
before replacing the current work. To play the recording again, select
it explicitly. For recognized tracks, reattachment checks duration within
one second, not content identity. Playback does not re-run recognition. Choose **ساخت موج صدا**
to decode the attached file locally for trimming. This reads the whole file
into memory, so the usual 60 MiB limit (20 MiB in low-memory mode) applies.
Playback and manual timing remain available if decoding fails.

**ذخیرهٔ خودکار** is off on each page load. Opt in to keep one unencrypted
project in this origin's local storage. The snapshot contains the same data
as a project download. It survives closing the tab, not clearing browser
data. Unsaved drafts, media and undo history are excluded. Turning it off
stops writes; use **حذف نسخهٔ محلی** to erase it. Writes stop on quota or
storage errors and when another tab has changed the saved copy. Download
a separate project before switching jobs if both copies matter.

**حالت کم‌حافظه** is opt-in. It checks the 20 MiB and five-minute limits
before reading selected files into memory, retains four undo steps, limits
search pages to 30 rows and terminates the worker after the last job.
Only the final file of a batch opens the playback controls in this mode.
Unreported durations may require a different file format. Microphone
capture has its own stop timer. The mode still decodes a whole recording;
it is not streaming and cannot guarantee a memory ceiling on every device.
The TinyASR readout is the byte length of WebAssembly linear memory at the
end of decoding. It excludes the DOM, media buffers, browser and other
processes. It is neither peak RAM nor a measured reduction in memory use.

## Editing and batch export

On the standalone page, use the install prompt or the browser's home-screen
menu where available. Installation and downloading TinyASR for offline use
are separate choices. Neither requires an account.

Select up to ten recordings at a time. Only one is decoded at a time.
A failed file does not discard previous results. Cancel stops the current
file and the remaining queue. Reopen a completed transcript from the list
to edit it. Switching results releases the previous playback URL. The ZIP
contains numbered UTF-8 text files and, for timed results, SRT, WebVTT and ASS.
Failed, cancelled and empty results have no archive entries. Download before
replacing the batch or closing the page. To resume editing, save a project.

**ورود زیرنویس** opens UTF-8 SRT and WebVTT without loading a model. Import
keeps plain text and timestamps, joins wrapped lines, and drops common
formatting tags, style blocks and cue settings. It does not reconstruct
word times. Bad timing, missing text or out-of-order starts stop import
before replacing the current project. The editor accepts up to 10,000
cues of 4,000 characters each within the existing project size limits.

Before attaching media, imported subtitles use the 30-minute editing limit.
A connected recording may have trailing silence, but must fit all original
and edited cues, including undo history. Shift the whole track earlier or
later in seconds; a shift outside the timeline is rejected rather than
clipped. Word timings on recognized tracks move with the cues. Undo restores
the previous track in one step.

In the editor, drag the upper handle to change the start and the lower one
to change the end. The waveform shows an amplitude envelope, not sample-level
alignment. The arrow keys move a focused handle by one millisecond. Preview
the draft with Alt+Enter (repeat or stop; minimum half a second), save with
Ctrl+Enter or Command+Enter, or discard with Escape. Alt+Up/Down moves between
cues once the draft is saved or discarded. These shortcuts are local to the
editor and leave text composition and native undo alone.

Edit the cue text and boundaries in seconds. Split at a word boundary and
choose the split time, or merge with the next cue. New timings must fit the
recording and cannot overlap adjacent cues. Undo retains the last 20 edits
per result in normal mode; reset restores the original. The sample score always describes
the first, unedited recognition.

The timeline shows nearby cues on alternating rows. Select a cue, then
Shift-click a later cue or enter the final cue number to move a range.
Six-, twenty- and sixty-second views are centred on the selected cue.
For steady drift, give two source times and their corrected playback times.
One linear map applies to the entire track, including word times outside
the anchors. Out-of-range or collapsed intervals cancel the operation.

Add a second line per cue or import an existing translated SRT/WebVTT.
This does not translate speech. The cue count must match, and each pair
must overlap by at least half the longer duration. Review the pairing;
timing alone cannot check the translation. Names and translated lines are
included in saved projects, local recovery, previews and exports. Named
or bilingual cues use full lines instead of active-word highlights. Clear
the second line before splitting it and re-enter each part separately.
Presets for podcasts, lessons, vertical clips and YouTube set the layout,
font, placement, size and colour. Individual settings remain editable.

Use the pause button to propose start and end times in the draft. It looks
for at least 120 ms below a peak amplitude of 0.012 within 350 ms of a
boundary. Background noise can hide a pause. Listen before committing.
Literal search can replace or delete a phrase across the track or in one
cue. Preview first, then commit all replacements as one undo step.

Speaker tags can be set manually. For stereo interviews with one person per
channel, build the waveform and request channel labels. The heuristic needs
at least ten active 20 ms frames and a channel with over four times the other
channel's energy in at least 80% of active frames. Ambiguous cues and previous
labels are left alone. It cannot separate a mono mix or identify a person.
Speaker labels appear in exports as a prefix; tagged cues use full lines
rather than word highlights. Removing a tag restores any retained word times.

**بازشنوی پیشنهادی** is optional for a TinyASR result with attached media.
It releases the first engine and runs a separate worker using the pinned
`en-fa` pack (30,111,631 compressed bytes in addition to the shared VAD).
The normal offline preparation does not fetch this pack. Offline review
requires a previous cached download. The whole-file comparison ignores
punctuation and spacing. For navigation, second-pass word midpoints are
assigned to current cue intervals. Timing differences and manual edits can
trigger flags. The second pass never replaces text or verifies correctness.

The personal glossary accepts one `source = replacement` per line, up to
100 rules. Preview works on the selected timed transcript only. Longer
phrases take precedence, replacements never cascade, and nothing is applied
without confirmation. Only **ذخیره روی دستگاه** persists the rules in this
browser. **پاک کردن واژه‌نامه** removes them without rewriting transcripts.

## Portable desktop copy

After offline preparation on the standalone page, choose **ساخت نسخهٔ قابل‌حمل دسکتاپ**.
Confirm only if you want a local HTML file larger than 50 MB. This experimental
copy runs in a desktop browser, not a native installer. It packages the cached
page, scripts, icon, WASM and pinned Persian and VAD files. It reads neither
the live transcript nor the recovery store. No bilingual or Whisper weights
are bundled. Model hashes are checked at assembly and again at load time.

Open the file in a recent desktop Chrome or Edge. It uses local media and
has no network fallback. Local file permissions, microphone access and
browser storage vary; keep separate project downloads. The bundle is a
snapshot: rebuild it to receive updates. It is not a public redistribution
artifact. The checkout browser test opens it in a fresh offline context,
blocks service workers and compares the first fixture transcript to the
online result. Only the test result is retained, not the generated bundle.

## Local review and offline use

Open the [standalone page](https://abol0pati-sokhan-fa-demo.static.hf.space/index.html)
online and choose **آماده‌سازی آفلاین TinyASR**. Bookmark the offline link
once it appears. Use the same browser profile. The page caches its own
scripts, HTML and both WASM builds. The worker reads back the two compressed
model files and verifies their pinned hashes before reporting readiness.
Browser storage can be evicted. If that happens, prepare again online.
Offline mode uses a local file or microphone, not remote samples or Whisper.
Audio, transcripts and search queries are not written to these caches.

Search returns matching subtitle cues, not word timestamps. Enter and
Shift+Enter cycle through results; arrow keys seek on the waveform. Mark a
start and an end at least half a second apart to repeat a passage. Replay
follows browser time updates, not sample-accurate cuts. Close playback to
release the local audio URL without removing text or downloads.

The waveform shows peak magnitude over 300 equal intervals of the 16 kHz
mono input. Before inference, level checks use the RMS after removing the
mean in each 100 ms frame. A peak frame RMS below 0.001 is treated as near
silence, below 0.01 as quiet. Five consecutive seconds below 0.001 trigger
a pause warning in otherwise audible recordings. At least 0.5% of samples
at absolute amplitude 0.999 or above suggests possible clipping. These are
heuristics, not speech or noise classifiers. No samples are filtered out.

## Models

| Option | Weights | Download | Runs on |
| --- | --- | --- | --- |
| TinyASR Persian (default) | `fa` pack of [TelegramMessenger/TinyASR](https://huggingface.co/TelegramMessenger/TinyASR) and Silero VAD at the commit the server pins, int4; WebAssembly built from [dkaraush/tinyasr](https://github.com/dkaraush/tinyasr) (all Apache-2.0; Silero VAD MIT) | about 39 MB | WASM, one thread |
| Persian speech | [C1Tech/whisper_base_persian](https://huggingface.co/C1Tech/whisper_base_persian) (Apache-2.0) through [armantee's ONNX export](https://huggingface.co/armantee/whisper-base-persian-onnx), INT8 | about 105 MB | WASM |
| Multilingual base and small | Whisper base and small, q8 | about 249 MB for small | WASM or WebGPU |
| large-v3-turbo | [onnx-community/whisper-large-v3-turbo](https://huggingface.co/onnx-community/whisper-large-v3-turbo), fp16 encoder and q4 decoder | about 1.5 GB | WebGPU only |

Sokhan did not train these weights. TinyASR's files are checked against the
SHA-256 the server checks and kept in the browser's cache; its licence is in
[`tinyasr/LICENSE`](tinyasr/LICENSE). The page also knows
`Abol0pati/whisper-small-fa-sokhan-web` and offers it for manual comparison
only once that export exists on the Hub (it checks for its `config.json` on
every visit); it has not been published.

The checkout browser workflow reopens the offline link in Chromium with
network access disabled. It checks a low-memory replay against the first
online transcript, a project round trip, narrow-screen layout and cue
placement on a temporary video. These checks run after scoring and do not
change the sample set.

## Accuracy in the browser

On the 37 fixture clips, in headless Chromium on CPU, TinyASR scored 12.83%
WER (95% interval 7.41 to 18.85), the Persian Whisper model 19.62% (13.67 to
25.68) and multilingual small 74.34%; TinyASR decoded the 37 clips in 20.54
seconds, the Persian model in 112.19. On the 14 of those clips held out from
the public Common Voice training splits, TinyASR scored 22.77% and the
Persian model 27.72%, a difference the interval does not settle (-13.04 to
2.08). Neither model's training data is fully published, so overlap with
the clips cannot be ruled out.
[Every transcript](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/results/browser-37-2027-01-01.json),
[method](https://github.com/Abolfazlrwm/sokhan/blob/main/benchmarks/README.md#browser-demo-accuracy).
The server's numbers for TinyASR, on 500 held-out clips, are in the
[main README](https://github.com/Abolfazlrwm/sokhan#accuracy).

## How it runs

- TinyASR decodes the recording in 5-second blocks with beam 4, as the
  server does, cuts it at its own pauses with Silero VAD and times every
  word. The relaxed-SIMD build is used where the browser has it; TinyASR's
  build script documents the same results for both.
- Whisper models: WebGPU (fp32 encoder, q4 decoder) on Chrome and Edge,
  WASM q8 elsewhere. The page cuts the audio into 30-second windows with 5
  seconds of overlap and refuses recordings over 30 minutes on WebGPU or 10
  on WASM.
- Every model shows progress, the elapsed time and an estimate of the time
  left, and cancels by stopping its worker.
- Audio is decoded at its own sample rate and resampled to 16 kHz
  offline, which avoids a Chromium hang on Opus and WebM input.
- With the Persian Whisper model, a clip of up to ten seconds is decoded for
  text first and tried once more with timestamps if nothing comes back.
  Such a result has one cue for the whole recording, marked in the
  interface. Choose **خط‌به‌خط با زمان** before recording or uploading when
  phrase timings matter; switching it afterwards changes the display only.
- Every result goes through the server's text passes: the Persian
  orthography polish (ZWNJ, Arabic look-alikes, split imperatives), ported
  from `backend/sokhan/core/fa_polish.py` and checked against the backend on
  every case in `backend/tests/data/fa_polish_parity.json`, and rule-based
  punctuation.

Persian Common Voice is colloquial and noisy, and every model here makes
mistakes on it.
