# ADR 0009: The default engine is a pinned Persian fine-tune that Sokhan converts itself

- Status: accepted; since [ADR 0013](0013-tinyasr-default.md) the engine runs with `ENGINE=whisper` and TinyASR is the default
- Date: 2026-12-10 (ships in 1.13.0)

## Context

- The default server engine was the multilingual `large-v3-turbo`: 31.6%
  WER on the 37-clip Common Voice fixture and 37.0% on the 14 clips held out
  from public Common Voice training splits (normalization v3, punctuation
  not scored).
- `givia/whisper-large-v3-turbo-persian` is a full fine-tune of the same
  model on about 260 hours of openly licensed Persian speech, released
  under CC-BY-4.0. Its v5 (2026-12-07) restored timestamp prediction, which
  the product needs for subtitle cues.
- It trained on a Common Voice split that contains 23 of the 37 fixture
  sentences (`benchmarks/overlap.py`). On those it scores 2.5%; its 9.9% on
  the full fixture is memorization, not evidence (ADR 0007: a claim ships
  only with a measurement that supports it).
- faster-whisper loads CTranslate2 weights only. The one public conversion
  was of v3 (no timestamps) and came from an unrelated account, and any Hub
  repository can change after a deployment was tested against it.

## Decision

- **Measure on held-out clips only.** On the 14 clips whose sentences v5
  never trained on it measured 22.0% WER against 37.0% for
  `large-v3-turbo`: a paired −15.0 points, 95 % CI −25.6 to −5.9. It also
  beat the v3 conversion on the same clips (−6.0, −12.8 to −1.0).
- **Convert it ourselves, reproducibly.** `training/convert_ct2.py` runs in
  the manual *Publish engine* workflow with a hash-locked toolchain and
  publishes `Abol0pati/whisper-large-v3-turbo-persian-ct2` with a model
  card (licence, attribution, changes) and `conversion.json` (source commit
  `3cec3f6a`, SHA-256 of every input and output file, library versions).
  A Windows and a Linux conversion produced the same `model.bin`
  (`b3355f19…`); JSON outputs are written with LF so every file matches.
- **Pin it.** `WHISPER_MODEL_SIZE` defaults to that repository and
  `PINNED_MODEL_REVISIONS` fixes commit `88ba02d3`; `WHISPER_MODEL_REVISION`
  overrides the pin. The weekly benchmark gate decodes the pinned engine.

## Alternatives considered

- **Keep `large-v3-turbo`.** Measurably worse on held-out Persian speech;
  it remains one variable away for other languages.
- **Use the existing third-party conversion of v3.** No timestamps (one
  cue per 30-second window in SRT exports), an extra party in the supply
  chain, and inconclusive on the held-out clips (−9.0, −19.1 to +1.0).
- **Serve the transformers weights.** Needs PyTorch in the image (gigabytes)
  and is slower on CPU than CTranslate2 int8.
- **A Persian `large-v3` fine-tune.** 1.55 B parameters need more than
  3.4 GB RAM just to load, which rules out the small VPS boxes Sokhan
  targets; the givia card also reports them behind v5 on four test sets.

## Consequences

- Persian transcripts improve substantially at the same RAM class and
  speed; the download halves (≈820 MB int8 instead of a 1.6 GB float16
  repository). The model writes «،», «.» and «؟» itself; the rule-based
  punctuation pass only adds a mark where a segment ends without one.
- The engine is tuned for Iranian Persian. In a smoke check with three
  synthetic English sentences (benchmarks/README.md) it got every word
  right when the language was set to English, but without consistent
  casing or punctuation, and automatic detection labelled one of the three
  Persian and transliterated it. English recordings should be submitted
  with language `en`; English-first deployments should set
  `WHISPER_MODEL_SIZE=large-v3-turbo`. On Persian clips its detection was
  more confident than turbo's.
- CC-BY-4.0 requires attribution: the README, the model card and this ADR
  credit the original authors and state the changes. Redistributions must
  keep that attribution.
- Upgrading the engine is a pull request: publish a new conversion, run
  the benchmark on held-out clips, move the pin.
- The 14 held-out clips (100 words) give wide intervals; no claim about
  long interviews or noisy meetings follows from them (issue #61).

## Update, 2026-12-30

The 22.0% above came from a local Windows run. The weekly CI decodes on
Linux measured 23.0% on the same 14 clips in three runs and 26.0% on
2026-12-28, when the runner's CPU changed; the paired gap to
`large-v3-turbo` stayed below zero in every run, so the decision stands.
The engine's numbers now come from the held-out set of 500 clips, measured
in CI with the CPU kernels pinned (benchmarks/README.md): 13.97% WER
against 35.40% for `large-v3-turbo`.
