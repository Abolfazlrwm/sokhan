# Changelog

All notable changes to Sokhan are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/) and the project versions with [Semantic Versioning](https://semver.org/).

## [Unreleased]

TinyASR's Persian pack becomes the default engine: 10.87% WER on the
held-out set against 13.83% for the Whisper fine-tune, a minute of audio in
2.66 seconds instead of 33.52 on the same CPU, and a 34.2 MiB download
instead of 825 MB. The Whisper fine-tune stays as `ENGINE=whisper`. The
browser demo runs the same pack through WebAssembly. An installation that
relied on the default engine switches on upgrade; see the first item under
Changed. No database migration.

### Added

- Build an experimental standalone HTML copy from the verified offline
  cache without embedding projects, recordings or alternate language packs.
- Move ranges on a zoomable timeline, correct linear drift with two anchors,
  and export bilingual cues with named speakers and editable style presets.
- Add opt-in local recovery, previewed phrase replacement, draft pause
  boundaries and editable speaker tags for two-channel interviews.
- Offer a separate TinyASR review pass and experimental on-device WebM
  export. Neither runs during normal transcription.
- Import SRT and WebVTT locally, shift a full track in one undoable edit,
  and trim or repeat a cue on the waveform without running recognition.
- Export styled ASS subtitles, review reading speed and timing, and preview
  portrait captions with word highlights when TinyASR provides matching times.
- Preview editable subtitles on local video, change the typeface, size,
  colour or placement and export a text-only project for later work. The
  responsive studio includes a dark theme and an optional low-memory mode.
- Install the standalone demo where the browser supports it. Process up to
  ten local files in order, edit and split timed cues, preview personal
  vocabulary replacements and export the completed results together as ZIP.
- The standalone demo can prepare TinyASR for offline use. Check the input
  level, seek on the waveform and search timed lines without uploading audio.
- The held-out benchmark scores TinyASR's Persian packs (`fa`, and `en-fa`
  for English with Persian), int4 Zipformer models of 34.2 and 28.7 MiB
  under Apache-2.0, next to the Whisper engines; the workflow builds
  TinyASR's library from source. In the first run the `fa` pack scored WER
  10.87% (95% interval 9.41 to 12.35), 2.95 points below the Whisper
  engine in the same run (-4.21 to -1.66). Its training data is not fully
  published, so overlap with these clips cannot be checked
  ([benchmarks](benchmarks/README.md#tinyasr)).
- `ENGINE=tinyasr` transcribes with a TinyASR language pack instead of
  faster-whisper: `TINYASR_PACK=fa` (34.2 MiB) or `en-fa`. The API image
  builds TinyASR's library from a pinned commit with a pinned Rust
  toolchain (`backend/scripts/build_tinyasr.sh`) and ships it with its
  licence. Its segments carry no confidence, so none is flagged for
  review ([ADR 0012](docs/adr/0012-tinyasr-engine.md)).
- TinyASR decodes English with the `en-fa` pack, loaded with the first
  English job, and a job in `auto` in whichever of Persian and English
  tinylid hears in each window; a pack used to decode only its own
  languages, and `auto` meant Persian. Its files at the pinned Hub commit
  must match the SHA-256 the Hub lists, and the API logs an error at
  startup when `ENGINE=tinyasr` has no library.
- The speed benchmark measures the `fa` pack through the product's steps:
  2.66 seconds per audio minute and a peak of 308.3 MB resident, against
  33.52 seconds and 1389.4 MB for the Whisper engine on the same AMD EPYC
  7763 runner.
- A `tinyasr` CI job builds the library, transcribes fixture clips through
  the engine and checks that tinylid hears them as Persian; the compose
  smoke test checks that `/healthz` names `tinyasr:fa` and that the image's
  library loads.
- The weekly fixture gate decodes TinyASR's `fa` pack too. Its first run,
  10.27% (95% interval 5.79 to 15.16) on the 37 clips, is the pack's
  baseline.
- The browser demo runs TinyASR's `fa` pack through TinyASR's WebAssembly
  build, which CI builds from the commit and Rust toolchain the API image
  pins. The pack and Silero VAD come from the Hub at the server's pinned
  commit, must match the same SHA-256 and stay in the browser's cache. In
  headless Chromium on the 37 fixture clips it scored 12.83% WER (95%
  interval 7.41 to 18.85) against 19.62% (13.67 to 25.68) for the Persian
  Whisper base, and decoded the clips in 20.54 seconds against 112.19
  ([benchmarks](benchmarks/README.md#browser-demo-accuracy)). The Space sync
  builds the WebAssembly in a job that holds no Space token.
- `benchmarks/stats.py` reads the sessions `browser_asr.mjs` writes, so the
  browser figures can be recomputed from the committed results.
- The manual *Bot accuracy* workflow compares the live ZeroGPU bot with
  CPU int8 on the same 37 recordings. One GPU allocation covers independent
  decodes. WER, CER and paired intervals use the 14 clips outside the
  public training splits; the full fixture is a separate diagnostic.
  The [first comparison](benchmarks/README.md#telegram-bot-accuracy) found
  no clear difference. The Space shows every held-out disagreement with
  both transcripts and a link to the recording.
- The Telegram bot offers merged raw text, a reading view, timestamps
  and a list of low-confidence segments. Views reuse the original decode,
  expire with the files and leave the first reply and subtitles alone.
  The manual bot benchmark adds [simulated voice notes](benchmarks/README.md#simulated-voice-notes)
  without using Telegram messages or changing the weekly gate.
- Two short recordings already queued in separate chats can share a
  ZeroGPU allocation. The bot offers TXT, SRT and WebVTT downloads from
  timed text kept in RAM for up to ten minutes. The requester can clear
  that copy early. A quota refusal links to the browser demo without
  forwarding the recording.
- The Telegram bot's Space works in groups: `/text` in reply to a voice
  message, an audio file or a video transcribes that message, and other
  group messages are left alone. A recording of a minute or more also gets
  its transcript as SRT subtitles. The bot replies to the recording with
  one status message that becomes the transcript, tells a file behind
  others its place in the queue, and no longer transcribes a file twice
  when Telegram sends its update again. When the GPU quota is short it
  says how long a recording may still be. The deploy sets the command menus and the bot's
  descriptions, and the Space has a `/segments` endpoint: the transcript
  as timed segments in JSON. `sokhan.core.formats` loads python-docx only
  for the Word export, so the Space can bundle it without the library.

### Changed

- **The default engine is TinyASR's `fa` pack** (`ENGINE=tinyasr`), after the
  held-out, conditions and speed runs of this release
  ([ADR 0013](docs/adr/0013-tinyasr-default.md)). To keep the Whisper
  fine-tune, set `ENGINE=whisper` in `deploy/.env` before upgrading; its
  weights stay on the `sokhan-data` volume either way. Under the default
  no line is flagged for review, and `POST /v1/audio/transcriptions`
  answers 422 for a language other than `fa`, `en` or `auto`, naming the
  ones the engine decodes; `ENGINE=whisper` decodes the others. Running the
  API or the worker outside the image now needs TinyASR's library
  (`backend/scripts/build_tinyasr.sh`) or `ENGINE=whisper`.
- The README, its Persian version, the project site and the docs describe
  TinyASR as the default and the Whisper fine-tune as `ENGINE=whisper`.
  The Telegram bot's Space keeps the Whisper engine: Hugging Face hosts CPU
  Spaces only on paid plans.
- The browser demo starts with TinyASR on every device; WebGPU no longer
  selects `large-v3-turbo`, which stays in the list. Its first card shows
  TinyASR's recorded output next to the Persian base and multilingual small.
  On the 14 clips held out from the public Common Voice training splits the
  difference from the Persian base is not settled: -4.95 points (-13.04 to
  2.08).
- The *Conditions benchmark* workflow measures TinyASR's `fa` pack unless
  the run names another engine, and `benchmarks/conditions.py` records
  TinyASR's decoding settings. In its first run the pack lost 0.91 WER
  points on long files (95% interval 0.18 to 1.63) and 3.68, 15.99, 38.91
  and 70.94 points under babble at 20, 10, 5 and 0 dB, where the Whisper
  engine lost 1.32 and 5.14, 21.57, 42.91 and 81.61. At 5 and 0 dB it
  returned no text for 114 and 245 of the 500 clips. A second run, with
  five of six jobs on other CPU models, gave the same transcripts
  ([benchmarks](benchmarks/README.md#long-recordings-and-babble)).
- `benchmarks/README.md` reports the held-out run of 2026-12-31, where the
  Whisper engine scored 13.83% (12.06 to 15.60). On an AMD runner, 46 of
  its 500 transcripts differed from the Intel runner's of the day before
  despite the pinned CTranslate2 kernels; the README now says so.
- The README, its Persian version and the project site show that run, with
  TinyASR's packs next to the Whisper engines, and the speed run with the
  `fa` pack. `/healthz` (`whisper_model`), the `sokhan_build_info` metric
  and the `model` field of the OpenAI-compatible response name the engine
  in use, `tinyasr:<pack>` with TinyASR.

### Fixed

- The bot Space sends a Bot API request again after a dropped connection
  or a 502, 503 or 504, never after Telegram's refusal, and reports an
  answer that is not JSON as such. A failed `getMe` at startup used to
  leave the Space page without the bot link until the next restart; the
  Space now asks again every minute.
- The *Bot Space* workflow fails when the Space has not reached the Bot API
  five minutes after the webhook is registered, judged by the bot link on
  its page. Its own Telegram calls are sent again after a reset
  connection, and a refusal shows Telegram's reason instead of the bare
  HTTP status.

### Security

- The benchmark extras require pyarrow 26.0.1, the first release without
  the Brotli decoder advisory GHSA-9v8h-qqgm-4m35. `SECURITY.md` lists how
  the bot image and the bot Space pin their dependencies, and
  `bot/space/osv-scanner.toml` records why the Space's torch 2.10.0 stays
  despite two advisories in code it does not use.

## [1.18.0] - 2026-12-31

The Telegram bot runs without a server: [@sokhan_repo_bot](https://t.me/sokhan_repo_bot)
decodes with the default engine on a free Hugging Face ZeroGPU Space, and
the full bot now ships as an image that joins the compose stack with
`--profile telegram`. A conditions benchmark measures the product's path on
the held-out clips joined into long recordings and mixed with babble:
long files add 1.32 WER points, babble at 10 dB adds 21.57. No database
migration.

### Added

- The Telegram bot ships as an image (`ghcr.io/abolfazlrwm/sokhan-bot`)
  and runs with the rest of the stack under the compose profile
  `telegram`: `docker compose -f deploy/docker-compose.yml --profile
  telegram up -d` ([deployment guide](docs/deployment.md#9-telegram-bot)).
- A reduced Telegram bot for a free Hugging Face ZeroGPU Space
  (`bot/space/`, [Abol0pati/sokhan-bot](https://huggingface.co/spaces/Abol0pati/sokhan-bot)),
  live as [@sokhan_repo_bot](https://t.me/sokhan_repo_bot): the default
  engine decodes on a GPU slot, files of up to five minutes, and nothing is
  stored. The *Bot Space* workflow publishes it, checks its `/transcribe`
  endpoint on a fixture clip and registers the webhook.
- `benchmarks/conditions.py` and the *Conditions benchmark* workflow run the
  product's transcription steps on the held-out clips as separate files,
  joined into 10-minute recordings, and mixed with babble at 20, 10, 5 and
  0 dB, and pair each condition with the clean run. A stand-in for the
  consented recordings #61 asks for.

### Changed

- The README and `benchmarks/README.md` report the first conditions run
  (default engine, 500 held-out clips): decoding the clips joined into
  long files adds 1.32 WER points (95% interval 0.23 to 2.46); babble adds
  5.14 points at 20 dB, 21.57 at 10 dB, 42.91 at 5 dB and 81.61 at 0 dB.
- `docs/ROADMAP.md` lists only open work, each item with how it will be
  measured; shipped phases are in this changelog. The old page still
  described the MIT license and the 37-clip fixture as the evaluation rule.
- `docs/architecture.md` describes the orthography polish after the
  punctuation pass, the 7-day audio retention and the ZeroGPU bot.
- The browser demo no longer labels `large-v3-turbo` the most accurate
  model, which nothing measured in the browser, and its texts, the demo's
  Space card and the project site describe what runs where without
  promotional wording. The site's windowing description matches the
  pause-cut windows of 1.14.
- The contributing guides now say that a free Hugging Face account may
  host two Gradio Spaces on ZeroGPU; they used to say every Gradio or
  Docker Space needs PRO.
- The training docs and model cards point at `benchmarks/HISTORY.md` for the
  old fixture rows, warn that the training mirror contains most held-out
  sentences, score new fine-tunes on the held-out set, and drop the
  predictions nothing measured. `docs/free-gpu.md` no longer says a free
  Space can run the API on CPU, and no longer suggests a VPN to get around
  Colab's regional restriction.
- ADR 0010 records why the Telegram bot runs reduced on a ZeroGPU Space
  until there is a server, and what that costs.

### Fixed

- The Telegram bot's welcome text no longer promises a summary next to
  every transcript; summaries are off unless the server enables them.

## [1.17.0] - 2026-12-31

The README's accuracy figures now come from 500 held-out Common Voice
clips whose speakers and sentences are absent from the default engine's
published training data, measured in CI with 95% intervals, together with
CPU speed and memory. Recordings of finished jobs are now deleted after 7
days by default; read the upgrade note under Changed before updating. No
database migration.

### Added

- A held-out benchmark set of 500 Common Voice 26.0 test clips whose
  speakers and sentences are absent from the default engine's published
  training data, one clip per speaker, chosen by fixed rules
  (`benchmarks/heldout.py`). The *Held-out benchmark* workflow rebuilds the
  selection from pinned dataset commits and scores the default engine,
  `large-v3-turbo`, `medium` and `small` on it.
- Benchmark sessions record the CPU model, its vector extensions and the
  CTranslate2 kernel settings they ran with.
- `benchmarks/speed.py` and the *Speed benchmark* workflow measure seconds of
  processing per minute of audio and peak memory on CPU for the default
  engine and `small`, through the same steps as the OpenAI-compatible route.
- `CONTRIBUTING.md` states the terms contributions are accepted on: the
  PolyForm Noncommercial license, plus a license to the maintainer that
  lets the separate commercial license cover contributed code.

### Changed

- The README's accuracy numbers come from the held-out set, measured in CI:
  13.97% WER for the default engine against 35.40% for `large-v3-turbo` on
  500 clips (3,421 words). They replace 22.0% on 14 clips (100 words), which
  came from a local run that the weekly CI never reproduced (23.0% in three
  runs, 26.0% on 2026-12-28). The README also shows the CPU speed and memory
  measured in CI, and no longer quotes the locally measured memory figures.
- `benchmarks/README.md` holds only the protocol and the CI results; earlier
  measurements moved, unchanged, to `benchmarks/HISTORY.md`.
- The weekly held-out run compares each engine with
  `benchmarks/results/heldout/baseline.json` and fails above one WER point.
- The dashboard's title, description and landing text no longer claim
  accuracy or speed that nothing measures, and no longer promise a summary,
  which is off by default.
- Recordings of finished jobs are deleted after 7 days by default
  (`AUDIO_RETENTION_DAYS=7`); transcripts stay. Until now they were kept
  until the job was deleted. **Upgrading:** an `.env` that already sets
  `AUDIO_RETENTION_DAYS` keeps its value; without it, the first purge after
  the upgrade removes the audio of every finished job older than 7 days.
  Set `AUDIO_RETENTION_DAYS=0` to keep recordings as before.

### Fixed

- `POST /v1/audio/transcriptions` no longer holds the whole recording in
  memory. A file over the plan's per-file cap is refused from its metadata,
  or as soon as the decoded audio passes the cap, and the rest is decoded
  and transcribed window by window as in the worker. Before, a long upload
  was decoded in full before the cap was checked, which could exhaust the
  API process's memory.
- Measuring an upload that carries no container duration counts the
  decoded samples instead of keeping them all in memory.
- Job progress moves again while a chunk is being decoded. Since 1.6.0 the
  engine collected every segment of a chunk before reporting any progress,
  so a recording shorter than one 30-second window sat at 0% until it was
  done.
- With `CELERY_ENABLED=false` the audio retention purge ran only when the
  API started; it now also runs after every job, as with the Celery worker.

## [1.16.0] - 2026-12-15

Compare Persian transcripts before downloading a model, then export your
own recording as text or timed subtitles in the [browser demo](https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo).

### Added

- Compare the human reference with recorded Persian Base and multilingual
  Small outputs for each of the three sample clips. The examples come from
  the [37-clip browser benchmark](https://github.com/Abolfazlrwm/sokhan/blob/v1.16.0/benchmarks/results/browser-live-37.json), not a fresh run or a claim about overall accuracy.
- Download WebVTT as well as SRT for timed results. Both exports use the
  same cues, skip blank or invalid intervals and preserve Persian text.

### Fixed

- Cancelling a sample or file keeps late audio and worker callbacks from
  replacing a newer result. A late microphone grant releases its tracks.
- Browser controls still work when preference storage is unavailable.
- Server subtitle exports keep each speaker label inside one cue and omit
  blank names, without changing timestamps or the source segments (#126).

## [1.15.0] - 2026-12-10

Accounts can recover themselves. With an SMTP server configured, Sokhan
mails password-reset links, confirms addresses and warns owners when a
password changes; optionally, uploads wait for a confirmed address. Without
SMTP settings nothing changes. Includes database migration `0010` (one
nullable column, applied automatically on start). Verified end to end on a
running stack through a real SMTP exchange, besides the automated suites.

### Added

- **Email over SMTP: password reset, address verification and security
  notices.** Configure any SMTP relay (`SMTP_HOST`, `SMTP_PORT`,
  `SMTP_SECURITY=starttls|ssl|none`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
  `MAIL_FROM`) and the dashboard gains "Forgot your password?", a
  confirmation link after sign-up (with a resend button on the upload and
  account pages) and a notice to the owner after every password change.
  Reset links are stateless HMAC tokens bound to the current password hash:
  valid 30 minutes, usable once, dead after any password change. A reset
  signs every other session and API token out, signs the browser in and
  lifts a login lockout. Links are built from `WEB_BASE_URL`, never the
  `Host` header, and carry the token in the URL fragment, which no server
  or log sees. "Forgot password" answers the same for unknown addresses and
  sends at most `MAIL_MAX_PER_ADDRESS_PER_HOUR` (3) emails to one address.
  New endpoints: `POST /auth/password/forgot`, `POST /auth/password/reset`,
  `POST /auth/email/verify`, `POST /auth/email/verify/resend`;
  `GET /auth/status` reports `email_enabled`, `email_verified` and
  `email_verification_required`. Without SMTP settings nothing changes.
- `REQUIRE_VERIFIED_EMAIL=true` holds uploads (`403 email_unverified`)
  until the account's address is confirmed, so one person cannot multiply
  the free tier with throwaway addresses. Telegram accounts are exempt.
- `sokhan send-test-email ADDRESS` checks the mail settings;
  `MAIL_BACKEND=file` writes messages to `DATA_DIR/mail-outbox` for
  development, which the new end-to-end tests read the links from.
- Database migration `0010` adds `users.email_verified_at` (nullable,
  reversible).

### Fixed

- Switching language logged "Encountered a script tag while rendering React
  component" in the browser console: a new locale is a new root layout, and
  swapping it on the client made React re-render `<html>` with the
  pre-paint theme script. The language button now loads the other locale as
  a fresh document, which also resets `lang` and `dir` cleanly. Found by
  driving the dev server; production builds do not print React warnings.
- In Persian emails an address such as `name-123@example.com` wrapped at the
  hyphen and read out of order; it is now one isolated left-to-right unit.

- Every browser visit logged a `RangeError` in the dashboard server:
  browsers ask for `/favicon.ico` on their own, the site had none, and the
  path fell into the `[locale]` route, where the landing page formatted
  numbers for the "locale" `favicon.ico` before the layout's 404 took
  effect (any dotted root path, such as `/robots.txt`, did the same). The
  landing page now checks its locale itself, the site serves a
  `favicon.ico` in the logo's design, and an end-to-end test requires a
  clean 404 for stray root paths. `web/AGENTS.md`, which `next dev` writes
  since Next.js 16.5, is ignored.

## [1.14.1] - 2026-12-10

The dashboard fits a phone, and a measurement kept a feature out. On a
360-pixel screen every page used to scroll sideways (the English header
made it 471 pixels wide); Persian file sizes read naturally; and word-level
underlining, built for this release, was measured first and not shipped:
word probabilities do not point at the wrong words. No database migration.

### Added

- `benchmarks/confidence.py` measures word probabilities too, and the
  answer is that they do not point at wrong words: underlining words below
  0.5 would have marked 7 words on the fixture, none of them wrong, and at
  0.8 only 7 of 44; the misrecognitions scored 0.67–0.95. Almost every low
  score belongs to the first word of a segment (36 of 37 first words at 0,
  ½, ⅔, ¾ or ⅘: one token scoring about zero), an alignment artifact. So
  the dashboard does not underline words; the stored session and the
  analysis are in the benchmarks for the next attempt.

### Fixed

- On a phone the dashboard was wider than the screen: at 360 pixels the
  English header pushed every page to 471 pixels (the Persian one to 387),
  so pages scrolled sideways. Below the `sm` breakpoint the header links
  are icons with screen-reader labels and the logo is the way home; an
  end-to-end test checks both languages, signed in and out, on a 360-pixel
  screen.
- The upload form showed a file's size as "MB 1.3" in Persian: a Latin
  unit in a right-to-left line is moved in front of the number. Sizes now
  use the locale's digits and units ("۱٫۳ مگابایت", "1.3 MB").

## [1.14.0] - 2026-12-10

Transcripts that are more accurate and easier to review. Long recordings
are cut at pauses instead of mid-word, every line gets its own confidence
so the review flags land on the lines with errors, and the Persian polish
puts half-spaces (ZWNJ) where the engine leaves them out. In an end-to-end
run of a 106-second recording through the dashboard with the real engine,
35 word errors became 27, and five of the six lines flagged for review
held an error (before, confidence was one value per 30-second window and
nothing was flagged). No database migration. **Upgrading:** an `.env`
copied from an older `.env.example` sets `LOW_CONFIDENCE_THRESHOLD=0.5`;
change it to 0.9 (see Changed).

### Added

- `GET /auth/status`: who is signed in, if anyone, with the CSRF token —
  `signed_in: false` for a visitor instead of a 401.
- `WHISPER_WORD_CONFIDENCE` (default `true`) and `benchmarks/confidence.py`,
  which measures how well each confidence signal points at word errors.

### Changed

- **Review flags point at the lines that need checking.** A segment's
  confidence was faster-whisper's `exp(avg_logprob)`, which it computes once
  per 30-second window and copies to every segment in it. With the default
  engine it stayed between 0.84 and 0.97 on the fixture, even on a clip with
  100% WER, so the 0.5 review threshold never flagged anything. Decoding
  now asks for word timestamps and each segment's confidence is the mean
  probability of its own words; `LOW_CONFIDENCE_THRESHOLD` defaults to 0.9.
  On the 14 fixture clips held out from the engine's training data the new
  value ranks clips by WER at Spearman −0.77, against −0.42 for the window
  value, and at 0.9 it flags the clips holding 17 of the 22 word errors
  (the window value: 9) and one of the four error-free clips. The text is
  the same (all 37 clips, and the four windows of a 106 s recording), and
  the extra alignment pass per window stayed within run-to-run noise in
  four CPU timings; `WHISPER_WORD_CONFIDENCE=false` skips it.
  **Upgrading:** transcripts made before keep their stored values, and an
  `.env` copied from an older `.env.example` sets
  `LOW_CONFIDENCE_THRESHOLD=0.5`, which now flags almost nothing: change it
  to 0.9.
- **Long recordings are cut at pauses, not mid-word.** Whisper decodes 30
  seconds at a time, and the pipeline cut a recording every 30 seconds with
  a 1-second overlap, so a word spoken across a cut was garbled or written
  twice ("معنی عدالت نمیدیم با معنی عدالت"). Each window now ends in the
  longest pause of its last 10 seconds — the likeliest gap between two
  sentences — and the next window starts there, so windows share no audio.
  Measured with the default engine on three 92-106 s recordings built from
  20 fixture clips (0.7, 0.25 and 0 s between sentences): 81 → 74 word
  edits in 414 reference words. On recordings of all 37 clips (shuffled,
  with and without background noise) 79 of 79 cuts fell between two
  sentences; cutting at the latest pause instead managed 55 of 68. A window
  without any pause (continuous speech, music, noise) keeps the 30-second
  cut with overlap, and the streaming and full decode still produce
  identical windows.
- **Persian half-spaces (ZWNJ) in more places.** The orthographic polish
  now separates a suffix glued to a final ه (`جادههای` → `جاده‌های`,
  `سادهتر` → `ساده‌تر`; `بهتر` stays whole), joins clitics the engine
  writes as words of their own (`کرده ایم` → `کرده‌ایم`, `حرفه ای` →
  `حرفه‌ای`, `خونه ی` → `خونه‌ی`), and knows 1,560 می/نمی verb forms
  generated from stems and endings instead of 115 listed by hand
  (`میتوانیم`, `میکردند`, `نمیتونم`, the impersonal `نمیتوان`). Forms that are other words too are
  left alone: `میدانی` (دو و میدانی — the old list turned all 32 in a
  sample of Persian Wikipedia into `می‌دانی`), `میدوی`, `میخونه`, `میشی`;
  `نمیاد` keeps its common spelling. On 570 transcript lines from the
  benchmark sessions 43 changed, all correctly; on 341k words of Persian
  Wikipedia 117 of 118 changes were right (the miss: a vocative «ای» in
  verse). The browser demo applies the same rules, held to the backend's
  output by a shared test file. Benchmark scores do not change:
  normalization v3 does not join clitics, and every stored session
  re-scores to its published numbers.

### Fixed

- Every public page logged a failed request in the browser console of a
  visitor: the dashboard asked `GET /auth/session` who was signed in, and
  that answers 401 when no one is. The dashboard now asks
  `GET /auth/status` (falling back to `/auth/session` on an older API), and
  an end-to-end test fails on any console error or failed request on the
  landing and sign-in pages.
- Subtitle cues could overlap where two windows met (a cue starting before
  the previous one ended; players then show both lines or drop one). Merged
  segments never overlap now, which a property test checks on random
  inputs.
- The orthographic polish dropped the punctuation after a suffix or a
  repaired imperative written apart: `کتاب ها؟` became `کتاب‌ها` and
  `بی پوش،` became `بپوش`, losing the question mark and the comma, and
  `کشور (های)` became `کشورهای`. Punctuation now stays, and nothing is
  glued across it (`کتاب، ها`).
- **Times in the dashboard were 3½ hours early for readers in Iran** (and
  off by their own offset everywhere else). On SQLite the API returned
  stored UTC timestamps without an offset, which browsers read as local
  time; near midnight the date was wrong too. Every timestamp now leaves the
  API with its UTC offset (job, archive, quota and plan responses, the data
  export and webhook payloads), and the dashboard reads an offset-less
  timestamp from an older API as UTC. An end-to-end test runs in the
  Asia/Tehran time zone. API responses use `Z`, as PostgreSQL deployments
  already did; Python 3.10 clients parsing them with `datetime.fromisoformat`
  should replace a trailing `Z` with `+00:00` first.
- The upload form offered an "Automatic summary" option (checked by
  default) on servers that cannot summarize, so it silently did nothing.
  `GET /quota` now reports `summary_available` and the option appears only
  where summaries work, with a note that the text is sent to the language
  model the operator configured. The landing page no longer promises a
  summary with every transcript, nor marks interviews and podcasts as
  "coming soon": long recordings are supported.
- Recording lengths are shown to the second (`1:46`, not "2 minutes") in
  the archive and on the transcript page, and usage minutes on the account
  and upload pages with one decimal instead of two.

### Tests

- `E2E_API_PORT` / `E2E_WEB_PORT` move the end-to-end servers off their
  default ports (8765, 3100) when those are taken.

## [1.13.0] - 2026-12-10

A Persian speech engine by default, chosen by a benchmark that no longer
counts punctuation as a word error and no longer trusts a model on
sentences it trained on. No database migration; the default engine is a
new ~820 MB download on the first job (see Changed).

### Changed

- **The default server engine is now a Persian fine-tune of
  `large-v3-turbo`** (ADR 0009): `givia/whisper-large-v3-turbo-persian` v5
  (CC-BY-4.0), converted to CTranslate2 int8 by this project and published
  as `Abol0pati/whisper-large-v3-turbo-persian-ct2`, pinned to commit
  `88ba02d3`. On the 14 benchmark clips held out from its training data it
  measured **22.0% WER against 37.0%** for `large-v3-turbo` (paired −15.0
  points, 95 % CI −25.6 to −5.9) at the same size and speed, with
  sentence-level timestamps and its own punctuation. The download shrinks
  from about 1.6 GB to 820 MB. **Upgrading:** a deployment that sets
  `WHISPER_MODEL_SIZE` keeps its engine; one that relied on the default
  downloads the new model on its first job. English-first deployments
  should set `WHISPER_MODEL_SIZE=large-v3-turbo`. The weekly benchmark gate
  now decodes the pinned engine too.
- **Benchmark scoring v3: punctuation is no longer a word error.** Up to v2
  `هست؟` against a reference `هست` counted as a substituted word: 13 of
  turbo's 96 word edits on the 37-clip session were punctuation only, a
  model that punctuates was penalised wherever the crowd-sourced reference
  did not, and the server numbers could not be set beside the browser
  benchmark, which already ignored punctuation. `benchmarks/scoring.py`
  now owns normalization and edit counts for every benchmark tool (no
  jiwer dependency; the tests replay the jiwer counts of every stored
  session). Re-scored exactly from the stored transcripts with the new
  `rescore.py`: small 66.9% → 65.0%, medium 49.8% → 44.9%,
  large-v3-turbo 36.5% → **31.6%** WER (CER 10.3% → 8.8%); the
  regression baseline follows, and sessions keep the old figure as
  `wer_with_punctuation`.

### Added

- **Training-overlap audit** (`benchmarks/overlap.py`, reports in
  `benchmarks/results/overlap/`): which fixture sentences a training
  corpus contains, read from its text column only. Sokhan's own training
  mirror holds none of them; another public split of Common Voice 26.0
  holds 23 of the 37 in train/validation, so a model trained on it is
  scored on the 14 held-out clips only (`stats.py --overlap --trained-on`).
- **Persian fine-tunes, measured honestly.** On the 14 held-out clips a
  CTranslate2 int8 conversion of `givia/whisper-large-v3-turbo-persian`
  (v5) measured **22.0% WER against 37.0%** for `large-v3-turbo`, a paired
  −15.0 points (95 % CI −25.6 to −5.9) at the same size and speed. Its
  9.9% on all 37 clips is not quoted as a result: on the 23 sentences it
  trained on it scores 2.5%. The browser demo's Persian model scores 27.7%
  against 81.2% for multilingual small on the held-out clips.
- `training/convert_ct2.py`: a pinned, repeatable conversion of a
  transformers Whisper checkpoint to CTranslate2, with `conversion.json`
  (source commit, SHA-256 of every input and output file, library
  versions) and an optional model card; two conversions of the same
  checkpoint produced byte-identical weights, on Windows and in CI on
  Linux; JSON outputs are written with LF so every file matches. The
  conversion toolchain is hash-locked in `training/requirements-convert.txt`.
- **Pinned model weights.** `WHISPER_MODEL_REVISION` fixes the Hub commit
  the worker loads (the default engine is pinned in code), and the manual
  *Publish engine* workflow converts a pinned checkpoint and publishes it
  with its model card and `conversion.json`.
- Benchmark runs accept `org/name@<commit>` to pin third-party weights,
  record the commit each run loaded, and save the session after every
  model so a crash in a slow model keeps the finished runs.
- A Persian listening gallery for the live browser benchmark: play all 37 public clips,
  compare both recorded transcripts with the reference, filter for errors or counterexamples,
  and share a link to a specific recording. It can also be built for an offline presentation.

### Fixed

- The benchmark README stated a +1.0-point tolerance for the weekly
  regression gate; the workflow has always allowed +2.0.
- The browser demo no longer offers to copy or download its “no text detected”
  message as a transcript. SRT timestamps now carry rounded milliseconds into
  the next second, minute or hour instead of emitting an invalid `,1000` field.
- A phrase spoken in the one-second overlap between two 30-second windows
  could appear twice in the transcript. The duplicate check was anchored on
  the end of the previous segment, which Whisper can place a few hundredths
  of a second past its window, so a re-heard phrase starting exactly at the
  boundary slipped through. It is now anchored on the chunk boundary;
  reproduced on a 94-second recording with two different engines.

## [1.12.1] - 2026-12-08

A public API reference with the full error contract, and releases that
verify themselves. No code path of the service changes behaviour.

### Added

- **API reference** at https://abolfazlrwm.github.io/sokhan/api.html,
  generated from the application on every site deploy, so it cannot drift
  from the code.
- **Documented errors.** Every endpoint declares the errors it can return
  (401, 402, 403, 404, 409, 410, 413, 429, 503) with one shared error
  body; `/readyz` documents its readiness body for 200 and 503. A contract
  test fails when a signed-in endpoint forgets its 401 or a cookie-capable
  write its CSRF 403.
- **Self-verifying releases.** The release workflow downloads its own
  assets and verifies the checksum and the Sigstore provenance against
  this repository and workflow; a new *Verify release* workflow repeats the
  check for any tag on demand (1.12.0: verified). The provenance is also
  published as `sokhan-<tag>-source.intoto.jsonl`.

## [1.12.0] - 2026-12-08

Account self-service and release verification. No database migration.

### Added

- **Change password** (`POST /auth/password`, account page, English and
  Persian). The current password is confirmed; the new one must have 8+
  characters and differ from it. The API token is rotated, so every other
  browser, script and copied connect code is signed out, while the browser
  that made the change stays signed in. Telegram accounts, which have no
  password, get a clear 409.
- **Verifiable releases.** Each GitHub release attaches the tagged source
  (`sokhan-<tag>-source.tar.gz`), its SHA-256 and a Sigstore-signed SLSA
  build-provenance bundle; `gh attestation verify` checks it (SECURITY.md).
- README badges for the live OpenSSF Scorecard score, the tested Python
  versions and the measured WER.

### Security

- Account deletion checked the password without any limit, so a stolen
  session cookie was an unlimited oracle for guessing the account
  password. Deletion and the password change now share a throttled
  re-check (the login limits per account; 429 with `Retry-After`; 403 for
  a wrong password so the dashboard does not sign the user out).
- `main` is protected by a repository ruleset (pull request, the ten
  required checks on an up-to-date branch, resolved conversations, no
  force-push or deletion) alongside the classic protection.

### Tests

- E2E: changing the password end to end; the suite runs on one worker,
  because parallel workers sharing the E2E API's SQLite file produced a
  flaky upload error locally.

## [1.11.2] - 2026-12-08

A 3× larger, listening-verified benchmark fixture, plus two fixes found by
testing every sign-in flow and both public sites in a real browser. No
database migration and no API change.

### Fixed

- **Sign-in lockout explained.** After `LOGIN_MAX_FAILURES` wrong
  passwords the dashboard said only "Something went wrong. Please try
  again.", inviting more attempts. It now says sign-in is paused for the
  account's protection and for about how many minutes (from the API's
  `Retry-After`), in English and Persian. The API exposes `Retry-After`
  through CORS for dashboards on another origin.
- **Demo console errors.** The browser demo probed the not-yet-published
  fine-tuned web model by requesting a file on a missing repo, so every
  visitor's console showed two 401 errors. It now asks the Hub's model
  index (always 200) and matches the exact id; the live Space loads with
  an empty console.

### Tests

- `e2e/auth.spec.ts`: wrong password, sign-in, reload, sign-out and the
  guarded archive; a connect code pasted with spaces in upper case; the
  lockout message. `tests/test_cors.py`: allowed and unknown origins,
  exposed headers.

### Changed

- **Benchmark fixture 12 → 37 clips** (issue #29): 25 clips from the
  Common Voice mirror's held-out `test` split, each reference verified by
  listening, measured with the v3 protocol (session archived,
  `baseline.json` regenerated for the weekly gate). small 66.9%, medium
  49.8%, large-v3-turbo **36.5%** WER (95% CI 30.3–43.2, half as wide as on
  12 clips). The default-engine choice is now backed by a significant
  paired difference: medium → turbo −13.3 points (95% CI −19.5 to −7.0),
  inconclusive on 12 clips. The project site and docs show the new table
  instead of the outdated v2-era numbers.

## [1.11.1] - 2026-12-07

Continuous fuzzing of every parser of untrusted input, and the first bug it
found. No database migration and no API change.

### Added

- **Fuzzing** (`backend/fuzz/`, `.github/workflows/fuzz.yml`): Atheris
  targets with real contracts for upload names and download headers, list
  cursors, SRT/WebVTT/JSON and DOCX exports, Persian text post-processing,
  and webhook signatures/callback URLs. Two minutes per target on pull
  requests touching that code, ten minutes weekly; seeds and fuzzer finds
  are replayed by the regular test suite on every platform.
- `benchmarks/benchmark_wer.py --manifest`: measure a private evaluation
  set (issue #61) with the fixture protocol; its results stay next to the
  manifest, outside the repository, and `--archive` is refused for it.

### Fixed

- Upload names were not always NFC: an unsafe character (bidi control,
  lone surrogate) between a letter and its combining mark was removed
  after normalization, leaving e.g. `e` + U+0301 instead of `é`, so the
  stored name changed when cleaned again. Found by the new fuzzer from an
  empty corpus in about 12 seconds; the existing Hypothesis property had
  not hit it.

## [1.11.0] - 2026-12-07

Closes the last open recovery gap of the job pipeline and moves the
dashboard to Next.js 16. Includes migration `0009` (additive, applied
automatically with `AUTO_MIGRATE=true`); no API change.

### Added

- **Periodic orphan sweep** (ADR 0006): every Celery worker republishes,
  each `JOB_SWEEP_INTERVAL_SECONDS` (default 300, `0` disables), jobs that
  are still queued, or processing with a stale heartbeat, and were last
  handed to the broker more than `JOB_STALE_SECONDS` ago. A message the
  broker accepted and then lost is recovered without restarting a worker.
  The publication timestamp is moved by compare-and-set before publishing,
  so several workers publish such a job once and a long backlog is not
  republished every period; a failed publish restores it for the next pass.

### Changed

- **Dashboard on Next.js 16** (16.5.1, from 15.5.29). `src/middleware.ts`
  is now `src/proxy.ts` and the proxied-upload cap is set through
  `experimental.proxyClientMaxBodySize`; the over-10-MB upload E2E test
  passes through it. Builds use Turbopack. Measured on the same machine
  and code: `next build` 41.8 s → 11.8 s, total client JavaScript
  969 → 677 KB (303 → 212 KB gzip), standalone server 58.2 → 25.3 MB
  (the web image). First-load JavaScript of a dashboard page grows from
  about 130 to 159 KB gzip for modern browsers (Next.js's bundled React DOM
  +17 KB, router +12 KB); a webpack build of Next.js 16 measures the same,
  so the cost is the framework runtime, not the bundler.
- ESLint uses the native flat configs of eslint-config-next 16 (the
  `@eslint/eslintrc` compatibility bridge is gone). Its React Compiler
  rules found one real issue: the theme toggle set state inside an effect;
  it now reads the `<html>` class through `useSyncExternalStore`, covered
  by a new E2E test (system theme followed live until the user chooses,
  choice survives a reload). ESLint stays on 9: the plugins
  eslint-config-next bundles do not support ESLint 10 yet.

### Fixed

- `sokhan_queue_oldest_job_age_seconds` measured queue age from the job's
  creation, so retrying a week-old failed job reported a queue stuck for a
  week and fired the documented `> 900` alert. It now counts from when the
  job was queued or retried.

### Database

- Migration `0009` adds the nullable `jobs.queued_at` and
  `jobs.published_at` columns (additive; rows from before it fall back to
  `created_at`; the downgrade drops only these operational timestamps).

## [1.10.1] - 2026-12-07

Security maintenance from triaging every open code-scanning alert (127:
97 Trivy image findings, 6 CodeQL, 24 OpenSSF Scorecard). No database
migration and no API change.

### Security

- **Dashboard image:** the runtime stage no longer contains npm, npx,
  corepack or yarn. Only `node server.js` runs there, but npm's bundled
  dependencies accounted for all 49 Trivy findings on the image (one
  critical, in cross-spawn).
- **API/worker image:** Debian security updates are applied on top of the
  pinned base (OpenSSL 3.5.9 → 3.5.10, fixing 13 CVEs including two high;
  zstd; shadow), and pip is removed after the hash-verified install.
- **Self-hosted Gradio demo:** every request writes its subtitles to a
  file of its own (one shared path let concurrent visitors download each
  other's subtitles), and only audio inside Gradio's upload directory is
  opened.
- **CI:** workflows default to read-only tokens with write scopes only on
  the jobs that need them; every install in a job that holds a secret or
  tests the shipped dependency set is pinned by hash
  (`backend/requirements-test.txt`, `deploy/requirements-sync.txt`,
  `make lock`); `SECURITY.md` documents the pinning policy, supported
  versions and the private reporting link.
- The fixture tooling requires pyarrow 23.0.1, the first release without
  known advisories.

### Fixed

- A connect code pasted with a stray space or line break (common when
  copying from Telegram), or in upper case, is accepted; malformed codes
  are refused before any database work and never reach the cookie.

## [1.10.0] - 2026-12-07

A second review round: a quota hole closed, personal data kept out of
caches, the whole archive reachable again, a calmer Telegram bot and
reproducible images. No database migration; the new setting has a safe
default.

### Fixed

- **Concurrent inline transcriptions could overrun the monthly allowance.**
  `POST /v1/audio/transcriptions` recorded usage only after finishing, so
  requests running at the same time all passed the same check (with a
  1-minute allowance two concurrent 50-second requests both succeeded). The
  duration is now charged before the run, under the account lock, and
  refunded if the transcription fails.
- **Telegram bot:** a user who blocked the bot is no longer retried every
  5 s for six hours; flood control (`retry_after`) pauses that chat; a
  transcript cut off halfway resumes after the last delivered chunk instead
  of repeating it; transcripts longer than three messages arrive as one
  `.txt` file instead of a burst of messages.

### Added

- **The whole archive is reachable.** `GET /jobs` pages newest-first with an
  opaque keyset cursor (`before`, `next_cursor`), stable while new jobs
  arrive; the dashboard loads 30 at a time with "Show older transcriptions"
  (it used to stop at the newest 100), and the MCP server gains
  `list_transcripts`.
- `INLINE_MAX_CONCURRENCY` (default 2): inline transcriptions share the
  API's request threads, so past this many the endpoint answers 429 with
  `Retry-After` instead of starving every other route.

### Security

- Every API response, errors included, carries `Cache-Control: no-store`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and
  framing protection: sign-in tokens, transcripts and account exports are
  no longer cacheable by browsers or proxies.
- The API/worker image installs a hash-pinned dependency lock
  (`backend/requirements.txt`, `make lock`) and fails its build on
  `pip check`; CI's PostgreSQL and E2E jobs test exactly that set.
  `pip-audit` finds no known vulnerabilities in it.

## [1.9.1] - 2026-12-07

Patch release from a full-stack review. Each fix below ships with a
regression test that reproduces the defect. No database migration, no model
or decoding change. If you raised `MAX_UPLOAD_MB`, rebuild the web image
(prebuilt images use the default 200).

### Fixed

- **Dashboard uploads over 10 MB hung.** The dashboard's `/api` proxy
  (Next.js) cut request bodies off at 10 MB by default, so larger recordings
  never fully reached the API. It now accepts the API's own limit,
  `MAX_UPLOAD_MB` plus 1 MB, which is also a web build argument (compose
  passes it). A new end-to-end test uploads 13 MB through the dashboard.
- **A broker outage no longer strands uploads.** With Redis unreachable the
  API undoes the upload (row and stored audio) and answers `503` with
  `Retry-After`, instead of a 500 and a queued job that kept counting
  against the monthly allowance until a worker restarted. A retry that
  cannot be queued returns to `failed`.
- **Upload names are cleaned and bounded.** Path components, control
  characters and bidi overrides are removed and names are capped at 255
  characters; PostgreSQL used to reject longer names with a 500 after the
  audio was stored. Download headers always carry a valid ASCII fallback
  plus the UTF-8 name.
- **DOCX:** control characters no longer fail the export, and Persian
  transcripts are right-to-left documents.
- **Subtitles:** a blank line inside recognized text no longer splits an
  SRT/WebVTT cue; the merged timeline is ordered after clamping.
- **Summaries:** a failing summary step (including an `LLM_API_BASE` httpx
  cannot parse) no longer discards a finished transcript.
- **Sign-up races** answer 409 (web) or resume the account (Telegram bot)
  instead of a 500. Addresses under the bot's reserved domain can no longer
  be registered.

### Security

- Secrets in headers and cookies (CSRF token, admin key, bot secret, metrics
  token, device cookie) are compared as bytes: non-ASCII input is a 403/401,
  not a 500.
- JSON text with unpaired surrogates is a 422 instead of a 500, and
  validation errors no longer echo the submitted values (a malformed sign-in
  body used to come back with its password).
- The Telegram bot's token store is created owner-only (0600) and fsynced;
  an unreadable store is moved aside instead of crash-looping the bot.

### Performance

- Job lists and search no longer load transcripts: `GET /jobs` over 100
  one-hour transcripts went from a 202 ms to a 34 ms median on the same
  machine (`benchmarks/api_list_latency.py`).
- The account export runs a constant number of queries (was 3 + one per job).
- Uploads no longer hold the account row lock or a database connection while
  the file is copied, probed or decoded.

### Changed

- The upload page explains rejected uploads (file too large, unreadable
  audio, service temporarily unavailable) instead of a generic error.
- Web dependencies: lucide-react 1.88, next-intl 4.16.3, @types/node and
  @types/react (supersedes #53, whose lockfile npm 10 rejected).

### Developer experience

- Property-based tests (Hypothesis) for file names, download headers,
  subtitle structure, search normalization and the merge timeline; they
  found the subtitle and timeline defects above.
- `scripts/check_versions.py` keeps the eight version declarations and the
  release tag in sync, in CI and in the release workflow.
- Mermaid architecture and job-lifecycle diagrams, a STRIDE
  [threat model](docs/threat-model.md) and ADRs 0005–0008.

## [1.9.0] - 2026-12-07

### Transcript review — self-hosted service

- Correct the wording of an individual segment in the English or Persian
  dashboard without re-uploading audio or transcribing again. Copy, search
  and all five download formats use the corrected text. Timestamps and
  speaker labels stay unchanged. **Restore model text** undoes an edit.
- `PATCH /jobs/{job_id}/segments/{position}` accepts `expected_revision`
  and the new `text` (explicit `null` to restore). If another editor saved
  first, the dashboard keeps the draft for comparison instead of silently
  overwriting the other edit. Only completed jobs belonging to the caller
  can be changed.
- An old summary is hidden, not destroyed, during review; restoring every
  original cue restores it. Model confidence is not presented as a score
  for human words. Private account exports retain original text/summary:
  corrections are **not redactions**.
- Migration `0008` is additive. Existing jobs start at transcript revision
  zero with no corrections. Back up before upgrading; no ASR model weights
  or browser-demo decoding defaults changed in this release.

### Contributor and repository updates

- PostgreSQL tests run in disposable databases rather than resetting the
  schema at a configured URL. The contributor guides document the dedicated
  control DB and `CREATEDB` requirement.
- Both READMEs now lead with a playable Persian sample, its real CPU output,
  and separate paths for the browser demo and self-hosting.

## [1.8.0] - 2026-12-07

### Persian transcription

- On CPU, short Persian voice messages now decode for words first, without
  requiring Whisper to emit timestamps. The same pinned weights are used.
  Phrase timing remains available when requested before the run; long
  recordings retain the timed windowing path. Digital silence and DC-only
  input are not treated as speech. A text-first subtitle spans the clip;
  it is not presented as word alignment.
- On the 12 development clips the previous Persian decoder had 33 word
  errors in 81 words, versus 22 with text-first decoding. On a second set of
  16 short Common Voice test clips, selected before comparing decoders, the
  figures were 231 vs 22 in 115 words. Two repetitive old outputs dominate
  that second total; excluding those two examples the comparison is 36 vs
  17 in 98 words. These are fixture measurements, not general accuracy claims.
  See the [paired observations](benchmarks/results/persian-short-message-ab.json).
- The browser demo now defaults to a pinned Persian-tuned base model on CPU;
  manual selections are preserved. It recovers text for a short clip when
  timestamp decoding returns nothing, and labels whole-clip subtitle cues.
  See the [browser measurements](benchmarks/results/browser-fa-cpu-comparison.json).
- Stereo recordings with opposite-polarity channels no longer cancel out
  during browser downmix. The backend retains new words after an exact
  repeated phrase at the seam between overlapping chunks.

## [1.7.0] - 2026-12-07

Platform release: every remaining item of the audit register is closed,
operators get observability and privacy controls, and the accuracy numbers
are now measured the standard way with honest uncertainty. Upgrades stay
automatic (migration 0007 runs at startup); back up first, as always.

### Changed — accuracy numbers (please read)

- **WER is now a per-utterance corpus rate.** Earlier releases aligned the
  concatenated transcripts of all clips, which let the aligner match words
  across clip boundaries and understated WER by 1.2–2.5 points. Recomputed
  exactly from the stored per-clip results: `large-v3-turbo` 40.0% (was
  quoted as 37.5%), `medium` 50.0% (48.8%), `small` 72.5% (70.0%), the LoRA
  fine-tune 68.8% (66.2%). No model changed — only the arithmetic.
- **Every number carries a 95 % bootstrap interval**
  (`benchmarks/stats.py`). On the 12-clip fixture `small` → `medium` and
  `small` → turbo are real improvements, while turbo vs `medium` and the
  fine-tune vs `small` are *not* separable; the docs say so instead of
  claiming a winner. Result files record the fixture hash, package versions
  and commit.

### Added

- **Observability:** `X-Request-ID` on every response and log line,
  `LOG_FORMAT=json`, `ACCESS_LOG`, and an opt-in Prometheus endpoint
  (`METRICS_ENABLED`, `METRICS_TOKEN`) with HTTP latency by route template,
  jobs by status, queue age, transcribed audio and accounts — job series are
  read from the database, so they are correct across all workers.
- **Privacy controls:** `AUDIO_RETENTION_DAYS` deletes recordings of finished
  jobs (transcripts stay); `GET /account/export` returns all of a user's data
  as JSON; `DELETE /account` erases the account, jobs, usage and recordings
  (password re-entry for web accounts). The dashboard gains an **Account**
  page for both, and explains when a purged job cannot be retried.
- **`sokhan` operator CLI:** `migrate`, `stats`, `purge-audio [--dry-run]`,
  `recover-jobs`.
- **Playwright E2E** in CI: sign-up → upload → live progress → transcript →
  SRT → archive → export → account deletion in a real browser.
- **Training smoke test** in CI (`training.yml`, PRs touching `training/`
  and weekly): the full fine-tuning chain on CPU, including the CTranslate2
  export faster-whisper serves.
- `docs/deployment.md`, `docs/troubleshooting.md`, a `Makefile`.

### Fixed

- Training data could leak Common Voice's official test/dev clips, speakers
  and sentences into the manifest; the in-loop eval shared speakers with
  training and nothing was seeded. The preparer now holds out the official
  splits, caps duplicate sentences (`--max-per-sentence`), and training holds
  out whole speakers in a seeded order (`--seed`). Training requirements get
  upper bounds at the next major.
- `sokhan stats`/the metrics collector, the smoke test's converter skip, and
  a Postgres test-isolation deadlock (see `docs/AUDIT.md`, phase 2).

### Security and supply chain

- Base images (python, node, postgres, redis) are pinned by digest — verified
  against Docker Hub in CI and refreshed by Dependabot; published images are
  scanned with Trivy (SARIF in code scanning); the web image is built on
  every PR; Dependabot watches `mcp-server/`.


## [1.6.0] - 2026-12-06

Engineering-audit release: every Critical and High finding of the audit
register (`docs/AUDIT.md`) is fixed, plus a new MCP server. Upgrades are
automatic — the API migrates the database on startup — but back up the
`postgres-data` volume first, as before any upgrade.

### Security

- **Uploads are streamed to disk** in 1 MiB blocks under `MAX_UPLOAD_MB`
  instead of being read into memory whole (SEC-01).
- **The monthly allowance can no longer be overrun by queueing**: queued
  and processing jobs reserve their minutes and a file must fit in what is
  left; Postgres locks the user row so concurrent uploads cannot share the
  last minutes. `/quota` and the 402 detail report `reserved_minutes`,
  `requested_minutes` and `remaining_minutes` (SEC-02).
- **Forged container durations are caught**: the worker stops decoding once
  the real length passes the plan cap / remaining allowance and fails the
  job with `file_too_long` (SEC-03).
- **Login lockout protection with device cookies**: an attacker can no
  longer lock a user out of the dashboard with wrong passwords; browsers
  that signed in before keep working (`DEVICE_COOKIE_SECRET`, or a key
  generated in `DATA_DIR`). Unknown emails cost the same scrypt time as
  real ones (SEC-08, SEC-10).
- Security headers on every dashboard page: CSP, `X-Frame-Options`,
  `nosniff`, `Referrer-Policy`, `Permissions-Policy` (SEC-05).
- Failed jobs and webhooks carry a public reason instead of raw exception
  text (SEC-09); webhooks gain a per-event `delivery_id` /
  `X-Sokhan-Delivery` header that retries keep (SEC-11).
- The OpenAI-compatible route always removes its temp file and validates
  `language` against Whisper's codes (SEC-04); `.dockerignore` files keep
  local `node_modules`, `.venv` and `.env` out of images (SEC-06); the last
  tag-referenced action is SHA-pinned (SEC-12).

### Fixed

- **Schema upgrades work** (Critical, COR-01): the API used to bootstrap
  tables with `create_all()` and never stamp Alembic, so `alembic upgrade
  head` failed on every compose install and old databases never got new
  columns. Migrations now ship inside the package and run at startup
  (`AUTO_MIGRATE`, default on); unversioned databases from ≤ 1.5 are dated,
  stamped and upgraded without touching existing rows; several API
  replicas serialise on a Postgres advisory lock.
- **Postgres archive search returned nearly everything**: a
  `similarity(...) > 0` clause matched any transcript sharing one trigram
  with the query. It now uses the `%>` word-similarity operator.
- **Jobs no longer hang in `processing` after a worker crash** (COR-04): a
  compare-and-set claim, a heartbeat, `acks_late` redelivery, recovery on
  worker/API start and an attempt cap against files that kill the worker.
- Python 3.10, advertised since 1.0, works again (COR-02).
- The OpenAI-compatible endpoint applies the same Persian polish as queued
  jobs (COR-03); `GET /jobs?limit=` is validated (COR-06).
- Telegram bot: backend calls no longer block the event loop for every chat
  (BOT-01); files over Telegram's 20 MB limit, non-audio documents and
  decode failures get Persian explanations (BOT-02); job ids are validated
  (BOT-03); the accidentally emptied client tests are restored (COR-08).

### Added

- **MCP server** (`mcp-server/`, `sokhan-mcp`): Model Context Protocol
  tools for AI agents — transcribe a local file, poll a job, fetch
  TXT/SRT/VTT/JSON, search the archive, read the quota, retry a job.
- **Retry failed jobs**: `POST /jobs/{id}/retry` and a "Try again" button
  in the dashboard re-queue a failed job on its stored audio.
- **`GET /readyz`** readiness probe (database on the current schema,
  storage, broker); compose health checks for api, worker and web.
- Search folds Arabic diacritics, Persian/Arabic-Indic digits,
  presentation forms and hamza seats (migration 0006 recomputes stored
  keys) (ASR-01).
- The upload page shows minutes held by running jobs and explains when a
  file does not fit in what is left.

### Changed

- CI tests Python 3.10–3.12, runs the backend suite on a real Postgres,
  waits for `/readyz` in the compose smoke, enforces `ruff format`, mypy on
  the bot and MCP server, ESLint, message-catalogue parity and an 82 %
  coverage floor.
- The Alembic directory moved from `backend/alembic/` to
  `backend/sokhan/migrations/`; `alembic -c /app/alembic.ini upgrade head`
  works unchanged.
- New settings: `AUTO_MIGRATE`, `JOB_STALE_SECONDS`, `JOB_MAX_ATTEMPTS`,
  `DEVICE_COOKIE_SECRET`.

### Changes since 1.5.0 that were already on main

#### Added

- **Accuracy stack v3 — the default engine is now `large-v3-turbo`.**
  Measured on the same 12-clip Common Voice fa fixture, CPU int8,
  beam 5, `fa_polish` (all reproducible via
  `benchmarks/benchmark_wer.py`; final numbers after the decode-stack
  re-measurement below): **WER 37.5% / CER 9.9%** vs 48.8% / 15.4% for
  `medium` and 70.0% / 25.0% for `small` — a −11.3-point jump
  over the previous default at ~1.2x its decode time on the same 2-core
  box (~0.72x vs 0.9x realtime, same memory class). Speed profiles stay
  documented:
  `WHISPER_MODEL_SIZE=medium` (balanced) and `small` (fast).
- `WHISPER_HOTWORDS`: an optional decoder hotword list (faster-whisper
  `hotwords`) for names, brands and jargon the acoustic model keeps
  mangling; wired through config, compose and `.env.example`.
- **The LoRA fine-tune is now the measured-best small-class engine under
  the v3 stack.** Re-benchmarked on the same 12-clip fixture with the
  product decode stack: `Abol0pati/whisper-small-fa-sokhan` measures
  **WER 66.2% / CER 22.9%** (79.3% / 24.9% under the v1 harness) —
  **3.8 WER points better than untuned `small`**, which updates the
  v1-era conclusion that bigger engines, not the fine-tune, carry the
  accuracy for small-class deployments. For RAM-tight boxes,
  `WHISPER_MODEL_SIZE=Abol0pati/whisper-small-fa-sokhan` is now the
  documented pick — faster-whisper loads the Hub id directly, so it is a
  config change, not a code change. The v2-era numbers that were still
  quoted in the README accuracy bullets, `config.py`, the Space README,
  the Gradio app docstrings and the model card are all refreshed to the
  v3 measurements; the per-clip session is archived under
  `benchmarks/results/archive/`.
- **The browser demo's greedy decode is verified, not accidental.** A
  beam sweep on the fixture (beam 1/2/5, same `small` model and
  protocol) measures WER 70.0% / 71.2% / 70.0% — beam search moves
  nothing on the small class and costs ~10–15% wall time, so the demo
  keeps greedy decode. Documented in `benchmarks/README.md` with the
  reproduction command (`benchmarks/tune_decode.py --models small
  --beams 1 5`).
- **The browser demo offers the same turbo engine as an opt-in**
  (`onnx-community/whisper-large-v3-turbo`, fp16 encoder + q4 decoder,
  ~1.5 GB download, WebGPU-only with an fp32-encoder fallback and an
  honest message when a browser cannot run it). The live progress bar,
  cancel and caps all work unchanged; the honesty note names turbo as
  the most accurate choice.
- **The demo now picks the best-measured engine per device.** WebGPU
  browsers default to `large-v3-turbo` (37.5% WER server-measured vs
  70.0% for `small`) instead of making visitors opt in; small stays the
  default on WASM-only browsers, the visitor's explicit pick is
  remembered in `localStorage`, and a stored turbo pick only restores on
  a browser that still supports WebGPU (with a hint explaining why).
  Both this behavior and the sample WER below are pinned by
  `space/check_demo_ui.js` — a dependency-free node harness that stubs
  the DOM/Worker and asserts the WER helpers plus all five auto-pick
  branches (`node space/check_demo_ui.js`).
- **The demo's model picker carries the fine-tuned ONNX build**
  (`Abol0pati/whisper-small-fa-sokhan-web`, int8, ~250 MB on WASM;
  WebGPU pairs the fp32 encoder with a q8 decoder because the export
  ships no q4 files). It goes live the moment the notebook's cell-11
  upload publishes the repo on the Hub; `space/check_demo_ui.js` now
  pins the option, the load profile and the restore behavior.
- **Per-run accuracy on the bundled sample.** After the sample clip is
  transcribed, the demo computes its word error rate against the
  human-verified reference client-side (same polish normalization
  philosophy as the benchmark, punctuation-insensitive) and shows it
  under the reference — an honest number instead of a vibe. This also
  fixes the reference box being invisible: the shared processing start
  hid `#ref` and nothing restored it, so the human transcript never
  came back after a sample run.

- **Live progress in the Telegram bot.** The receipt message for a sent
  voice file now carries the job id and a live bar that the notifier edits
  in place while the job runs (`▓▓▓░░░░░░░ ۳۰٪`, Persian numerals and the
  Persian status label), replacing the old "track it yourself with /track"
  step. Edits are only sent when the percent or the status actually moved,
  so a queued job never spams Telegram. When the job completes the bar is
  deleted and the transcript — or the failure notice — lands in its place;
  watches recorded by older bot versions (without a message id) still get
  their completion push, just without the live bar. `/track` now renders
  the same bar instead of a bare percentage.
- The dashboard cookie session was verified end-to-end against the real
  deploy topology (the standalone web server proxying `/api` to the API):
  sign-in sets the `HttpOnly; SameSite=lax` cookie without `Secure` over
  plain http and with `Secure` behind `X-Forwarded-Proto: https`, cookie
  writes are refused with 403 without `X-CSRF-Token`, a real upload transcribes
  end-to-end through the proxy, logout clears the cookie and revokes the
  token (stale cookie and bearer both 401), and the bot's bearer path needs
  no CSRF token and is unchanged.

#### Changed

- **The Colab training cell is now interrupt-proof.** Cell 6 launches
  `train_whisper_lora.py` as a detached background process
  (`start_new_session=True`) writing to
  `training/runs/whisper-small-fa-lora/train.log`: pressing the stop
  button, a stray ^C, or any cell interruption no longer kills a run —
  only recycling the whole VM does. A new cell 6b is a non-blocking
  status probe (safe to re-run any time) that tails the log, reports
  eval WER so far, and says when to move to the conversion cell. The
  script gains a `--no-tqdm` flag (log dicts every 50 steps instead of
  bars, for clean log-file output), and cell 7 passes `--force` to the
  CT2 converter so an interrupted conversion can simply be re-run
  instead of failing on the leftover output folder. The launcher
  refuses duplicate runs (live-pid marker), skips relaunching an
  already-finished run, and says which cell to run when the manifest
  is missing. All seven launcher/status paths are covered by a local
  fake-process test.

- **The tiny fine-tune is re-measured under the v3 stack** (12-clip
  fixture, CPU int8): `Abol0pati/whisper-tiny-fa-sokhan` moves from
  103.7% (v1 harness) to **95.0% WER / 38.8% CER** — the VAD + drift
  guard narrow most of the v1 gap and put its CER below untuned tiny
  (42.7%), but untuned `tiny` still wins on WER (93.8%), so the honest
  tiny-class conclusion stands and the card now says so with both
  sessions (`training/model_card_tiny.md`; both rows added to the
  benchmarks table, sessions archived under `benchmarks/results/archive/`).
- **The notebook's browser-upgrade path is now one cell, not a wish.**
  Cell 11 of `training/finetune_fa_colab.ipynb` publishes the merged
  weights AND runs `training/export_web_onnx.py --merged --push` in the
  same run, producing the `-web` ONNX repo transformers.js loads — the
  fine-tuned browser demo is one free-GPU session away. The export
  script itself gained a `--merged` input and fail-fast adapter
  validation: the previously-documented default adapter (the published
  fine-tune repo) is a CTranslate2 build no ONNX export can read, and
  the script now says exactly that — plus where a real adapter lives —
  instead of dying inside peft.
- **Fixture extension for issue #29 got its accelerator:**
  `benchmarks/extend_fixture.py` samples held-out-split candidates from
  the CC-0 Common Voice mirror (duration/word band, dedupe against the
  verified references), runs each through two independent engines under
  the v3 protocol and records the agreement WER in
  `benchmarks/data/candidates/candidates.csv` — everything except the
  listening step, which stays human by design. Documented in
  `benchmarks/README.md`; `pyarrow` + `soundfile` join
  `benchmarks/requirements.txt`.

- **Decode stack re-measured and hardened — every engine got more accurate
  for free** (same 12-clip Common Voice fa fixture, CPU int8, beam 5,
  `fa_polish` on both sides; regenerated via `benchmarks/benchmark_wer.py`):
  `large-v3-turbo` 43.8% → **37.5% WER** (CER 15.9% → 9.9%), `medium`
  56.2% → 48.8%, `small` 75.0% → 70.0%, and the new default decode is also
  the fastest so far (84.5 s vs 93.9 s for the same 61.1 s of audio).
  Three changes, each measured:
  - **The orthography initial prompt is no longer sent by default** — it
    helped `small` under the v2 stack but measurably *hurt* `large-v3-turbo`
    (+3.8 WER points) and `medium`. `WHISPER_INITIAL_PROMPT` stays available
    and is still worth setting for `small`/`medium` or as a domain lexicon.
  - **New language-drift guard in the engine.** Whisper occasionally
    ignores a forced language on short or noise-heavy clips and decodes an
    unrelated language (a fixture clip came back as *Icelandic*). A decode
    whose letters mostly fall outside the target language's script
    (`fa`/`ar`/`ur`/`ps`) is retried once deterministically (temperature 0,
    VAD forced on) and the result closer to the target script wins —
    measured on the drift clip: WER 100% → 40%. Languages without a script
    entry are never guarded, so `en` and friends behave exactly as before.
  - **`WHISPER_VAD_FILTER` (default `true`)** — the previously hardcoded
    VAD step is now an operator knob; documented that clean studio audio
    can gain a fraction of accuracy by turning it off, while real uploads
    keep it to avoid silence hallucinations.
- A decode sweep (beam 3/8, `best_of`+`patience`, fixed temperature,
  `condition_on_previous_text`) moved nothing on the fixture — beam 5 and
  the default temperature fallback schedule stay. `large-v3` needs
  >3.4 GB RAM just to load, which rules it out for small VPS boxes; the
  turbo default keeps the same memory class as `medium` (`WHISPER_MODEL_SIZE=large-v3`
  remains the one-variable switch on GPU hosts).

## [1.5.0] - 2026-11-27

### Security

- **`POST /auth/telegram` could be used to take over any Telegram user's
  account.** It minted a fresh API token for whatever `telegram_id` the
  caller sent, with no proof the caller was the bot. It now requires the
  `X-Bot-Secret` header to match the new `BOT_API_SECRET` (constant-time
  compare; 403 on mismatch, 503 while unset). **Breaking for deployments
  with the bot:** set the same `BOT_API_SECRET` on the API and the bot; the
  bot refuses to start without it.
- Request bodies above `MAX_UPLOAD_MB` (plus 1 MiB multipart allowance) are
  now refused with 413 by a middleware, up front from `Content-Length` or
  mid-stream for chunked uploads. Before, the size check ran only after the
  whole body had been spooled to disk and read into memory, so one
  multi-gigabyte upload could exhaust the API container's disk or RAM.
- Webhook `callback_url`s can no longer target internal addresses. Any
  user could point the worker at loopback, private, link-local (cloud
  metadata) or LAN hosts. Literal private hosts are now rejected at upload
  (422), every resolved address is checked again at connect time (defeating
  DNS rebinding), redirects are not followed and proxy env vars are ignored.
  **Breaking for receivers on private addresses:** set
  `WEBHOOK_ALLOW_PRIVATE_TARGETS=true` on trusted single-tenant installs.
- `POST /auth/login` is throttled: after `LOGIN_MAX_FAILURES` (10) failures
  per client address and email within `LOGIN_FAILURE_WINDOW_SECONDS` (900)
  it answers 429 with `Retry-After`; a successful login clears the count.

### Fixed

- Compose: the Whisper model cache now lives on the `sokhan-data` volume
  (`HF_HOME=/data/huggingface`). Previously it sat in the container's own
  filesystem, so every recreate (`down`/`up`, `--build`, a new image)
  re-downloaded the weights — and transcription failed outright where the
  Hugging Face Hub is unreachable.
- Compose: the postgres healthcheck probes the configured `POSTGRES_USER` and
  `POSTGRES_DB` instead of a hardcoded `sokhan`.
- Quickstart (both READMEs) and `.env.example` now say to copy the env file to
  `deploy/.env`; the missing-password error names that path too. Copying it to
  the repo root left `POSTGRES_PASSWORD` unset for compose.

- An upload the API cannot store (unwritable `DATA_DIR`, full disk,
  read-only volume) now answers **503** with a short message on `POST /jobs`
  and `POST /v1/audio/transcriptions`, instead of a 500 with a traceback in
  the log. The real `OSError` is logged server-side, a partially written
  file is removed, and the API logs an error at startup when `DATA_DIR`
  is not writable.
- The punctuation post-pass no longer splits numbers written with a
  thousands separator: `1,000` stayed `1، 000` (Persian comma plus a
  space). A comma between digits followed by exactly three digits is now
  kept as is; a comma in a list of numbers (`4090,4080`) still becomes `،`.
  The edge cases from #30 (slash dates, Latin digits in Persian sentences,
  abbreviations, ellipses, repeated marks) are pinned by tests.
- Job progress now moves while a chunk is being transcribed, not only
  between 30-second chunks. A clip shorter than 30 s is a single chunk, so
  its progress sat at 0% for the whole job and then jumped to 100%. The
  Whisper engine reports how far into the chunk it is as each segment is
  decoded; the worker saves that at most once a second.
- The archive page refreshes itself while any job is queued or processing;
  its progress bars never moved before. A job with no progress reported yet
  shows a moving bar and "Getting ready" instead of an empty, stuck-looking
  bar at 0%, and the job page shows the percentage with the right sign in
  English.
- The Telegram bot recovers when the API revokes the token it cached for a
  chat (a newer sign-in or a logout of the same account). Every request
  used to fail from then on; the bot now drops the token, re-registers
  once and retries, and `/start` only shows a connect code that works.
- Sign-in through the dashboard flows (register, login, connect code) now
  also sets the token as an `HttpOnly; SameSite=lax` session cookie
  (`Secure` whenever the browser uses HTTPS), and the API accepts it in place of a bearer header. Every
  cookie-authenticated write must send the session's CSRF token in
  `X-CSRF-Token` (403 otherwise); the token is an HMAC of the session
  token, so nothing extra is stored. `GET /auth/session` returns the
  signed-in account and its CSRF token, and logout clears the cookie.
  Bearer auth (bot, API scripts, OpenAI-compatible clients) is unchanged
  and needs no CSRF token. New settings: `AUTH_COOKIE_SECURE`
  (`auto`/`true`/`false`), `AUTH_COOKIE_SAMESITE`,
  `AUTH_COOKIE_MAX_AGE_DAYS`. CORS now allows credentials for the
  configured `SOKHAN_CORS_ORIGINS` (#33).
- The dashboard no longer keeps the API token in `localStorage`, where an
  XSS could read it (CodeQL `js/clear-text-storage-of-sensitive-data`). It
  relies on the httpOnly session cookie, sends the CSRF token on writes,
  learns who is signed in from `GET /auth/session`, and wipes the token
  earlier versions left in `localStorage`. The dashboard reaches the API
  through its own `/api` path, proxied by the web server to
  `API_PROXY_TARGET`, so the cookie is first-party on localhost, 127.0.0.1,
  a LAN address or a domain alike; `NEXT_PUBLIC_API_BASE` now defaults to
  empty and is only for an API on its own host (#33).

### Added

- **Persian accuracy stack (v2)** — measured on the 12-clip Common Voice
  fa fixture, every number reproducible:
  - New `sokhan.core.fa_polish` module: orthographic-only Persian ASR
    repair (ZWNJ prefix/suffix fusion, split-imperative repair like
    "بی پوش" → "بپوش", Arabic look-alike code points, Latin→Persian
    digits, punctuation spacing). Wired into the pipeline behind
    `FA_POLISH=true` and ported verbatim to the browser demo
    (16-case parity test with the Python implementation). Measured
    −3.6 WER points; never rewords colloquial speech.
  - New default `whisper_initial_prompt`: a ZWNJ-correct Persian
    orthography prompt. whisper copies prompt script style — measured
    −1.3 WER points on `small`, −4.8 on the fine-tuned checkpoint.
  - **Default engine is now `medium`**: 56.2% WER vs 75.0% for `small`
    under the v2 harness — a −24.3-point jump at ~1.1x realtime on 2 CPU
    cores (int8, ~800 MB download). `WHISPER_MODEL_SIZE=small` remains
    the documented speed-first profile.
  - Browser demo: default model switched base → small (fixture 90.2% →
    75.0% under v2), output now passes through the same polish pass as
    the server, and the honesty note was updated.
  - `benchmarks/tune_decode.py`: the decode sweep harness the decisions
    above came from (prompt variants × beam × VAD ×
    condition_on_previous_text).
  - `training/export_web_onnx.py`: merge-LoRA → ONNX → int8 → HF Hub
    pipeline that produces a transformers.js-compatible repo of any
    Sokhan fine-tune, so the browser demo can run the project's own
    engine once the export runs on Colab.
  - `baseline.json` regenerated under the v2 harness (small 0.75 /
    fine-tuned 0.75 / medium 0.5625); the weekly benchmark workflow now
    guards `small` **and** `medium`; regression-gate test updated to the
    committed baseline.
- Dashboard dark mode: a sun/moon toggle in the header, defaulting to the OS
  preference until the user picks one (saved in localStorage, applied before
  first paint so there is no flash). Implemented by remapping the Tailwind
  palette under `html.dark` in `globals.css`, so existing pages needed no
  per-class changes.
- Brand refresh: a hero banner in both READMEs (`docs/assets/banner.png`),
  a redesigned 1280x640 social preview (`docs/assets/social-preview.png` —
  upload it once in Settings → General → Social preview) and a 512px app
  icon (`docs/assets/icon-512.png`) usable as the HF Space avatar. The
  landing site og:image was regenerated in the same style.
- Browser demo speed & UX overhaul (space/): WebGPU fast path (fp32
  encoder + q4 decoder) with automatic WASM/q8 fallback, per-window
  transcription progress with an ETA and elapsed timer, a real cancel
  button (terminates the worker; the model stays in browser cache), a
  timestamped line-by-line transcript toggle, a copy button and stage
  pills. The windowing (30 s window / 5 s overlap) now lives in the
  worker with timestamp-midpoint trimming, enabling the progress stream
  and duration caps: 30 min on WebGPU, 10 min on WASM, 60 MB per file —
  no input can wedge the demo at an eternal "processing" state anymore.
- A show/hide toggle (eye icon) on the login page's password field.

- `CONTRIBUTING.fa.md`: a Persian translation of the contribution guide,
  with a language switcher in both files like the READMEs (#31).

- `POST /auth/logout` revokes the caller's token (204). An account has a
  single active token, so it signs out every client holding it.

- The dashboard header shows the sign-in state: a **Sign in** button when
  signed out, the account email and **Sign out** when signed in. Sign out
  revokes the token on the server and works even when the API is
  unreachable. The landing page's sign-in button is hidden and the login
  page redirects to the upload page for a signed-in user.

### Changed

- **Demo hang fix**: audio was decoded inside an `AudioContext` forced to
  16 kHz; Chromium can hang forever on opus/webm (Telegram voice,
  MediaRecorder) in that configuration — the demo sat at "در حال
  آماده‌سازی صدا" indefinitely. Decoding now happens at the context's
  natural rate and is resampled offline to 16 kHz, with a 45 s decode
  watchdog and clear format-error messages (e.g. OGG on Safari). The
  worker's origin guard also now accepts the EMPTY `event.origin`
  Chromium 158+ posts for same-origin dedicated-worker messages — the
  strict comparison silently rejected every command and left the demo
  at "در حال پردازش" forever.

- **License: MIT → PolyForm Noncommercial 1.0.0 (source-available).** The
  code stays readable and reviewable by anyone, and noncommercial use
  (personal projects, study, research, nonprofits) remains free; any
  commercial use now requires a paid license from the author. Releases up
  to and including v1.4.1 (2026-11-26) were published under MIT and remain
  under it. Applied across LICENSE, both READMEs, CITATION.cff, both
  pyproject.toml files, web/package.json, the landing site copy, the demo
  Space metadata and the fine-tuned model card.
- The header shows the signed-in account as an avatar with the email's
  initial. It opens a menu with the full email and Sign out, instead of a
  truncated email that disappeared on narrow screens.

### Fixed

- The Telegram bot recovers when the API revokes the token it cached for a
  chat (a newer sign-in or a logout of the same account). Every request
  used to fail from then on; the bot now drops the token, re-registers
  once and retries, and `/start` only shows a connect code that works.

### Removed

- The landing page's separate sign-in button; signing in lives in
  the header, and "Get started" sends signed-out visitors to the login
  page.

## [1.4.1] - 2026-11-26

### Security

- First CodeQL run surfaced five findings; all triaged with a written
  policy (see SECURITY.md, "Code scanning policy"):
  - **Fixed** `py/polynomial-redos` — the email validation regex
    `^[^@\s]+@[^@\s]+\.[^@\s]+$` backtracked polynomially on long
    dot-less inputs (a 200k-char request could burn minutes of CPU per
    attempt). Replaced with an unambiguous pattern plus an RFC-5321
    length cap (254); a pathological 200k-char address now matches in
    ~8 ms. All 10 auth tests pass unchanged.
  - **Fixed** `js/missing-origin-check` — the demo worker now drops
    `postMessage` commands whose origin is not the page that created it
    (defense in depth; cache-bust bumped to `?v=3`).
  - **Dismissed with justification** `py/weak-sensitive-data-hashing`
    (API tokens are high-entropy; SHA-256 token hashing is the standard
    storage, passwords use scrypt), `js/clear-text-storage-of-sensitive-data`
    (SPA localStorage trade-off; httpOnly-cookie migration is tracked as
    roadmap work), and `py/path-injection` in the Gradio demo (the path
    is produced by Gradio's upload pipeline, not raw client input).

### Added

- **Release automation**: pushing a `v*` tag extracts the matching
  CHANGELOG section (`scripts/extract_release_notes.py`) and creates or
  updates the GitHub Release — the changelog stays the single source of
  truth; this release is the first cut by that pipeline
- **OpenSSF Scorecard** workflow (weekly + per-push, `publish_results`)
  grading the supply-chain posture, with the public badge in both READMEs
- **SBOM + max-mode provenance attestations** on every GHCR image push —
  verifiable with `docker buildx imagetools inspect`
- **Compose integration smoke test** in CI: builds the API image, boots
  the real postgres + redis + api stack, polls `/healthz`, asserts
  `/plans` exposes both tiers and `/docs` renders — deployment wiring is
  now tested, not assumed
- A PR title check enforcing Conventional Commits on pull requests
- "Data and privacy" sections in README.md and README.fa.md: self-hosted
  audio stays on the operator's machine (verified: `delete_job` unlinks
  the stored file), the browser demo uploads nothing, zero telemetry
- `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1, Persian-and-English
  friendly) and a `CODEOWNERS` file — the GitHub community profile now
  lists every recommended community health file (85% → 100%)
- A `CodeQL` workflow: weekly + per-push static security analysis of the
  Python packages (security-extended queries) and the web dashboard
- `WEBHOOK_TIMEOUT_SECONDS` and `WEBHOOK_ATTEMPTS` documented in
  `.env.example` (the Settings existed; the example file did not list
  them)

### Changed

- Branch protection on `main`: the CI (`python`/`web`/`compose`) and
  CodeQL (`Analyze *`) checks are required before a pull request merges;
  force pushes and deletions are blocked, history stays linear
- Every workflow got explicit `timeout-minutes`, a concurrency group
  where stale runs would only burn quota, and an explicit least-privilege
  `permissions` block (the Scorecard Token-Permissions check drove it)
- All GitHub Actions pinned to full commit SHAs (tag-retargeting surface
  removed) and then bumped to the latest majors — CodeQL Action v4 ahead
  of the December 2026 v3 deprecation, Node-24 actions throughout
- The Pages deploy is self-healing: stale `github-pages` artifacts are
  cleared before upload, the artifact is awaited until visible, and the
  deploy retries once past a 20 s settle gap — the transient
  "multiple artifacts / no artifacts found" failure class is gone
- `docs/ROADMAP.md` was two versions stale: v1.3 was still labelled
  "current work" and the plans feature was absent. Sections are now
  marked shipped with their versions, plans/quota are documented as a
  shipped item, and a "next — current work" section ties the open good
  first issues and the scaled fine-tune to real issue numbers
- `docs/architecture.md`: the Quota section only described the v1.3
  monthly allowance; it now documents the full plans system (free/pro
  table, both HTTP 402 codes, expiry downgrade, stacked renewals, the
  admin endpoint, and the deliberate no-payment-gateway design)
- The landing page feature grid now includes the transparent-quota card
  (free/pro limits and the honest 402 responses) — the headline feature
  of v1.4.0 was missing from the public product face
- `CITATION.cff` so the project can be cited in academic work; version
  and release date track this release
- FastAPI app metadata: MIT license info is now rendered on `/docs`
- Backend and bot package versions are dynamic now — they track
  `__version__` (single source of truth, 1.4.1 with this release)
  instead of the stale hardcoded `0.1.0` — and both carry full PEP 621
  metadata: authors, MIT license, keywords, classifiers and project URLs
- `sokhan_bot.__version__` tracks the release again (was stuck at 1.1.0)
- The web `package.json` matches the release version and declares
  description, license, repository and bugs URLs
- `deploy/docker-compose.yml` passes the plan/admin variables through to
  the containers (`PLAN_FREE_MAX_FILE_MINUTES`,
  `PLAN_PRO_MAX_FILE_MINUTES`, `PLAN_PRO_MONTHLY_MINUTES`,
  `ADMIN_API_KEY`) — before this, plan caps were not tunable and the
  admin surface answered 503 in every compose deployment
- The issue-template chooser links to Discussions for questions and
  ideas; the landing page footer does the same

## [1.4.0] - 2026-11-23

### Added

- **Plans and subscriptions** (free vs pro): every account starts on the
  **free** plan — at most a **10-minute** file and **30 minutes/month** —
  while a time-boxed **pro** subscription raises both caps to **180-minute**
  files and **1,200 minutes/month**. Both upload paths enforce the two gates
  (`POST /jobs` after the duration probe, `POST /v1/audio/transcriptions`
  after the inline decode) and answer over-limit work with HTTP 402 and a
  machine-readable `detail.code` — `file_too_long` or `quota_exceeded` — so
  every client can show a targeted upgrade message; rejected uploads are
  deleted so no storage leaks
- Plan resolution honours expiry: a pro subscription only counts while
  `plan_expires_at` is in the future, then the user silently falls back to
  free limits (`sokhan/core/plans.py`)
- **Operator grant API**: `POST /admin/users/{email}/plan` (and `GET
  /admin/users/{email}`) behind a constant-time `X-Admin-Key` check —
  grants pro for N days with renewals stacked on the remaining time, or
  reverts to free; the whole admin surface answers 503 unless
  `ADMIN_API_KEY` is set, so it can never ship accidentally open
- `GET /plans` — public plan catalogue (code, Persian/English titles, caps)
  for client upgrade screens; `GET /quota` now reports `plan`,
  `plan_expires_at` and `max_file_minutes` alongside the monthly numbers
- **Telegram bot** grew `/upgrade` (renders the plan catalogue in Persian),
  a plan-aware `/quota`, a pre-flight duration guard that refuses
  over-cap voices before downloading them, and a distinct message for the
  `file_too_long` rejection (mapping in `sokhan_bot/client.py`, tested
  against `httpx.MockTransport`)
- **Web dashboard** understands the 402 codes: the upload screen shows the
  active plan, remaining minutes and the per-file cap, and a long file
  produces the targeted "file longer than your plan allows" message (fa/en)
- Alembic migration `0004` adds `users.plan` (+ `plan_expires_at`)
- A **GitHub Pages landing page** ([site/](site/), live at
  [abolfazlrwm.github.io/sokhan](https://abolfazlrwm.github.io/sokhan/)):
  a Persian-first, RTL, dark one-pager with the measured numbers, the
  benchmark table, screenshots, the quickstart and the architecture chain —
  auto-deployed from `main` by the new `pages.yml` workflow (Pages enabled
  with `build_type: workflow`), so the shareable link never drifts from the
  repo. It ships a 1200×630 `og-image.png` for embeds with native raqm
  shaping for the Persian text
- **Coverage measurement in CI**: the test job now runs under
  `pytest-cov` with branch coverage over `sokhan` + `sokhan_bot`
  (78.2% lines / 264 of 396 branches on the non-GPU suite at the time of
  writing) and appends a per-file markdown table to the job summary via
  `scripts/coverage_summary.py`; `pytest-cov` joins the `dev` extra
- A `dependabot.yml` that keeps pip (backend, bot), npm (web),
  github-actions and docker dependencies on weekly update PRs (minor/patch
  grouped to reduce noise); majors on `next`, `typescript` and the
  python/node base images, plus `av` (its `<14` pin protects
  faster-whisper from PyAV API removals), are ignored on purpose — majors
  land as deliberate, measured upgrades. The first run's risky major PRs
  (#18, #20, #22, #26, #28) were closed with the reasoning recorded on
  each, plus a pull-request template with the measurement-first checklist

### Fixed

- The README's "honest limits" and roadmap sections still described
  streaming decode and signed webhooks as *open* roadmap items after they
  had shipped in v1.3.0; they now state the shipped facts (86.4 MB vs
  355.6 MB peak RAM on a 30-minute file, `STREAMING_DECODE` on by default,
  `callback_url` + `X-Sokhan-Signature` webhooks), and the features list
  and Docker badge were brought in sync
- `sokhan.__version__` was still `1.1.0` although v1.2.0 and v1.3.0 had
  been tagged; it now tracks the release

## [1.3.0] - 2026-11-23

### Added

- **Streaming decode in the worker** (roadmap v1.4): the pipeline no longer decodes
  the whole recording to memory before chunking. `core/audio.py` streams
  PyAV blocks resampled to mono 16 kHz and `core/chunking.py::iter_chunks`
  emits the same 30-second windows from the block stream — `test_streaming.py`
  proves both paths produce identical chunks, including the short-tail fold.
  Measured on identical 16 kHz mono WAVs (whole-process peak RSS, ~28 MB of
  it interpreter baseline): a 30-minute file peaks at **86.4 MB streamed vs
  355.6 MB fully decoded (4.1x lower)**; a 10-minute file at 84.9 MB vs
  169.6 MB. Full decode still grows linearly with duration, streaming stays
  flat — multi-hour recordings no longer need RAM proportional to file size.
  Diarization engines that need the whole signal (energy, pyannote) declare
  `requires_full_audio` and take the legacy path automatically; behind
  `STREAMING_DECODE` (default on)
- **Signed job-completion webhooks** (roadmap v1.5): `POST /jobs` accepts an optional
  `callback_url` (http/https, ≤ 2048 chars, echoed on the job detail). When
  the job completes or fails, the worker POSTs a JSON event (event,
  job_id, status, language, duration, text excerpt capped at 4000 chars,
  transcript_url, error) signed Stripe-style:
  `X-Sokhan-Signature: t=<unix>,v1=<hex hmac-sha256(secret, "<ts>.<body>")>`
  with `X-Sokhan-Timestamp`; receivers re-compute, compare with
  `hmac.compare_digest` and drop anything older than five minutes.
  `WEBHOOK_SIGNING_SECRET` turns signing on (empty sends unsigned), delivery
  retries once with a 4 s timeout and never flips the job's final status —
  a dead callback endpoint is logged, not fatal. Migration 0003 adds
  `jobs.callback_url`
- **Persian punctuation restoration** (roadmap v1.4): a deterministic rule-based
  post-pass in the worker pipeline turns the raw Whisper word stream into
  publishable text — `؟` on question sentences (آیا/چرا/چطور/کجا/…), `.` on
  the rest, Latin `,`/`;`/`?` mapped to ،/؛/؟, no space before marks and one
  space after, decimals (`3.5`) and clock times (`12:30`) left intact.
  Behind `PUNCTUATION_ENABLED` (default on); the WER benchmark path is
  untouched so measured numbers stay comparable, and archive search gained
  `normalize_for_search` (punctuation stripped on column and query) so
  phrase queries match the punctuated text. The browser demo ports the same
  rule family, so the Space shows transcripts in the product's shape
- **Confidence-aware review flags** (roadmap v1.5): the engine's exp(avg_logprob) is
  now persisted per segment (Alembic migration 0002 adds
  `segments.confidence`), flows through `GET /jobs/{id}`, the JSON export
  and `verbose_json`, and spans below `LOW_CONFIDENCE_THRESHOLD` (default
  0.5) are marked `⚠` in the SRT/VTT/DOCX exports and badged
  "نیاز به بازبینی / Needs review" in the dashboard timeline — reviewers
  re-listen exactly where the model was unsure
- **Prebuilt Docker images on GHCR** (roadmap v1.5): a `docker.yml` workflow builds
  and pushes `ghcr.io/abolfazlrwm/sokhan-api` and
  `ghcr.io/abolfazlrwm/sokhan-web` on pushes to `main` and on version tags
  (`latest`, `sha-*`, semver), so self-hosting can run published images
  instead of building; the compose file references the same names next to
  its `build:` blocks and the README documents the pull path
- The compose file now passes `WHISPER_BEAM_SIZE` and
  `WHISPER_INITIAL_PROMPT` through to the containers (the engine knobs
  shipped earlier but were unreachable in a compose deployment) plus the
  two new `PUNCTUATION_ENABLED` / `LOW_CONFIDENCE_THRESHOLD` variables

- A public **browser demo** (`space/`): a free Static Space where Whisper
  runs entirely client-side (transformers.js, ONNX q8, base/small
  selectable, RTL Persian UI, bundled benchmark sample clip — a headless
  browser verified it end to end: 3.5 s clip transcribed in 5.0 s
  on-device); plus `space/gradio/`, a self-hostable Gradio app serving the
  fine-tuned checkpoint with the production engine config — HF's 2026
  pricing gates hosted Gradio/Docker Spaces behind a PRO subscription
  (402 on create), which is why the free Space is the static page
- A proper **Hugging Face model card** (`training/model_card.md`),
  published to the whisper-small repo with the measured WER/CER, honest
  caveats (12-clip fixture, 500-clip training set), usage snippet and full
  reproduction instructions
- `docs/ROADMAP.md` — versioned phases (v1.3 public face, v1.4 engine
  quality, v1.5 product surface, v2.0 candidates) under the
  measurement-first rule
- `.pre-commit-config.yaml` for contributors (ruff + hygiene hooks)
- A `Sync demo Space` workflow: pushes that touch `space/` are
  auto-published to the live Space by `deploy/sync_space.py` (HF token
  kept in the repo's `HF_TOKEN` Actions secret), so the public demo can
  never drift from `main`; CONTRIBUTING.md and issue templates round out
  the contributor surface
- The **segments timeline** in the API: `GET /jobs/{id}` now returns the
  per-segment transcript (start / end / speaker / text, 1-based position)
  the database always stored but never exposed, and the dashboard renders
  it as a timestamped, speaker-labelled transcript view instead of a flat
  paragraph
- Two more **transcript exports**: WebVTT (also on the OpenAI-compatible
  endpoint, completing its `response_format` set: json / text / srt / vtt /
  verbose_json) and structured JSON with the full segment list
- Dashboard **actions**: copy the transcript to the clipboard and delete a
  transcription with a confirmation — the `DELETE /jobs/{id}` endpoint
  existed and was tested, but no UI button called it
- Engine **decoding knobs**: `WHISPER_BEAM_SIZE` (default 5, matching the
  benchmark and demo config) and `WHISPER_INITIAL_PROMPT` for a domain
  lexicon so names and technical terms survive (v1.4 roadmap item)
- The Telegram bot **keeps its promise now**: a completion notifier
  (`sokhan_bot.notify`) watches every job the bot submits — persisted
  across restarts — and pushes the transcript in Telegram-sized chunks
  (or a failure notice) the moment the backend finishes; jobs stuck over
  six hours are released with a note instead of leaking
- A **weekly benchmark gate**: the fixture runs every Monday against the
  recorded baseline (`benchmarks/results/baseline.json`) and fails CI if
  the `small` engine loses more than one WER point; the script gained
  `--archive`, `--baseline` and `--max-regression` flags (gate logic in
  `benchmarks/regression.py`, no heavy imports, fully unit-tested)

### Fixed

- The bot's welcome text and upload reply always said the transcript
  would be sent "as soon as it is ready" — but nothing ever sent it;
  the completion notifier above actually delivers it now

### Security

- Patched the four PostCSS advisories flagged by Dependabot (arbitrary
  file read via attacker-controlled `sourceMappingURL`, path traversal in
  source-map auto-loading, the incomplete-fix follow-up, XSS via unescaped
  `</style>` in stringify output) by forcing `postcss ^8.5.23` under
  `next` through npm `overrides` and refreshing the lockfile; verified
  with a clean `next build` (all routes compile, Tailwind pipeline
  unaffected). `next` stays on 15.5 — the audit's `--force` path would
  have been a major-version upgrade
- picomatch ReDoS (GHSA-fc5q-39xc-vjpf) currently has **no upstream fix**:
  the vulnerable range `<= 4.0.7` includes the latest published release.
  The chain is `next-intl → @parcel/watcher → picomatch`, exercised only
  by dev-time file watching over globs defined in this repo, not by
  anything attacker-controlled in production. The Dependabot alert is
  dismissed as `tolerable_risk` with that reasoning recorded on the alert
  itself, and gets reopened the day upstream ships a patched picomatch

## [1.2.0] - 2026-11-18

### Added

- The first **GPU-scale** fine-tune, measured and published (2026-11-18):
  LoRA on `whisper-small`, 500 Common Voice (fa) clips / ≈45 minutes of
  speech, 3 epochs in ~7 minutes on a free Colab T4 — training loss
  3.63 → 1.75, held-out eval WER 85.1% → 81.6%, and on the 12-clip fixture
  **WER 80.5% → 79.3% / CER 26.7% → 24.9%** — the first fine-tune to beat
  its own baseline. Artifact:
  `hf.co/Abol0pati/whisper-small-fa-sokhan`; the benchmark row and its
  honest caveats live in `benchmarks/README.md`
- The benchmark table now carries all five models (three baselines + two
  fine-tuned checkpoints) measured back to back in one session, with the
  2026-11-13 and 2026-11-15 sessions archived in `benchmarks/results/`
- The first real fine-tune run, measured end to end on CPU (2026-11-15):
  LoRA on `whisper-tiny`, 518 Common Voice (fa) clips / 45 minutes from the
  public CC-0 mirror's train split, 2 epochs — training loss 3.84 → 1.55,
  held-out WER flat at 94.6%, fixture WER 103.7% vs 92.7% untuned. The
  converted artifact is published at
  `hf.co/Abol0pati/whisper-tiny-fa-sokhan` so anyone can re-run its
  benchmark row; the honest conclusion (no WER gain at CPU scale, GPU-scale
  `whisper-small` run required) is documented in `benchmarks/README.md`
- Step-based training checkpoints (every 150 steps, keep 2): preempted
  free-GPU sessions resume from the last ~3-minute boundary instead of the
  last epoch
- Speaker diarization engines behind `DIARIZATION_ENGINE`: a dependency-free
  `energy` clusterer and a `pyannote` neural adapter (falls back gracefully
  to the stub), wired through the transcription pipeline into SRT/DOCX
  exports (ADR 0004)
- Fine-tuning pipeline verified end-to-end on CPU: `training/smoke_test.py`
  proves the whole chain (manifest prep → LoRA train → merge → CTranslate2
  convert) in about a minute; the three incompatibilities it caught with the
  current ML stack (TorchCodec-backed `torchaudio.load`, Arrow tensor
  round-trips, transformers ≥ 5 language name) are fixed
- `--resume` on the trainer: free-GPU sessions that get preempted continue
  from the last checkpoint
- `training/finetune_fa_colab.ipynb` — one-click Colab notebook that runs
  data → train → convert → serve/download on a free T4 (Kaggle works too)
- `docs/free-gpu.md` — verified free GPU options for the first real
  fine-tuning run (Colab T4, Kaggle ~30 GPU-h/week, Lightning AI)
- `docs/free-gpu.md` documents the "Failed to assign a backend —
  restriction in your location" Colab error (sanctioned-region IPs) with
  the VPN-reload and Kaggle-import fixes, so users in Iran can actually
  reach a free GPU
- `SECURITY.md` with a private vulnerability-reporting channel

### Fixed

- The Colab install cell uninstalls Colab's preinstalled `torchao` 0.10,
  which made `peft` hard-fail LoRA injection even though the pipeline
  never imports torchao ("only versions above 0.16.0 are supported")
- The install cell prints `training deps OK` after installing: the smoke
  test skips its ct2/faster-whisper leg when a package is missing, so a
  silently failed `pip install faster-whisper` used to surface only later
  as `ModuleNotFoundError` in the serving cell
- The serving-test cell fails with a readable message when the converted
  folder is absent (faster-whisper otherwise raises a cryptic "Invalid
  model size" ValueError), and falls back to CPU int8 when a VM ships
  incomplete CUDA 12 user-space libraries ("libcublas.so.12 is not
  found") — the configuration the backend deploys anyway
- The notebook's save cell guards the `google.colab` import, so the same
  notebook runs on Kaggle (zip mode prints the file path instead of
  crashing)

- The Colab notebook's data cell used `mozilla-foundation/common_voice_17_0`,
  which no longer ships data files (verified 2026-11-15: only README and
  `.gitattributes` remain in its repo tree) and whose loading script is
  unsupported since `datasets` 3 — the notebook now streams the public CC-0
  parquet mirror `pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`, train
  split only, no token or gating needed
- `benchmarks/requirements.txt` pins `av<14` (same as the backend):
  faster-whisper 1.2.1 calls `av.open(..., metadata_errors=...)`, which
  PyAV ≥ 15 removed, so a fresh benchmark install would crash on every clip
- The diarization tests referenced a `fake_engine` fixture that was defined
  only in one test module; it now lives in the shared conftest so the full
  engine/pipeline coverage actually runs

## [1.1.0] - 2026-11-13

### Added

- Reproducible WER benchmark on 12 real Common Voice (fa) clips, shipped with
  the audio, references, script and full per-clip results
- Real end-to-end product demo recorded from the running web dashboard
  (`docs/assets/demo.gif`)
- README accuracy section reporting measured WER/CER for tiny/base/small
- Persian Whisper fine-tuning pipeline (`training/`): Common Voice (fa) manifest
  preparation, LoRA training script with Persian-normalized WER evaluation and
  CTranslate2 conversion instructions (first training run pending GPU)

### Changed

- Web fonts (Vazirmatn, Inter) are self-hosted now; `next build` no longer
  needs to reach Google Fonts, removing a flaky network step from CI and
  enabling offline builds

## [1.0.0] - 2026-11-13

### Added

- docker compose for one-command self-hosting (api, worker, redis, postgres, web)
- Dockerfiles for the backend and the web dashboard (standalone build)
- Alembic initial migration plus a runtime URL override for DATABASE_URL
- ADR 0003 (diarization interface) and docs/architecture.md
- README with self-hosting guide, configuration table, API surface and roadmap

## [0.2.0] - 2026-11-13

### Added

- Next.js dashboard with Persian-first (RTL) and English locales
- Landing page, login/registration and connect-code entry
- Upload and in-browser recording with language and summary options
- Archive with Persian-normalized search and status badges
- Job detail page with live progress and TXT/SRT/DOCX downloads

## [0.1.0] - 2026-11-13

### Added

- Audio decoding and 30-second chunking with a 1-second overlap
- faster-whisper transcription engine (CPU, int8) plus a deterministic fake engine for tests
- Smart segment merging across chunk boundaries with timestamp clamping
- TXT, SRT and DOCX exports
- OpenAI-compatible POST /v1/audio/transcriptions endpoint
- Monthly usage tracking and quota enforcement (HTTP 402)
- Speaker diarization interface with a stub implementation

### Fixed

- PyAV pinned below 14 (newer majors removed an API faster-whisper's decoder uses)
