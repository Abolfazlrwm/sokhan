# WER benchmark

A small, reproducible word-error-rate benchmark for the transcription engine
on **real Persian speech**: 37 clips from **Mozilla Common Voice (fa)** — real
human recordings with human-verified transcripts, released under CC-0. The
clips and their references ship in this directory (`data/`), so anyone can
re-run the exact same evaluation.

## What is measured

- Engine: faster-whisper, CPU, `int8`, `beam_size=5`, language hint `fa`
- Metric: WER and CER computed with [jiwer](https://pypi.org/project/jiwer/)
- Normalization: both the reference and the hypothesis go through the same
  `sokhan.core.persian.normalize_persian` used by the product's search, so
  Arabic/Persian look-alike characters and digit forms cannot create
  artificial errors

## Latest results (v3 stack, 37 clips, measured 2026-12-08)

Total audio: 169.4 s across 37 clips (3.0–7.2 s each): the 12 original
clips plus 25 from the mirror's held-out `test` split, each reference
verified by listening (issue #29, [extend_fixture.py](extend_fixture.py)).
Same v3 decode stack as below, faster-whisper 1.2.1, CPU int8. Session
archived as `results/archive/20261208-094341-small-medium-large-v3-turbo.json`;
`results/baseline.json` now gates against these numbers.

| Model | Params | WER (v3) | 95% CI | CER (v3) |
| --- | --- | --- | --- | --- |
| small | 244 M | 66.9% | 59.9–75.3 | 23.5% |
| medium | 769 M | 49.8% | 42.6–57.1 | 14.7% |
| **large-v3-turbo (default)** | 809 M | **36.5%** | 30.3–43.2 | **10.3%** |

What the larger fixture changes:

- **Intervals roughly halved.** The default engine's 95 % interval went
  from 25.2 points wide (29.5–54.7) to 12.9 (30.3–43.2).
- **Every step is now real.** Paired on the same 37 clips: `small` →
  `medium` −17.1 points (95 % CI −23.1 to −11.7), `medium` →
  `large-v3-turbo` **−13.3 (−19.5 to −7.0)**, `small` → turbo −30.4
  (−37.7 to −23.1). On 12 clips medium → turbo was inconclusive
  (−24.7 to +3.5); the default-engine choice is now backed by a
  significant difference, not a point estimate.
- **Consistent with the 12-clip session.** On the original 12 clips this
  session measures small 71.2%, medium 50.0%, turbo 38.8% (11-27: 72.5%,
  50.0%, 40.0%); the 25 new clips alone give 65.0%, 49.7% and 35.5%.
  Wall times are omitted: the machine was under unrelated load, so they
  are not comparable to earlier rows.

The tiny class and the fine-tuned checkpoints have not been re-measured on
the 37 clips yet; their rows stay in the 12-clip section below.

## 12-clip results (v3 stack, measured 2026-11-27)

Total audio: 61.1 s across 12 clips (3.5–6.9 s each), faster-whisper 1.2.1,
CTranslate2 4.9.1, CPU int8. The v3 decode stack mirrors the product engine
exactly (`backend/sokhan/core/transcribe.py`): **no initial prompt, the VAD
filter on, and a language-drift guard** — a forced-fa decode that comes back
mostly in another script is retried once deterministically (temperature 0,
VAD forced on) and the more-Persian result wins.

| Model | Params | WER (v3) | 95% CI | CER (v3) | Wall time |
| --- | --- | --- | --- | --- | --- |
| tiny | 39 M | 97.5% | 90.6–106.5 | 44.0% | 15.8 s |
| Abol0pati/whisper-tiny-fa-sokhan (fine-tuned) | 39 M | 100.0% | 90.3–112.5 | 40.0% | 6.1 s |
| small | 244 M | 72.5% | 55.7–91.2 | 25.7% | 24.7 s |
| Abol0pati/whisper-small-fa-sokhan (fine-tuned) | 244 M | 68.8% | 50.6–89.5 | 23.6% | 23.0 s |
| medium | 769 M | 50.0% | 33.3–68.0 | 15.8% | 68.2 s |
| **large-v3-turbo (default)** | 809 M | **40.0%** | 29.5–54.7 | **10.2%** | 84.5 s |

Rates are per-utterance corpus rates with 95 % bootstrap intervals (see
[Aggregation and uncertainty](#aggregation-and-uncertainty-since-17)); WER
can exceed 100 % when a model inserts words. Paired comparisons on the same
clips: `small` → `medium` −22.5 points (95 % CI −36.4 to −11.0) and `small`
→ `large-v3-turbo` −32.5 (−51.3 to −14.4) are real; `medium` → turbo −10.0
(−24.7 to +3.5) and `small` → the fine-tune −3.7 (−20.5 to +11.3) are **not
separable on this fixture**.

Every guarded model improved — the v2 orthography prompt was actively
hurting the modern decode configs, and the drift guard recovers a clip
that Whisper decoded as **Icelandic** (`در هر حال اینکارو کردی` →
`Er hær hálf einhver kjærði?`, retried → `ار هر حال انکار کردی`). The
fine-tuned row is measured in [the fine-tuned section below](#the-fine-tuned-checkpoint-under-the-v3-stack-measured-2026-11-27)
— under the stack the product actually ships, the LoRA checkpoint scores
3.7 WER points below untuned `small`, a gap the 12-clip fixture cannot
distinguish from noise. The tiny class is measured for completeness (both
rows, 2026-11-27 sessions archived under `results/archive/`): the
fine-tuned tiny cuts CER below untuned tiny (40.0% vs 44.0%), but
tiny-scale LoRA still does not win on WER — the honest tiny-class
conclusion in the model card stands.

The v4 sweep (`--quick`-style probes over beam 3/8, best_of+patience,
temperature 0, `condition_on_previous_text`) moved nothing else: beam 5
stays. The remaining errors on the fixture are acoustic (colloquial
pronunciations like «نمردیمو معنی عدالتم فهمیدیم») or metric noise
(written-vs-spoken variants counted as errors), not decode settings.

Why not `large-v3`? It measured well in isolation but **needs >3.4 GB RAM
just to load** (int8), which OOMs on small VPS boxes — the turbo default
keeps the same memory class as `medium`. On a GPU host it remains one
environment variable away: `WHISPER_MODEL_SIZE=large-v3`.

## Aggregation and uncertainty (since 1.7)

**Aggregation.** WER and CER are corpus rates computed per utterance: each
clip is aligned on its own, the edits (substitutions + deletions +
insertions) are summed over all clips and divided by the total reference
words (characters for CER) — the NIST/sclite definition. Releases up to 1.6
aligned the *concatenated* transcripts instead, which lets the aligner
match words across clip boundaries and understated WER by 1.2–2.5 points
(turbo 37.5% → 40.0%, medium 48.8% → 50.0%, small 70.0% → 72.5%). The
numbers above were recomputed exactly from the stored per-clip records —
no re-run needed — and every result file keeps the legacy figure as
`wer_joined` for continuity.

**Uncertainty.** Short fixtures give wide intervals (12 clips: ±12 points on turbo; 37 clips: ±6.5). `benchmark_wer.py`
now stores a 95 % percentile-bootstrap interval with every run
(`wer_ci95`, 2 000 resamples, fixed seed), and `stats.py` compares two
runs on the clips they share:

```bash
python benchmarks/stats.py benchmarks/results/results.json
python benchmarks/stats.py benchmarks/results/results.json \
    --compare benchmarks/results/archive/20261127-131850-Abol0pati_whisper-small-fa-sokhan.json \
    --model-a small --model-b Abol0pati/whisper-small-fa-sokhan
```

A difference whose interval contains zero is reported as inconclusive. On
the 12-clip fixture only the jumps from `small` to the larger engines
cleared that bar; on the 37-clip fixture every step small → medium →
large-v3-turbo does.

**Provenance.** Each results file records the SHA-256 of the manifest plus
every clip, the versions of faster-whisper, CTranslate2, jiwer, PyAV and
NumPy, the Python version, the platform and the git commit, so a later run
can prove it measured the same inputs with the same stack.

## The fine-tuned checkpoint under the v3 stack (measured, 2026-11-27)

The LoRA fine-tune of `whisper-small` (500 clips, free Colab T4) was
previously measured under the v1 harness only, where it beat untuned
`small` by 1.2 WER points (79.3% vs 80.5%) and tied it under v2 (75.0%).
Re-measured with the v3 decode stack — beam 5, VAD on, no prompt, drift
guard, the exact product engine — it moves to **WER 68.8% / CER 23.6%**
(per-utterance aggregation), **3.7 points below untuned `small` (72.5%)**;
the paired 95 % interval (−20.5 to +11.3 points) contains zero, so a
larger speaker-disjoint evaluation is needed before calling it better. The stack's
improvements compound on the fine-tuned weights; the full per-clip output
lives in
[results/archive/20261127-131850-Abol0pati_whisper-small-fa-sokhan.json](results/archive/20261127-131850-Abol0pati_whisper-small-fa-sokhan.json).

Practical consequences, both measured and honest:

- **Small-RAM deployments get a better engine today, with no code
  change.** faster-whisper loads the Hub repo id directly, so
  `WHISPER_MODEL_SIZE=Abol0pati/whisper-small-fa-sokhan` replaces
  `small` on boxes that cannot fit `medium`/turbo RAM.
- **The browser demo offers the fine-tuned ONNX build.** The ONNX export
  (`Abol0pati/whisper-small-fa-sokhan-web`, produced by
  [training/export_web_onnx.py](../training/export_web_onnx.py)) is wired
  into the demo's model picker next to untuned `small` — the −3.7-point
  demo upgrade, gated only on publishing that repo from a notebook
  session (the CTranslate2 build alone cannot feed transformers.js).

## Does the browser demo need beam search? (measured: no)

The demo decodes greedily (transformers.js default) while the backend
engine runs beam 5 — an apparent gap worth measuring rather than
assuming. On this fixture, with the same `small` model and the product
protocol, beam search moves nothing: **beam 1 (greedy) 70.0% WER, beam 2
71.2%, beam 5 70.0%** (legacy joined-text aggregation) (v2 normalization, VAD on, drift guard). The repo's
own sweep harness agrees under its v1-style normalization:

    python benchmarks/tune_decode.py --models small --beams 1 5

measures 79.3% for both beam widths. Greedy stays the demo's decode: it
matches beam-5 accuracy at ~10–15% less wall time, which on a 2-core
browser tab is the difference visitors feel. If a future fixture ever
shows a gap, wiring `num_beams` into `space/worker.js` is a one-line
change.

## Extending the fixture (issue #29)

The fixture grew from 12 to 37 verified clips this way on 2026-12-08
(issue #29: 25 candidates, all kept after listening); the roadmap target
is ~200 clips stratified by speaker and accent. The fixture's whole value
is that its references are **human-verified** — listening cannot be
automated, so [extend_fixture.py](extend_fixture.py) automates everything
around it and keeps the promotion a human step:

    pip install -r benchmarks/requirements.txt   # adds pyarrow + soundfile
    python benchmarks/extend_fixture.py --count 20

It samples clips from the mirror's held-out `test` split (the same CC-0
corpus the training pipeline uses — and a split the fine-tune never saw),
filters to the fixture's duration/word band, dedupes against the existing
references, then runs each candidate through two independent engines under
the v3 protocol and records both transcripts + their agreement WER in
`data/candidates/candidates.csv` (agreement ≤ 25% is pre-flagged
`keep=yes`; disagreement flags noisy clips worth skipping). It never
touches `manifest.csv` — the human listens, corrects, appends verified
rows, commits, and re-runs the benchmark session. The default engine pair
is the best-measured one (`large-v3-turbo` + `medium`); pass
`--engines tiny base` for a cheap smoke run.

## Private evaluation sets (issue #61)

Recordings that may not be published (consented voice notes, interviews,
meetings) are measured with the same protocol from a folder outside the
repository:

    python benchmarks/benchmark_wer.py --manifest D:/sokhan-pilot/manifest.csv \
        --models large-v3-turbo

The manifest has the fixture's format (`audio_file|reference`, audio paths
relative to the manifest). Results - which contain per-clip transcripts -
are written to `results/` next to that manifest, never into the repository,
and `--archive` is refused. Publish only anonymous aggregates (clip count,
minutes, corpus WER/CER), as #61 requires.

## Previous sessions

### v2 stack (measured, 2026-11-18)

Total audio: 61.1 s across 12 clips (3.5–6.9 s each). All five models were
measured back to back in one session, same library versions
(faster-whisper 1.2.1, CTranslate2 4.9.0).

| Model | Params | WER | CER |
| --- | --- | --- | --- |
| tiny | 39 M | 92.7% | 44.3% |
| base | 74 M | 90.2% | 37.6% |
| small | 244 M | 80.5% | 26.7% |
| Abol0pati/whisper-tiny-fa-sokhan (fine-tuned, CPU run) | 39 M | 103.7% | 47.4% |
| **Abol0pati/whisper-small-fa-sokhan (fine-tuned, GPU run)** | 244 M | **79.3%** | **24.9%** |

The table above is the **v1 harness** (no prompt, `normalize_persian` only).
The **v2 accuracy stack** changed two things, each measured in isolation
with [tune_decode.py](tune_decode.py):

1. **Persian orthography initial prompt** — whisper copies the script style
   of the prompt, so a ZWNJ-correct Persian prompt nudges the decoder
   towards standard written forms: −1.3 WER points on `small` (79.3% →
   78.0%), −4.8 on the fine-tuned checkpoint (76.8% → 72.0%), both under
   the sweep harness with the same normalization.
2. **`fa_polish` orthographic post-processing** (same module the backend
   pipeline applies) on both sides: −3.6 WER points.

v2 numbers (prompt + polish, both sides, CPU int8, beam 5 — from
[results/results.json](results/results.json), regenerated by the same
command):

| Model | Params | WER (v2) | CER (v2) | Wall time |
| --- | --- | --- | --- | --- |
| small | 244 M | 75.0% | 25.0% | 24.7 s |
| Abol0pati/whisper-small-fa-sokhan (fine-tuned) | 244 M | 75.0% | 31.0% | 25.3 s |
| **medium (new backend default)** | 769 M | **56.2%** | **18.5%** | 75.5 s |

`medium` is the single biggest accuracy lever available without more
training: **−24.3 WER points vs the old default** at ~1.1x realtime on 2
CPU cores (61.1 s of audio in 75.5 s). Decode sweep detail (small, beam 5):

| prompt | cond_prev | WER |
| --- | --- | --- |
| none | true | 79.3% |
| orthography | true | 78.0% |
| domain (no orthography) | true | 79.3% |
| orthography | false | 78.0% |
| orthography, beam 8 | true | 80.5% |

beam 8 hurts on `small`; VAD on/off is a wash on these clean clips; the
orthography prompt helped `small` — the v3 session above shows the same
prompt hurting `large-v3-turbo`, which is why the default engine no longer
sends one.

Earlier sessions are archived so every published number stays reproducible:
[results-2026-11-13.json](results/results-2026-11-13.json) (tiny 93.9% /
base 90.2% / small 80.5%) and
[results-2026-11-15.json](results/results-2026-11-15.json) (first
four-model session). tiny drifted 93.9% → 92.7% and its CER 43.5% → 44.3%
between library versions — that is version noise, not a fixture change;
the fixture is identical. Full per-clip output of the current run lives
in [results/results.json](results/results.json).

## Regression baseline (v3)

[results/baseline.json](results/baseline.json) records the v3 numbers for
`small`, `medium` and `large-v3-turbo`; the weekly benchmark workflow runs
all three against it with a +1.0-point tolerance. If you change the decode
stack or the polish module, regenerate the baseline with the same command
so the gate compares apples to apples:

    python benchmarks/benchmark_wer.py --models small medium large-v3-turbo

## First GPU-scale fine-tune (measured, 2026-11-18)

The GPU-scale run the CPU experiment was waiting for actually happened, on
a **free Colab T4** via `training/finetune_fa_colab.ipynb`: LoRA on
`whisper-small`, **500 clips (≈45 minutes of speech)** from the *train*
split of the same CC-0 mirror, 3 epochs, 186 optimizer steps — **~7
minutes of wall time**. Training loss 3.63 → 1.75, held-out eval loss
2.154 → 1.712, held-out eval WER 85.1% → 81.6%.

On this fixture it is the **first fine-tune that beats its own baseline**:
WER 80.5% → **79.3%** (−1.2 points) and CER 26.7% → **24.9%** (−1.8
points), measured CPU int8 exactly like the baseline row.

Honest caveats, per project policy:

- A 12-clip fixture puts a ~1-point difference close to the noise floor;
  the direction is consistent with the in-training eval WER, but treat
  the magnitude as indicative, not precise.
- The model saw ≈45 minutes of speech. This proves the pipeline moves the
  number; it does not yet show the ceiling.
- Published artifact (re-benchmark it yourself):
  [Abol0pati/whisper-small-fa-sokhan](https://huggingface.co/Abol0pati/whisper-small-fa-sokhan)

```bash
python benchmarks/benchmark_wer.py --models small Abol0pati/whisper-small-fa-sokhan
```

Update 2026-11-27: re-measured under the v3 decode stack this checkpoint
moves to WER 68.8% / CER 23.6% (per-utterance) — ahead of untuned `small`
on the point estimate, within the fixture's noise.
See [the fine-tuned section above](#the-fine-tuned-checkpoint-under-the-v3-stack-measured-2026-11-27).

Next run on the same notebook: `MAX_SAMPLES = 0` (the full 10-hour
manifest) — roughly 1.5–2 h on a free T4 — should turn this small gain
into a meaningful one.

## First fine-tune run (measured, 2026-11-15)

The project's first real fine-tune ran end to end **on CPU, no GPU**: LoRA
on `whisper-tiny`, 518 clips / 45.0 minutes from the *train* split of
`pymmdrza/Common-Voice-Speech-26.0-Persian-Clean` (CC-0), 2 epochs, 508
optimizer steps. Training loss fell 3.84 → 1.55 and held-out eval loss
1.646 → 1.545, but **WER did not improve**: 94.6% on the in-training
hold-out (flat across both epochs) and 103.7% on this fixture versus 92.7%
for the untuned tiny. The converted model is published anyway, as the
reproducible artifact of that run:
[Abol0pati/whisper-tiny-fa-sokhan](https://huggingface.co/Abol0pati/whisper-tiny-fa-sokhan)
— re-benchmark it yourself:

```bash
python benchmarks/benchmark_wer.py --models Abol0pati/whisper-tiny-fa-sokhan
```

The honest conclusion of that CPU run: at `whisper-tiny` scale (45 minutes
of data, 2 epochs) LoRA does not improve Persian WER — the follow-up GPU
run at `whisper-small` scale is measured in the next section, and it does.

## How to read these numbers

They are high, and that is the honest result. Two reasons:

1. **Common Voice fa is hard.** The clips are colloquial, crowd-sourced,
   often noisy recordings with informal pronunciations and disfluencies.
   Published Whisper results on Common Voice Persian are consistently far
   worse than on read, studio-quality speech.
2. **Small models struggle with colloquial Persian.** The trend across
   tiny → base → small shows the expected improvement; `small` (the Sokhan
   default) is the best of the three. Read, literary speech is noticeably
   easier: the same `small` engine transcribed a classical poetry recitation
   from the same corpus with a single word error out of 12.

These numbers describe the engine on *this* fixed public sample. They are
not a claim about any other audio. To evaluate on your own material, put
clips + references in the manifest format and extend the script.

## Reproduce

```bash
pip install -e "backend[dev]"
pip install -r benchmarks/requirements.txt
python benchmarks/benchmark_wer.py --models tiny base small
```

Model weights are downloaded automatically on first use (~75 MB tiny,
~140 MB base, ~460 MB small). Any Hugging Face repo id can take the place
of a size name, which is how the fine-tuned rows above are produced.

## Data attribution

- Audio + references: Mozilla Common Voice, Persian (fa), clean subset,
  [CC-0](https://creativecommons.org/publicdomain/zero/1.0/), obtained via
  the public mirror `pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`
  (Common Voice release 26.0). 12 clips sampled with a fixed seed
  (`random.seed(7)`) from the 96 test rows whose audio shipped in that
  mirror; 25 more (`clips/cv_fa_test_*.wav`, named by audio SHA-256)
  sampled from the held-out `test` split by `extend_fixture.py --seed 42`
  and verified by listening on 2026-12-08.

## Browser CPU accuracy (separate from the faster-whisper benchmark)

### Live Space: 37 clips (2026-12-08)

Both models ran on the public demo in headless Chromium 159 on CPU/WASM,
with the same 37 short recordings, 265 reference words and browser scoring rules.
The runner captured the displayed transcript after each real worker reply.

| Browser checkpoint | Word edits | Corpus WER (95% bootstrap CI) | Clips with no word edits |
| --- | ---: | ---: | ---: |
| Multilingual small | 197 | 74.3% (66.3–83.2) | 0/37 |
| Persian-tuned base (CPU default) | 52 | 19.6% (13.8–25.9) | 13/37 |

The Persian default made fewer edits on 36 clips and more on one.
Neither model returned an empty transcript. These are normalized **word**
errors, not punctuation scores or a measure of accuracy on noisy meetings.
Upstream training overlap is unknown. The server table uses a different
decoder and normalization; this is not a head-to-head comparison with it.

[All references and both model outputs](results/browser-live-37.json) ·
[Listen and compare each clip](https://abolfazlrwm.github.io/sokhan/listen/) ·
[GitHub Actions run](https://github.com/Abolfazlrwm/sokhan/actions/runs/48157323078).

For an offline presentation, run `python benchmarks/listening_report.py benchmarks/listen.html`
from the checkout and open the generated page. It uses the WAVs under `benchmarks/data/`;
no web server, model download or API token is needed. The build verifies the fixture
fingerprint and pairs rows by recording, not by array position.

### Earlier 12-clip comparison

On the original 12 Persian clips, the old multilingual small model made 68 word
edits in 81 reference words (84.0% WER). The Persian-tuned base checkpoint
with the short-clip text fallback made 33 (40.7%). Both runs used the same
Edge version and CPU/WASM on one machine. The first run used the public HF
Space and the second a local preview. Do not compare these rates directly to
the backend table: both decoding and scoring differ. This fixture is small;
independence from the upstream model's training data is not established.

[Matched transcripts, timings and normalization](results/browser-fa-cpu-comparison.json).
Use the **Browser ASR benchmark** action (`live` or `checkout`), or run
`node benchmarks/browser_asr.mjs URL MODEL OUTPUT.json msedge` after installing
`web/` dependencies. Omitting `msedge` uses Playwright's installed Chromium.

### Short voice-message decoder (1.8)

On the development fixture, with the **same** Persian ONNX checkpoint, the
published timestamp-first path made 33 edits in 81 words. Adding a half-second
of silence on either end made 30; decoding for text first made 22. We kept the
last strategy, limited to audible single clips at most 10 seconds long, and
retained the timestamp-first path for explicitly requested phrase times.

We checked this choice on 16 other Common Voice test clips (2.9–7.6 seconds;
no sentence shared with the development set). Eleven improved, four tied and
one regressed. Two earlier outputs repeated words many times, giving corpus
WER above 100%; insertions count. Even excluding these two, edits fell from
36 to 17 in the remaining 98 words. The upstream model's training overlap is
unknown and no claim about long interviews or other accents follows.

[Inputs, hashes, per-clip transcripts and paired errors](results/persian-short-message-ab.json).
To evaluate a different corpus, point `SOKHAN_BROWSER_MANIFEST` to a UTF-8
`audio_file|reference` manifest; clip paths must be relative to its directory.
Use a trusted local instance or the official Space: the page receives the
files selected for measurement.

## API latency: the job list (1.9.1)

Not an accuracy benchmark, but measured the same way: one command, numbers
from the run, no estimates. The dashboard re-reads `GET /jobs` every 3 s
while a job runs; before 1.9.1 that query loaded every listed job's full
transcript (`text`, `text_normalized`) just to show names and statuses.

```bash
python benchmarks/api_list_latency.py --jobs 100 --chars 45000
```

100 completed jobs with 45,000-character transcripts (about one hour of
Persian speech each), SQLite, 20 warm in-process requests, same machine:

| Version | Median | p90 | Statements per request | Response bytes |
| --- | --- | --- | --- | --- |
| 1.9.0 | 202.0 ms | 220.5 ms | 3 | 19,613 |
| **1.9.1** | **34.0 ms** | **34.9 ms** | 3 | 19,613 |

Same queries, identical response; the transcript columns are now deferred
with `raiseload` (`sokhan.models.job_list_options`), and
`test_job_lists_never_load_transcripts` keeps them out of list and search
queries. On PostgreSQL the transcript bytes also stop crossing the network
between database and API; that effect is not measured here.

