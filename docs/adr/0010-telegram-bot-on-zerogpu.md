# ADR 0010: Until there is a server, the Telegram bot runs reduced on a ZeroGPU Space

- Status: accepted
- Date: 2026-12-31 (after 1.17.0)

## Context

- The project has no server and no hosting budget yet. The full bot needs
  the API, a database, Redis and a worker, and the default engine peaked at
  1389.3 to 2126.8 MB of resident memory in the speed benchmark, depending
  on the CPU (benchmarks/README.md).
- Free hosts, checked on 2026-12-31: Render's and Koyeb's free instances
  have 512 MB of memory. Vercel runs functions with bundle, memory and
  duration limits that do not fit an 825 MB model decoding for tens of
  seconds per minute of audio. Since 2026 Hugging Face requires a paid plan
  for Gradio and Docker Spaces on CPU, but a free account in good standing
  may host two Gradio Spaces on ZeroGPU. Oracle's Always Free tier
  (2 Ampere cores, 12 GB) needs an international card and is not offered
  in every country; Cloud Run's free tier needs a billing account and
  scales to zero.
- The project's Hugging Face account qualifies for ZeroGPU and already
  publishes the default engine.

## Decision

- **A reduced bot in `bot/space/`.** One Gradio Space process, built with
  `gradio.Server`: a `/telegram` webhook route, a queued `/transcribe`
  endpoint and a short page. No accounts, plans, history or stored audio;
  files of up to five minutes and 20 MB, the most the Bot API lets a bot
  download.
- **The product's engine on the GPU.** The file is cut into the product's
  pause-cut windows on the CPU; all windows are decoded in one `@spaces.GPU`
  call by `FasterWhisperTranscriber` with the pinned default weights (int8
  weights, float16 compute), then merged and post-processed as in the API.
  The GPU does the decoding; the CPU-only pattern of registering an unused
  GPU function to satisfy ZeroGPU's startup check was rejected.
- **The bot calls its own endpoint through the public address** with the
  owner's token, so ZeroGPU counts its GPU time against that account instead
  of treating it as anonymous.
- **Deployment from CI.** The *Bot Space* workflow uploads the app with
  `backend/sokhan`, waits for the Space, transcribes a fixture clip through
  `/transcribe`, and registers the webhook when the repository has a
  `TELEGRAM_BOT_TOKEN` secret. The webhook secret is an HMAC of the bot token,
  so there is no second secret.

## Alternatives considered

- **Wait for a server.** The full bot is ready for one
  (`--profile telegram`), but nothing could be tried until then.
- **CPU inference on the ZeroGPU Space.** Works technically, but uses the
  free GPU allowance as a way around the paid CPU plan.
- **Oracle Always Free.** The best free hardware, but the sign-up
  requirements and regional availability rule it out for this project now.
- **The transformers weights with PyTorch on ZeroGPU.** The best-supported
  path on ZeroGPU, but a different inference stack from the product's, so
  nothing measured would apply to it.

## Consequences

- The CPU int8 result does not describe the Space's float16 compute.
  A [paired measurement](../../benchmarks/README.md#telegram-bot-accuracy)
  was added on 2027-01-01 for short read speech.
- The free account's daily ZeroGPU quota limits how much the bot can
  transcribe; the bot tells users when it runs out. A Space without visits
  sleeps, and the next update waits while it starts.
- PyTorch stays at 2.10, the last release with CUDA 12 libraries:
  CTranslate2 4.9 needs CUDA 12's cuBLAS, and torch 2.11 and later ship
  CUDA 13. Dependabot ignores torch >= 2.11 for the bot.
- The Space keeps a Hugging Face token as a secret; `BOT_SPACE_HF_TOKEN` can
  supply a read-only one instead of the deploy token.
- When there is a server, the full bot replaces this one: same commands,
  accounts and plans, and the webhook is removed.
