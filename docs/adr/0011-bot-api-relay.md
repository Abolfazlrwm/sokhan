# ADR 0011: The bot Space reaches the Bot API through a relay on Vercel

- Status: accepted
- Date: 2026-12-31 (after 1.18.0)

## Context

- The reduced bot of [ADR 0010](0010-telegram-bot-on-zerogpu.md) runs on a
  Hugging Face Space. Telegram's updates reach it as inbound webhook
  requests, and quick answers ride on the webhook response. Everything else
  is an outbound call to api.telegram.org: `getFile`, the file download and
  the `sendMessage` that carries the transcript.
- Hugging Face does not let Spaces connect to api.telegram.org. Users of the
  forum report that the name does not resolve inside a Space, and Hugging
  Face staff called the block intended
  ([forum thread](https://discuss.huggingface.co/t/n8n-on-hugging-face-space-getaddrinfo-enotfound-api-telegram-org-connection-error/163348),
  July 2025; still reported in March 2026). After the 1.18.0 deploy the
  Space's `getMe` failed at startup and its page showed no bot link: the
  bot answered `/start`, but could not have delivered a transcript.

## Decision

- **A relay without code.** A Vercel project, `sokhan-telegram-relay`,
  whose only file is a `vercel.json` with two external rewrites:
  `/bot<token>/<method>` and `/file/bot<token>/<path>` to the same paths on
  api.telegram.org. Vercel's proxy forwards the request and streams the
  answer back.
- **Only this bot, nothing cached.** The rewrites match the bot's own id,
  the number before the colon in its token, so the relay forwards nothing
  for another bot; Telegram still checks the token. Caching of rewritten
  answers is off, so Vercel keeps no copy of a file it passes on.
- **The Space reads the relay's address** from its `TELEGRAM_API_ROOT`
  variable. Without it, the code calls api.telegram.org directly, which is
  right on a host that allows it.
- **Deployed and checked from CI.** With a `VERCEL_TOKEN` secret, the *Bot
  Space* workflow deploys the relay through Vercel's REST API, checks that
  it passes this bot's `getMe` and does not forward a made-up token of
  another bot, and stores its address in the Space. After registering the
  webhook, it waits until the Space's page links the bot, which happens
  once the Space has had an answer to `getMe`, and fails if that takes more
  than five minutes.
- **Retries.** A Bot API request is sent up to three times after a dropped
  connection or a 502, 503 or 504 from the relay, never after a refusal
  from Telegram.

## Alternatives considered

- **A public relay run by someone else.** It would see the bot token and
  every voice message and transcript.
- **The whole bot as a Vercel function, with the Space kept for
  `/transcribe`.** Functions are stateless and stop after 300 s on the free
  plan, so the queue and the one-file-per-chat rule would need a store, and
  the bot would be written a second time for another platform.
- **A Cloudflare Worker.** The same relay, but as code to maintain; the
  Vercel rewrites need none.
- **Telegram's own Bot API server (`telegram-bot-api`).** It needs a
  server, which the project does not have.

## Consequences

- The deploy needs a Vercel account on the free Hobby plan, which is for
  non-commercial use as this project is, and its token as the
  `VERCEL_TOKEN` secret.
- Voice messages and transcripts pass through Vercel's proxy in transit.
  Its runtime log lists request paths, and a Bot API path carries the
  token; only the Vercel account sees that log, and the Hobby plan keeps it
  for an hour.
- Vercel gives a proxied request 120 s; a Bot API call or a 20 MB download
  needs far less.
- A reply whose answer from Telegram was lost on the way back may arrive
  twice.
- Hugging Face may block more hosts. The deploy job's page check is what
  shows that the bot still reaches the Bot API.
- When the bot moves to a server (ADR 0010), the relay is no longer needed.
