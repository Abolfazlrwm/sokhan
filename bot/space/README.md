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
answers with the Persian transcript. The same engine is available to
scripts as the `/transcribe` endpoint:

```python
from gradio_client import Client, handle_file

client = Client("Abol0pati/sokhan-bot")
print(client.predict(handle_file("voice.ogg"), api_name="/transcribe"))
```

## How it works

Telegram posts each update to `/telegram`. The Space answers at once and
queues the file for one worker, which downloads it to a temporary
directory, transcribes it and replies. The file is cut into the product's
pause-cut windows on the CPU, all windows are decoded in one ZeroGPU call
with the product's engine (beam 5, VAD, language-drift retry), and the
result is merged and post-processed as in the API. Nothing is stored: no
account, no database, no copy of the audio or the text.

Hugging Face does not let a Space connect to api.telegram.org, so the
download and the reply go through a relay on Vercel: two rewrites that
forward this bot's requests only and cache nothing
([ADR 0011](https://github.com/Abolfazlrwm/sokhan/blob/main/docs/adr/0011-bot-api-relay.md)).

## Limits

- Five minutes per file, and 20 MB, the most the Bot API lets a bot
  download.
- GPU time comes from the daily ZeroGPU quota of the account the bot calls
  with. When it runs out, the bot says so; it is back once the quota
  resets.
- A free Space sleeps after a period without visits. The first message
  after that waits until the Space has started again.
- The accuracy in Sokhan's README was measured on CPU with int8 weights.
  Here the same weights run on a GPU with float16 compute, which has not
  been measured separately.

## Source and deployment

The code is in [`bot/space/`](https://github.com/Abolfazlrwm/sokhan/tree/main/bot/space).
The [Bot Space workflow](https://github.com/Abolfazlrwm/sokhan/blob/main/.github/workflows/bot-space.yml)
deploys the relay, uploads the app with the engine code from
`backend/sokhan`, checks that the endpoint transcribes a test clip,
registers the webhook with Telegram and checks that the Space reaches the
Bot API.

## Model and license

Engine: [`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
by givia, [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/),
converted to CTranslate2 with int8 weights as
[`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
(file format and weight precision changed only). Sokhan is source-available
under the [PolyForm Noncommercial License 1.0.0](https://github.com/Abolfazlrwm/sokhan/blob/main/LICENSE).
