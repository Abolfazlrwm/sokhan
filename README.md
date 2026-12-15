# Sokhan · سخن

**English** · [فارسی](README.fa.md)

**Turn Persian speech into text on your own device.** Try a voice message in the browser without sending the recording to a server, or self-host a searchable archive with subtitles and an API.

**[Try the live demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo)** · [Self-host Sokhan](#quickstart-self-hosting) · [See the accuracy measurements](benchmarks/README.md) · [API reference](https://abolfazlrwm.github.io/sokhan/api.html)

[![CI](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml/badge.svg)](https://github.com/Abolfazlrwm/sokhan/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Abolfazlrwm/sokhan?display_name=tag)](https://github.com/Abolfazlrwm/sokhan/releases)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-2dd4bf)](LICENSE)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/Abolfazlrwm/sokhan/badge)](https://securityscorecards.dev/viewer/?uri=github.com/Abolfazlrwm/sokhan)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%E2%80%933.12-3776ab)](backend/pyproject.toml)
[![Server WER 22.0% on 14 held-out Persian clips](https://img.shields.io/badge/server%20WER-22.0%25%20on%2014%20held--out%20clips-0f766e)](benchmarks/README.md#persian-fine-tunes-on-held-out-clips-measured-2026-12-09)

**Measured on the live browser demo:** on 37 short Persian clips the default Persian model made 52 word edits in 265 reference words (**19.6% WER**), versus 197 (**74.3%**) for multilingual small on the same CPU runner. Its training data is not published: on the 14 clips whose sentences appear in no public Common Voice training split we checked, it scores 27.7% against 81.2%. The **server** engine is measured separately: its default Persian engine scores **22.0%** on those 14 held-out clips, against 37.0% for the multilingual `large-v3-turbo` it replaced. [Listen to each recording beside both transcripts](https://abolfazlrwm.github.io/sokhan/listen/) or [inspect the raw results](benchmarks/results/browser-live-37.json).

**Why do the two error rates differ?** The browser result above uses 37 short clips.
The server badge uses [14 held-out clips](benchmarks/README.md),
with 100 reference words and a 95% interval of 13.2–31.5% WER.
Different test sets mean these numbers cannot rank the browser against the server.
Neither measures long or noisy recordings. [Noncommercial license](LICENSE).

### Hear the input, read the result

In the [browser demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo), switch between three clips to compare a human transcript with **two saved model outputs** from the [37-clip run](benchmarks/results/browser-live-37.json). No model download is needed to compare. Run the selected clip to measure a fresh result on your own device.

[Listen to the 3.5-second Common Voice clip](https://raw.githubusercontent.com/Abolfazlrwm/sokhan/v1.8.0/benchmarks/data/clips/cv_fa_00001501_39aee6016733.wav), or choose the first sample in the demo.

| | Persian text |
| --- | --- |
| Human reference | معلومه حسابی قاطی کردی |
| Browser output, v1.8.0 on CPU | معلومه حسابی قاطی کردی. |

This is **one example**, not an accuracy rating. On 16 additional short Persian clips selected before the decoder comparison, 11 improved, four tied and one got worse. [Inspect every reference, output and error count](benchmarks/results/persian-short-message-ab.json). Those tests do not establish accuracy on long interviews, regional accents or noisy meetings.

## Choose how to use it

| | Browser demo | Self-hosted service |
| --- | --- | --- |
| Where audio goes | Stays in the browser. The model downloads on first use. | To the API server you operate. |
| Best for | A quick voice message, microphone recording, TXT, SRT or WebVTT download | Long-running jobs, searchable transcripts, optional summaries, Telegram or MCP integration |
| Getting started | [Open the demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo); no account needed | [Docker quickstart](#quickstart-self-hosting) |

On CPU, the demo uses a [Persian-tuned Whisper base model](space/README.md) by default. For messages up to 10 seconds it prioritizes **the words**: a subtitle may cover the whole clip. Select **خط‌به‌خط با زمان** *before* running it if you want phrase-level timing. The self-hosted backend uses faster-whisper; its [separate benchmarks](benchmarks/README.md) should not be read as browser results.

## In the self-hosted app

**Fix a word without re-uploading the recording.** Open a completed job, select **Edit** next to a timed segment and save the correction. The copy button, archive search and downloads use the revised transcript. **Restore model text** undoes that cue. Original wording is retained for undo, so this is not a redaction tool.

- Upload audio or video, follow progress and download TXT, SRT, VTT, DOCX or JSON. Each line is scored from the model's word probabilities, and the uncertain ones are marked for human review. Failed jobs can be retried while the recording is still stored.
- Search the Persian archive across spelling and keyboard variants. Summaries are **optional and off by default**; they require a configured LLM endpoint.
- Use the OpenAI-compatible transcription endpoint, signed completion webhooks, [Telegram bot](bot/) or [MCP server](mcp-server/README.md).
- Point it at any SMTP server to turn on password reset with single-use links, email verification and password-change notices ([deployment guide](docs/deployment.md#7-email-password-reset-and-verification)).

![Upload, transcription and archive search in the self-hosted dashboard](docs/assets/demo.gif)

## Quickstart (self-hosting)

Prerequisites: Docker with the compose plugin. Whisper runs on CPU by
default — a GPU is not required.

```bash
git clone https://github.com/Abolfazlrwm/sokhan.git
cd sokhan
cp .env.example deploy/.env   # compose reads the .env next to the compose file
# edit deploy/.env and set POSTGRES_PASSWORD to a long random value
docker compose -f deploy/docker-compose.yml up -d --build
```

- Web dashboard: http://localhost:3000
- API and docs: http://localhost:8000/docs

The worker downloads the configured Whisper model on first transcription
(`WHISPER_MODEL_SIZE`, default: a Persian fine-tune of `large-v3-turbo`,
about 820 MB and pinned by commit; see [model credits](#model-credits)) and
caches it on the
`sokhan-data` volume (`HF_HOME=/data/huggingface`), so recreating the containers does not
download it again. To enable summaries, set
`SUMMARY_ENABLED=true` and your LLM variables in a `.env` file next to
`docker-compose.yml`.

**Schema upgrades are automatic.** On startup the API migrates the database
to the current Alembic head (`AUTO_MIGRATE=true`, the default). Databases
created by releases up to 1.5 — which bootstrapped tables without a version
stamp — are detected, stamped at the revision they already match and then
upgraded; existing rows are never rewritten. To run migrations as a separate
deploy step instead, set `AUTO_MIGRATE=false` (the API then refuses to start
on an outdated schema) and run:

```bash
docker compose -f deploy/docker-compose.yml run --rm api \
  alembic -c /app/alembic.ini upgrade head
```

Back up the `postgres-data` volume before upgrading across releases.

Running it for real — TLS, readiness and Prometheus metrics, scaling
workers, backups, retention and the `sokhan` operator CLI — is covered in
[docs/deployment.md](docs/deployment.md); symptoms and fixes are in
[docs/troubleshooting.md](docs/troubleshooting.md). Contributors: `make
help` lists the lint/type/test/E2E targets CI runs.

### Prebuilt images (skip the build)

Every push to `main` and every tagged release publishes images to GHCR via
the `docker.yml` workflow, so self-hosting does not have to compile
anything:

```bash
docker pull ghcr.io/abolfazlrwm/sokhan-api:latest
docker pull ghcr.io/abolfazlrwm/sokhan-web:latest
```

`deploy/docker-compose.yml` references the same image names next to its
`build:` blocks: keep `up -d --build` to build locally, or
`docker compose -f deploy/docker-compose.yml pull` and
`up -d --no-build` to run the published images. Pinned versions follow the
git tags (e.g. `ghcr.io/abolfazlrwm/sokhan-api:1.16.0`). The dashboard calls
the API through its own `/api` path, which the web server proxies to
`API_PROXY_TARGET` (default `http://api:8000`, baked at build time), so one
image works on any host or domain.

## How it works

```mermaid
flowchart LR
    subgraph clients [Clients]
        web["Next.js dashboard<br/>fa/en, RTL-first"]
        bot["Telegram bot"]
        mcp["MCP server<br/>(AI agents)"]
        oai["OpenAI-compatible<br/>clients"]
    end
    web -- "httpOnly cookie + CSRF" --> api
    bot -- "bearer token" --> api
    mcp -- "bearer token" --> api
    oai -- "POST /v1/audio/transcriptions" --> api
    api["FastAPI<br/>auth · jobs · review · exports · quota · search"]
    api -- "SQLAlchemy + Alembic" --> db[("PostgreSQL<br/>users · jobs · segments · usage")]
    api -- "job id" --> redis[("Redis broker")]
    api -- "streamed upload" --> files[("DATA_DIR/audio")]
    redis --> worker["Celery worker<br/>decode → ≤30 s windows cut at pauses<br/>→ faster-whisper → merge → punctuation + polish"]
    worker -- "claim · heartbeat · results" --> db
    files --> worker
    worker -- "HMAC-signed webhook" --> hook["callback_url"]
    worker -. "optional summary" .-> llm["OpenAI-compatible LLM"]
```

- **Queued, crash-safe jobs.** The database row is the source of truth: workers claim a job with a compare-and-set update and keep a heartbeat, so a duplicate delivery never runs a job twice at the same time, and a crashed worker's job is taken over once its heartbeat goes stale.
- **Honest limits.** Plan caps and monthly allowances count queued work as reserved and are re-checked against the decoded audio, not just the uploader's metadata.
- **Measured, not assumed.** Accuracy claims come from a versioned Persian benchmark with bootstrap confidence intervals; performance changes ship with a reproducible benchmark ([benchmarks](benchmarks/README.md)).

Details, including the job lifecycle and its failure paths: [docs/architecture.md](docs/architecture.md).

## Guides and integrations

| I want to… | Start here |
| --- | --- |
| Configure model, storage, quotas or summaries | [Environment variable reference](.env.example) |
| Run a server behind HTTPS, monitor it or back it up | [Deployment](docs/deployment.md) · [Troubleshooting](docs/troubleshooting.md) |
| Call the REST API | [Interactive API docs on your local server](http://localhost:8000/docs); use `POST /jobs` for queued jobs or `POST /v1/audio/transcriptions` for an OpenAI-compatible request |
| Connect an AI client or Telegram | [MCP setup and tools](mcp-server/README.md) · [Telegram bot](bot/) |
| Compare or train models | [Benchmarks and uncertainty](benchmarks/README.md) · [Fine-tuning](training/README.md) · [Self-hosted Gradio comparison](space/gradio/) |
| Change the code or report a problem | [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) |
| See what shipped or what comes next | [Changelog](CHANGELOG.md) · [Releases](https://github.com/Abolfazlrwm/sokhan/releases) · [Roadmap](docs/ROADMAP.md) |

## Data and privacy

The browser demo downloads public assets and model weights; **it does not upload the audio**. On a self-hosted installation, recordings are stored under `DATA_DIR`, with transcripts and usage in the database. `AUDIO_RETENTION_DAYS` can remove recordings of finished jobs while keeping their transcripts. The Account page lets a user export data or delete the account. Optional integrations have their own data paths: for example, enabling LLM summaries sends transcript text to the endpoint you configure.

For an accuracy check on **your** use case, evaluate representative recordings with the speakers' permission on a local instance. Keep both recordings and the raw report private: the benchmark output contains reference text and model transcripts. Share aggregate metrics, not people's voice messages.

## Model credits

- **Server engine (default):** [`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
  by givia, licensed [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/),
  converted to CTranslate2 with int8 weights by this project and published as
  [`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
  (changes: file format and weight precision only; provenance in its
  `conversion.json`, decision in [ADR 0009](docs/adr/0009-persian-default-engine.md)).
  It is tuned for Iranian Persian; set `WHISPER_MODEL_SIZE=large-v3-turbo`
  for English-first deployments.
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
