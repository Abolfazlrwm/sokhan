# Sokhan Telegram bot

Send the bot a voice message or an audio or video file and it replies with
the Persian transcript. There are two ways to run it.

## With a Sokhan server

`sokhan_bot` uses the API with each Telegram user's own account. The first
message signs the user in through `POST /auth/telegram` with the shared
`BOT_API_SECRET`, which creates an account on the free plan if there is none.
Files go through `POST /jobs` under that plan's limits (a voice longer than
the plan allows is refused before upload), and the transcript is sent when
the job completes. The bot polls Telegram, so it needs outbound HTTPS but no
public address.

| Command | What it does |
| --- | --- |
| `/start` | the welcome text and a code that links the user's web account |
| `/quota` | the plan and this month's usage |
| `/upgrade` | the plans |
| `/track <id>` | the status of a job |

| Setting | Meaning |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | the token from [@BotFather](https://t.me/BotFather) |
| `BOT_API_SECRET` | the same value as the API's |
| `API_BASE_URL` | the API, `http://localhost:8000` by default (`http://api:8000` in compose) |
| `WEB_BASE_URL` | the dashboard origin, for links |

Each user's API token is kept in `data/bot-tokens.json` under the working
directory, written with mode 0600 and replaced atomically. To run it with the
rest of the stack, see the
[deployment guide](../docs/deployment.md#9-telegram-bot). For development:

```bash
pip install -e "bot[dev]"
pytest bot/tests
TELEGRAM_BOT_TOKEN=... BOT_API_SECRET=... python -m sokhan_bot.main
```

## Without a server

[`space/`](space/README.md) runs a reduced bot,
[@sokhan_repo_bot](https://t.me/sokhan_repo_bot), on a Hugging Face ZeroGPU
Space, [Abol0pati/sokhan-bot](https://huggingface.co/spaces/Abol0pati/sokhan-bot):
no accounts, plans or history, files of up to five minutes, SRT subtitles
for a minute or more and `/text` in groups. Timed text stays in memory
for up to ten minutes for TXT, SRT and WebVTT downloads. It runs the
Whisper engine of `backend/sokhan` on a GPU slot, with this package's
`split.py` and `texts.py`; the server's default engine is TinyASR. The
*Bot Space* workflow publishes it and, once the repository has a
`TELEGRAM_BOT_TOKEN` secret, registers its webhook, command menus and
descriptions.
