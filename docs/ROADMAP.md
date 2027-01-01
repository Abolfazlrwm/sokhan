# Roadmap

Open work, roughly in order of value. What has shipped is in the
[changelog](../CHANGELOG.md). Every accuracy, speed or memory number comes
from a CI run of the benchmark workflows, with the clip set, the run and the
hardware named ([benchmarks/README.md](../benchmarks/README.md)).

## Accuracy

- [ ] **Consented recordings (#61).** Voice notes, interviews and meetings
  recorded with the speakers' permission, frozen before any comparison and
  measured locally with `benchmark_wer.py --manifest`. Until they exist, the
  Conditions benchmark built from the held-out clips stands in: with the
  default engine, decoding long files adds 0.91 WER points and babble at
  10 dB adds 15.99.
- [ ] **Competing voices.** Both engines fail under babble, differently.
  TinyASR, the default, returns no text for many clips (114 and 245 of 500
  at 5 and 0 dB); Whisper's transcripts grow longer than the references
  (3,590 words against 3,421 at 10 dB), because it writes down the other
  voices. Candidates, each measured on the Conditions benchmark before it
  ships: voice-activity settings, and a fine-tune with babble mixed into the
  training audio.
- [ ] **Review flags under the default engine.** TinyASR reports no
  confidence, so no line is marked for review unless `ENGINE=whisper`.
  Whether its decoder can expose per-token scores through the C API, and
  whether they predict the errors on the held-out set, is open.
- [ ] **A Sokhan fine-tune at full scale.** The only checkpoint Sokhan trained
  itself is the v1.2.0 run of Whisper small on 500 clips. A run on the train
  split of the Common Voice 26 mirror the held-out set is built against
  (whose speakers and sentences the held-out clips exclude), scored on the
  held-out set, would show how close it gets to the two engines.
- [ ] **First-word probability (Whisper engine).** One token of each
  segment's first word comes back at about zero probability, which lowers
  the confidence of short lines. Find where faster-whisper or CTranslate2
  loses it.
- [ ] **Attached ezafe after a silent ه** («قلعهی» → «قلعه‌ی»): about 3% of
  the benchmark transcript lines. A generic rule would break real words (in
  a Persian Wikipedia sample an attached «هی» was correct almost every time:
  توجهی ×77, گروهی ×45, فرماندهی ×15), so it needs a lexicon of silent-ه
  nouns, shared with the browser demo's port of the polish.
- [ ] **Repeatable decoding.** Even with the CTranslate2 kernels pinned, 46
  of the Whisper engine's 500 held-out transcripts changed between an Intel
  and an AMD runner (2026-12-30 and 2026-12-31); Silero VAD's ONNX Runtime
  kernels, which are not pinned, are one candidate. Whether two processes on
  one machine always agree is untested; an earlier local run saw two of the
  37 fixture clips differ between processes.

## Product

- [ ] **The bot on TinyASR.** The bot's Space runs the Whisper engine on
  ZeroGPU: Hugging Face hosts CPU Spaces only on paid plans, and decoding
  on the CPU of a ZeroGPU Space is the workaround ADR 0010 rejects.
  TinyASR's measured peak of 308.3 MB fits under the 512 MB of the free
  instances ADR 0010 found too small for Whisper; which host, and whether
  it needs a card, is open.
- [ ] **The Telegram bot on a server.** The compose profile `telegram` runs
  the full bot, with accounts and plans. Until there is a server, a reduced
  bot runs on the ZeroGPU Space `Abol0pati/sokhan-bot`: files of up to five
  minutes, a daily GPU quota and a ten-minute in-memory export window.
- [ ] **Speaker identification** on top of diarization (ADR 0003 and 0004
  define the interface; pyannote is the neural engine today).
- [ ] **ESLint 10**, blocked upstream: eslint-plugin-react, jsx-a11y and
  import, bundled by eslint-config-next 16, declare peer `eslint <= 9`.

## Later, if measurements support it

- Real-time transcription from the microphone.
- Persian text-to-speech.
- Per-speaker LoRA adapters on top of the Persian checkpoint.
- A fine-tune of TinyASR's Persian pack on more Persian speech; its float32
  checkpoint and training recipes are published.

## Release practice

- Semantic versioning and Keep a Changelog; a GitHub release per tag with
  the source archive and its signed build provenance.
- No change to the model or the decoding without rerunning the held-out
  benchmark; the sessions in `benchmarks/results/` are the record.
- CI blocks merges: ruff, mypy and pytest on Python 3.10 to 3.12, the
  PostgreSQL and end-to-end suites, the web checks, the compose smoke test
  and CodeQL.
