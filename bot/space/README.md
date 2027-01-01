---
title: Sokhan Telegram bot
emoji: "\U0001F3A4"
colorFrom: indigo
colorTo: purple
sdk: gradio
sdk_version: 6.34.0
python_version: "3.12"
app_file: app.py
pinned: false
license: other
license_name: PolyForm Noncommercial 1.0.0
license_link: https://github.com/Abolfazlrwm/sokhan/blob/main/LICENSE
short_description: ربات تلگرام سخن برای تبدیل گفتار فارسی به متن
models:
  - Abol0pati/whisper-large-v3-turbo-persian-ct2
---

# Sokhan Telegram bot

The Telegram bot of [Sokhan](https://github.com/Abolfazlrwm/sokhan) without
the rest of the service: send [@sokhan_repo_bot](https://t.me/sokhan_repo_bot)
a voice message or an audio or video file of up to five minutes and it
answers with the Persian transcript, and with SRT subtitles when the
recording is a minute or longer. In a group, reply to a voice message with
`/text`.

The same engine is available to scripts: `/transcribe` returns the
transcript, `/segments` the same transcript as a JSON list of
`{"start", "end", "text"}` with times in seconds.

```python
from gradio_client import Client, handle_file

client = Client("Abol0pati/sokhan-bot")
print(client.predict(handle_file("voice.ogg"), api_name="/transcribe"))
print(client.predict(handle_file("voice.ogg"), api_name="/segments"))
```

## How it works

Telegram posts each update to `/telegram`. The Space answers at once and
queues the file for one worker; a file behind others is told its place in
the queue. The worker replies to the recording with a status message
("converting 42 seconds of audio"), downloads the file to a temporary
directory and edits the status message into the transcript. A single file
uses `/lines`. If the first two files in the queue are both at most one
minute long, `/pair` decodes their windows in one GPU allocation. The worker
never waits for a second file or skips a longer one. It checks both file
hashes before sending either answer. A transcript longer than one Telegram message follows
in further replies, and a recording of a minute or more also gets an SRT
file. In groups the bot reads only commands: `/text` in reply to a voice
message, an audio file or a video transcribes that message.

The file is cut into the product's pause-cut windows on the CPU, all
windows are decoded in one ZeroGPU call with the product's Whisper engine
(`ENGINE=whisper`: beam 5, VAD, language-drift retry), and the result is
merged and post-processed separately for each recording as in the API.

## Text views and downloads

The first reply and the subtitles keep the standard text. The same decode
also gives the requester four ways to read it:

- **متن خام**: merged Whisper segments before punctuation and spelling rules.
- **مطالعه**: standard text with numeric typography and a new paragraph
  after a pause of at least 1.5 seconds or four segments. No summarization.
- **زمان‌دار**: each line with its start time.
- **بازشنوی**: only lines whose segment score is below the server threshold
  (default 0.9). A missing score never triggers a flag. This button appears
  only when a line is flagged. It shows times, not audio or a probability
  that a word is wrong.

`/lines` and the segment lists in `/pair` include `raw_text`, `confidence`
and `review`. `/segments` still returns only start, end and text.

## Queue and corrections

The queue buttons count files ahead, including those being processed, not
minutes. Only the requester in the original chat can cancel a waiting file.
Once the worker claims a file or pair, neither can be cancelled.

In a private chat, choose **ویرایش بخش**, pick a timestamp and reply to the
prompt with up to 1,000 characters. Only the latest prompt per recording
accepts a change. Future downloads and formatted views use the correction,
without the model score for that line. Raw text and existing messages stay
unchanged. Undo restores the last replacement and its previous score.
Corrections and undo history expire with the original transcript.

## Privacy

The bot removes its temporary download after decoding. For each nonempty
transcript it can keep raw and polished lines, scores, times and message identifiers
in RAM for up to ten minutes. There is no database. A restart or eviction
of the oldest of 64 entries can end this window early. Only the requester
in the original chat can request text views, TXT, SRT or WebVTT. Anonymous group
commands get no buttons. A group download is visible to the group.

The delete button clears the bot's temporary copy and cancels queued exports,
not a delivery already in progress or messages and files held by Telegram.
The buttons may remain visible after expiry; they cannot retrieve expired text.

## Limits

- Five minutes per file, and 20 MB, the most the Bot API lets a bot
  download.
- GPU time comes from the daily ZeroGPU quota of the account the bot calls
  with, and ZeroGPU refuses a call that asks for more than is left. The
  bot then says so and, when there is still room for a shorter recording,
  how long it may be. The fallback button opens the [browser demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo).
  Save the recording and select it there. The bot sends the demo no files,
  chat identifiers or transcript text.
- A free Space sleeps after a period without visits. The first message
  after that waits until the Space has started again.
- The [paired CPU and GPU run](https://github.com/Abolfazlrwm/sokhan/tree/main/benchmarks#telegram-bot-accuracy)
  measures short read speech. It does not measure Telegram's compression,
  noisy conversations or subtitle timing.

## Accuracy check

`/fixture` runs the [37 fixed Common Voice recordings](https://github.com/Abolfazlrwm/sokhan/tree/main/benchmarks/data)
(Mozilla Common Voice 26.0, Persian, CC0) in one GPU allocation. It accepts
only the fingerprint of these recordings. It does not fetch Telegram files
or receive reference transcripts. See the [protocol and overlap limits](https://github.com/Abolfazlrwm/sokhan/tree/main/benchmarks#telegram-bot-accuracy).

## Source and deployment

The code is in [`bot/space/`](https://github.com/Abolfazlrwm/sokhan/tree/main/bot/space).
The [Bot Space workflow](https://github.com/Abolfazlrwm/sokhan/blob/main/.github/workflows/bot-space.yml)
uploads it with the engine code from `backend/sokhan`, checks that
`/pair` returns two fixture transcripts in order, registers the webhook, the command
menus and the bot's descriptions with Telegram, and checks that the Space
reaches the Bot API.

## Model and license

Engine: [`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
by givia, [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/),
converted to CTranslate2 with int8 weights as
[`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
(file format and weight precision changed only). Sokhan is source-available
under the [PolyForm Noncommercial License 1.0.0](https://github.com/Abolfazlrwm/sokhan/blob/main/LICENSE).
