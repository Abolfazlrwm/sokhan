# Sokhan · سخن

**English** · [فارسی](README.fa.md)

Sokhan turns Persian speech into text. Run it on your own server as a web app
with an API, or try a short recording in the browser, where the audio never
leaves your device.

**[Browser demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)** · [Self-host](#self-host) · [Accuracy](#accuracy) · [API reference](https://abolfazlrwm.github.io/sokhan/api.html)

[![CI](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/sokhan?display_name=tag)](https://github.com/Abolfazlrwm/sokhan/releases)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-2dd4bf)](LICENSE)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/Abolfazlrwm/sokhan/badge)](https://securityscorecards.dev/viewer/?uri=github.com/Abolfazlrwm/sokhan)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%E2%80%933.12-3776ab)](backend/pyproject.toml)

## What it does

- Transcribes Persian audio and video on CPU; no GPU is needed. The default
  engine is a Persian fine-tune of Whisper `large-v3-turbo`.
- A web dashboard in Persian and English: upload, follow progress, correct a
  line, search the archive, download TXT, SRT, VTT, DOCX or JSON. Lines the
  model was unsure of are marked for review.
- A queued REST API, an OpenAI-compatible `POST /v1/audio/transcriptions`,
  signed completion webhooks, a [Telegram bot](bot/) and an
  [MCP server](mcp-server/README.md).

![Upload, transcription and archive search in the self-hosted dashboard](docs/assets/demo.gif)

## Try it

The [browser demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)
runs a smaller Persian model on your CPU through WebAssembly: record a voice
message or pick a sample, then copy the text or download TXT, SRT or WebVTT.
It uses a different model from the server, and its accuracy is measured
separately ([browser results](benchmarks/README.md#browser-demo-accuracy)).

The Telegram bot [@sokhan_repo_bot](https://t.me/sokhan_repo_bot) runs the
server's default engine on a free Hugging Face ZeroGPU Space: send a voice
message or an audio file of up to five minutes and it replies with the
transcript. Nothing is stored, and a daily GPU quota limits how much it
transcribes ([how it works](bot/space/README.md)).

## Accuracy

Word and character error rates of the server engines on the
[held-out Common Voice set](benchmarks/README.md#held-out-common-voice-set):
500 short read sentences from 500 speakers. None of the speakers is in the
Common Voice data the default engine trained on, and none of the sentences
is in a dataset its model card lists. Lower is better; the ranges are 95%
bootstrap intervals.

| Engine | WER | 95% interval | CER |
| --- | ---: | ---: | ---: |
| **Default** (Persian fine-tune of `large-v3-turbo`) | 13.83% | 12.06–15.60 | 3.83% |
| TinyASR `fa` (`ENGINE=tinyasr`) | 10.87% | 9.41–12.35 | 2.58% |
| TinyASR `en-fa` | 13.77% | 12.05–15.40 | 3.65% |
| `large-v3-turbo` | 35.31% | 32.58–38.37 | 12.53% |
| `medium` | 45.60% | 43.08–48.23 | 15.09% |
| `small` | 71.44% | 68.73–74.11 | 25.12% |

3,421 reference words. Paired on the same clips, TinyASR's `fa` pack, an
int4 model of 34.2 MiB, scored 2.95 points below the default engine (95%
interval -4.21 to -1.66) and `en-fa` 0.06 below (-1.59 to 1.47); the
default engine scored 21.48 points below `large-v3-turbo` (19.27 to
23.91). Measured by the [Held-out benchmark](.github/workflows/benchmark-heldout.yml)
workflow on #186 ([run](https://github.com/Abolfazlrwm/sokhan/actions/runs/52965266447),
2026-12-31): the Whisper engines with CPU int8, beam 5 and VAD, TinyASR
with its own decoding (beam 4, its VAD), punctuation not scored.
[Per-clip results](benchmarks/results/heldout/2026-12-31.json). In the
run of 2026-12-30 on another CPU the default engine scored 13.97%
([why the two differ](benchmarks/README.md#the-same-result-on-another-cpu)).

TinyASR's card says its models were trained primarily on YODAS v3 and does
not list the rest, so unlike the default engine's, its training data could
not be checked against these clips. It runs with `ENGINE=tinyasr`
([ADR 0012](docs/adr/0012-tinyasr-engine.md)); the default stays as it is
until long recordings and noise have been measured with TinyASR too.

These are short read sentences. Two harder conditions built from the same
clips and run through the product's own steps give a first idea until real
recordings exist (#61): joined into ten-minute files, WER rises by 1.32
points (95% interval 0.23 to 2.46); with four other voices mixed in, it
rises by 5.14 points at 20 dB and 21.57 at 10 dB
([details](benchmarks/README.md#long-recordings-and-babble)). Neither is a
conversation or a real meeting. OpenAI does not publish the training data
of the multilingual models, which may include Common Voice.

## Speed and memory on CPU

| Engine | Seconds per audio minute | Resident after load | Peak resident |
| --- | ---: | ---: | ---: |
| Default | 33.52 | 1011.1 MB | 1389.4 MB |
| `small` | 22.74 | 604.1 MB | 1721.2 MB |
| TinyASR `fa` (`ENGINE=tinyasr`) | 2.66 | 177.4 MB | 308.3 MB |

Measured by the [Speed benchmark](.github/workflows/benchmark-speed.yml)
workflow on #187 ([run](https://github.com/Abolfazlrwm/sokhan/actions/runs/52969743570),
2026-12-31) on a GitHub runner with an AMD EPYC 7763 and 4 vCPUs: a
10-minute recording through the product's transcription steps with each
engine's default settings, median of three passes; the memory is the whole
process. On an Intel Xeon Platinum 8573C runner the default engine took
24.01 seconds per audio minute and peaked at 2126.8 MB
([run](https://github.com/Abolfazlrwm/sokhan/actions/runs/52838729959)).
Another CPU gives other numbers, and many short clips cost more per minute
than one long recording ([method](benchmarks/README.md#speed-and-memory-on-cpu)).

## Self-host

Prerequisites: Docker with the compose plugin.

```bash
git clone https://github.com/Abolfazlrwm/sokhan.git
cd sokhan
cp .env.example deploy/.env   # compose reads the .env next to the compose file
# edit deploy/.env and set POSTGRES_PASSWORD to a long random value
docker compose -f deploy/docker-compose.yml up -d --build
```

- Web dashboard: http://localhost:3000
- API and its docs: http://localhost:8000/docs

The worker downloads the Whisper model on the first transcription
(`WHISPER_MODEL_SIZE`; 825 MB for the default) and keeps it on the
`sokhan-data` volume. With `ENGINE=tinyasr` in `deploy/.env` it downloads
TinyASR's Persian pack instead, 34.2 MiB. To skip the build, run the images
published for every release and every push to `main`
(`ghcr.io/abolfazlrwm/sokhan-api`, `ghcr.io/abolfazlrwm/sokhan-web`) with
`docker compose -f deploy/docker-compose.yml pull` and `up -d --no-build`.
Adding `--profile telegram` also starts the [Telegram bot](bot/README.md)
(`ghcr.io/abolfazlrwm/sokhan-bot`) once `TELEGRAM_BOT_TOKEN` and
`BOT_API_SECRET` are set.

The API migrates the database on startup (`AUTO_MIGRATE=true`); back up the
`postgres-data` volume before upgrading across releases. TLS, metrics,
scaling, backups, retention and the operator CLI are in
[docs/deployment.md](docs/deployment.md), symptoms and fixes in
[docs/troubleshooting.md](docs/troubleshooting.md), and every setting in
[.env.example](.env.example).

## Data and privacy

The browser demo downloads the page and the model weights; it does not
upload the audio. A self-hosted installation keeps recordings under
`DATA_DIR` and transcripts and usage in its database. Recordings of
finished jobs are deleted after 7 days and their transcripts are kept;
`AUDIO_RETENTION_DAYS` sets the window, and `0` keeps recordings until the
job is deleted. Users can export their data or delete their account from
the Account page. Summaries are off by default; turned on, they send
transcript text to the LLM endpoint you configure.

To check accuracy on your own material, evaluate representative recordings,
with the speakers' permission, on a local instance
([private evaluation](benchmarks/README.md#private-evaluation-sets-issue-61)).
Keep the recordings and the raw report private; share aggregate numbers.

## Documentation

[Architecture](docs/architecture.md) · [Deployment](docs/deployment.md) ·
[Troubleshooting](docs/troubleshooting.md) · [Benchmarks](benchmarks/README.md) ·
[Fine-tuning](training/README.md) · [Contributing](CONTRIBUTING.md) ·
[Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [Roadmap](docs/ROADMAP.md)

## Model credits

- **Server engine (default):** [`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
  by givia, licensed [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/),
  converted to CTranslate2 with int8 weights by this project and published as
  [`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
  (changes: file format and weight precision only; provenance in its
  `conversion.json`, decision in [ADR 0009](docs/adr/0009-persian-default-engine.md)).
  It is tuned for Iranian Persian; set `WHISPER_MODEL_SIZE=large-v3-turbo`
  for English-first deployments.
- **Server engine (optional, `ENGINE=tinyasr`):** TinyASR's language packs
  from [`TelegramMessenger/TinyASR`](https://huggingface.co/TelegramMessenger/TinyASR)
  and its library [`dkaraush/tinyasr`](https://github.com/dkaraush/tinyasr),
  both Apache-2.0. Its card says the models were trained primarily on
  [YODAS v3](https://huggingface.co/datasets/espnet/yodas3) (CC BY 3.0). The
  API image builds the library from source and ships its licence.
- **Browser demo, Persian model:** [`C1Tech/whisper_base_persian`](https://huggingface.co/C1Tech/whisper_base_persian)
  (Apache-2.0) through [armantee's ONNX export](https://huggingface.co/armantee/whisper-base-persian-onnx).
- **Benchmark audio:** Mozilla Common Voice (fa), CC-0 ([benchmarks](benchmarks/README.md#data-attribution)).

## License

Sokhan is source-available under the [PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)
license (see [LICENSE](LICENSE)): reading, reviewing and evaluating the code
is free, and **noncommercial use** (personal projects, study, research,
nonprofits) is free. **Any commercial use** — deploying it for a business,
building client projects on it, reselling it, or hosting it as a service —
requires a paid license from the author:
[Abolfazl Ranjbaran](https://github.com/Abolfazlrwm).

Releases up to and including v1.4.1 (2026-11-26) were published under the
MIT License and remain under it.
