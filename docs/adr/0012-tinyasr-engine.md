# ADR 0012: TinyASR as a second engine, opt-in until the product path is measured

- Status: accepted; [ADR 0013](0013-tinyasr-default.md) made TinyASR the default
- Date: 2026-12-31 (after 1.18.0)

## Context

- The default engine (ADR 0009) is a Persian fine-tune of Whisper
  large-v3-turbo: 825 MB to download, and in the speed benchmark 24.01 to
  33.59 seconds per audio minute and a peak of 1389.3 to 2126.8 MB resident
  on 4-vCPU runners, depending on the CPU. That rules out the free hosts
  with 512 MB of memory (ADR 0010).
- TinyASR, published on the Hub by TelegramMessenger in December 2026
  under Apache-2.0, is a Rust library (C API, WebAssembly) with int4
  Zipformer transducer packs of 30 to 38 MiB. Its card reports Persian WER
  5.5 on FLEURS and 11.7 on Common Voice 17, and says the models were
  trained primarily on YODAS v3; the rest of the training data is not
  listed.
- On Sokhan's held-out set (#186) the `fa` pack scored WER 10.87% (95%
  interval 9.41 to 12.35), 2.95 points below the default engine in the
  same run (paired interval -4.21 to -1.66); the `en-fa` pack scored
  13.77% (12.05 to 15.40), -0.06 points (-1.59 to 1.47). They decoded the
  2,499.78 seconds of audio in 80.40 and 83.99 seconds on 4-vCPU runners.
  Through the product's steps the `fa` pack took 2.66 seconds per audio
  minute and peaked at 308.3 MB, against 33.52 seconds and 1389.4 MB for
  the default engine on the same runner.

## Decision

- **`ENGINE=tinyasr` selects TinyASR**, with `TINYASR_PACK` (`fa` or
  `en-fa`). The default stays `whisper` until long recordings, babble and
  the product's own steps have been measured with TinyASR, and the
  maintainer decides on the switch.
- **Built from source.** `backend/scripts/build_tinyasr.sh` builds the
  library from a pinned commit with a pinned Rust toolchain, fetching only
  the sources. The API image runs it in a build stage on the same pinned
  base image, with rustup's installer checked against its published
  SHA-256; CI and the benchmark workflows use the same script.
- **Our own binding.** TinyASR publishes no Python package, so
  `sokhan/core/tinyasr.py` calls the C functions of `include/tinyasr.h`
  with ctypes: about 150 lines and no new dependency.
- **Packs pinned like weights.** The pack and Silero VAD come from
  `TelegramMessenger/TinyASR` at a pinned commit (`TINYASR_REVISION`
  overrides) and are unzipped once into `DATA_DIR`.
- **Same pipeline.** Each pause-cut window is decoded in TinyASR's file
  mode, which cuts it again at its own pauses; each piece becomes a
  segment, and merging and post-processing are unchanged.

## Alternatives considered

- **Make it the default now.** The held-out clips are short read
  sentences, and whether TinyASR trained on any Common Voice clips cannot
  be checked; the product path has not been measured with it.
- **Export the packs to ONNX for sherpa-onnx.** The packs are TinyASR's own
  format with its own decoder; a port would be ours to verify and keep in
  step with upstream.
- **Fine-tune TinyASR on more Persian speech.** The float32 checkpoints
  and training recipes are published, so this stays possible; it needs GPU
  time and a test set it has not seen.

## Consequences

- A cold build of the API image compiles Rust: in one CI run the compose
  job took 2.5 minutes, against 1.6 on main before.
- TinyASR segments carry no confidence, so with `ENGINE=tinyasr` no line is
  flagged for review, and `LOW_CONFIDENCE_THRESHOLD` has no effect.
- A pack decodes only its own languages; a job in `auto` is decoded in
  Persian.
- Every TinyASR number carries the training-data caveat above.
- The held-out workflow scores both engines every week, and the speed
  benchmark measures both on the same runner.
