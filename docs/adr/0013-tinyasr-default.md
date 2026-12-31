# ADR 0013: TinyASR becomes the default engine

- Status: accepted
- Date: 2026-12-31 (after 1.18.0)

## Context

- ADR 0012 added TinyASR as an opt-in engine and kept the Whisper fine-tune
  of ADR 0009 as the default until long recordings, babble and the
  product's own steps had been measured with TinyASR.
- Those runs exist now. On the held-out set (#186) the `fa` pack scored WER
  10.87% (95% interval 9.41 to 12.35), 2.95 points below the Whisper
  engine in the same run (paired interval -4.21 to -1.66). Through the
  product's steps (Conditions benchmark, #188) it lost 0.91 points on
  ten-minute files (0.18 to 1.63), against 1.32 for Whisper, and 3.68,
  15.99, 38.91 and 70.94 points under babble at 20, 10, 5 and 0 dB, against
  5.14, 21.57, 42.91 and 81.61. A second run of that workflow, with five of
  its six jobs on other CPU models, produced the same transcripts.
- On the same 4-vCPU runner it took 2.66 seconds per audio minute and
  peaked at 308.3 MB resident, against 33.52 seconds and 1389.4 MB; the
  Persian pack is a 34.2 MiB download, the Whisper model 825 MB.
- Its training data is not fully published, so overlap with the held-out
  clips cannot be checked, and its segments carry no confidence.

## Decision

- **`ENGINE` defaults to `tinyasr`** with the `fa` pack. `ENGINE=whisper`
  keeps the Whisper fine-tune and every `WHISPER_*` setting.
- **English and `auto`.** English windows go to the `en-fa` pack,
  downloaded with the first English job, or to `TINYASR_PACK` itself when
  it has English. In `auto`, tinylid, from the same Hub repository, picks
  Persian or English for each window from the speech Silero VAD finds; a
  window without speech is decoded in Persian.
- **Other languages are refused.** The OpenAI-compatible endpoint answers
  422 and names the languages the engine decodes; the dashboard, the bot
  and the MCP server only send `fa`, `en` or `auto`.
- **Downloads are checked.** At the pinned commit every file must match the
  SHA-256 the Hub lists for it. A commit set with `TINYASR_REVISION` is
  loaded as published.
- **The API checks the library at startup** and logs an error when
  `ENGINE=tinyasr` has no library file, so a deployment outside the image
  learns it before the first job fails.

## Alternatives considered

- **Keep Whisper as the default and recommend TinyASR.** Most deployments
  run the default, and they would keep the engine that was slower, larger
  and less accurate in every condition measured.
- **Wait for consented recordings (#61).** They have no date, and the
  Whisper engine has not been measured on such recordings either.
- **One pack for both languages.** `en-fa` decodes Persian and English, but
  on the held-out set it scored 13.77% (12.05 to 15.40) against 10.87% for
  `fa`.

## Consequences

- No line is flagged for review under the default, since TinyASR gives no
  confidence; `LOW_CONFIDENCE_THRESHOLD` matters only with
  `ENGINE=whisper`.
- Under heavy babble TinyASR returns empty transcripts (245 of 500 clips at
  0 dB) where Whisper writes wrong words; nothing in the transcript marks
  the gap.
- Languages other than Persian and English need `ENGINE=whisper`.
- Running the API or the worker outside the image needs the library
  (`backend/scripts/build_tinyasr.sh`, which needs a Rust toolchain) or
  `ENGINE=whisper`.
- An installation upgraded with default settings switches engines; the
  Whisper weights it downloaded stay on the volume until removed.
- The Telegram bot's Space and the browser demo keep their engines, the
  Whisper fine-tune on ZeroGPU and a Whisper base export in the browser;
  moving them is on the roadmap.
- The weekly fixture gate and the held-out workflow measure both engines,
  and every TinyASR number carries the training-data caveat above.
