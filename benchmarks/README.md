# WER benchmark

A small, reproducible word-error-rate benchmark for the transcription engine
on **real Persian speech**: 37 clips from **Mozilla Common Voice (fa)** — real
human recordings with human-verified transcripts, released under CC-0. The
clips and their references ship in this directory (`data/`), so anyone can
re-run the exact same evaluation.

## Held-out Common Voice set

The 37-clip fixture overlaps the default engine's training data, which
leaves 14 clips (100 words) to score that engine on. The held-out set is the
larger alternative. [heldout.py](heldout.py) draws it from the test split of
the Common Voice 26.0 mirror whose train and validation splits the default
engine trained on (`aliyzd95/common_voice_26_0_fa` at `842a5820`), by rules
fixed before any model ran on it:

1. the clip's speaker (`client_id`) is in neither of those splits;
2. the clip's sentence, after `normalize_for_search`, occurs in none of the
   text sources on the engine's model card (FLEURS fa_ir, Neyshekar,
   Mana-TTS, the Persian part of YODAS2, the same Common Voice mirror);
3. one clip per speaker, so a few prolific speakers cannot dominate the
   score and the clip-level bootstrap stays meaningful;
4. the first 500 clips in SHA-256 order of their file names.

Not checked: the YouTube subtitles in givia's training data are not
public. The references are Common Voice's validated sentences as published;
unlike the fixture's, they were not checked by listening. The clips are
short read sentences, so the set says nothing about long, conversational or
noisy recordings (#61). Scoring and decoding follow the fixture exactly
(normalization v3, beam 5, VAD, drift guard).

The mirror Sokhan's own fine-tunes trained on
(`pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`) is not a filter. It is
a cleaned subset whose train split holds most of these test sentences (a
first selection that excluded them kept 1,426 of 10,752 clips, mostly ones
its cleaning had dropped), so filtering on it would skew the set. Those
fine-tunes can be scored on the clips they never saw with `overlap.py
--manifest benchmarks/data/heldout/manifest.csv` and `stats.py --overlap`.

The [Held-out benchmark](../.github/workflows/benchmark-heldout.yml)
workflow rebuilds the selection from the pinned datasets on every run and
fails if it differs from the committed [manifest](data/heldout/manifest.csv);
[selection.json](data/heldout/selection.json) has the counts behind each
rule. It also pins CTranslate2's CPU kernels (`CT2_USE_MKL=0`,
`CT2_FORCE_CPU_ISA=AVX2`). Prebuilt CTranslate2 uses Intel MKL on Intel CPUs
and oneDNN on others, and their int8 results differ slightly; that is the
likely cause of the weekly fixture run of 2026-12-28 changing four of the
default engine's 37 transcripts with the same code, weights and decoding
packages as the week before
([before](https://github.com/Abolfazlrwm/sokhan/actions/runs/50783065446),
[after](https://github.com/Abolfazlrwm/sokhan/actions/runs/52287492714)).

Reproduce (the fetch step downloads the test split, about 376 MB):

    python benchmarks/heldout.py select
    python benchmarks/heldout.py fetch
    python benchmarks/benchmark_wer.py --manifest benchmarks/data/heldout/manifest.csv \
        --models small --output /tmp/heldout-small.json

## Speed and memory on CPU

[speed.py](speed.py) joins held-out clips, in manifest order, into one
10-minute recording and runs it through the same steps as
`POST /v1/audio/transcriptions`: streaming decode, windows cut at pauses,
the engine with the product's default settings (CPU int8, beam 5, VAD, word
timestamps for line confidence), merge and post-processing. Per model it
records the load time from disk, seconds of processing per minute of audio
(median of three passes, with the CPU seconds beside it), and the process's
resident memory after loading and at its peak. Each model runs in its own
process, one after the other on the same runner.

The [Speed benchmark](../.github/workflows/benchmark-speed.yml) workflow
runs it on a GitHub runner and records the CPU with the numbers.
CTranslate2 picks its own kernels there, as a deployment on that CPU would;
another CPU gives other numbers. A continuous recording is the cheap case:
Whisper encodes 30-second windows, so many short clips cost more per minute
of audio than one long file.

    python benchmarks/heldout.py fetch
    python benchmarks/speed.py run --model small --out /tmp/speed-small.json

## What is measured

- Engine: faster-whisper, CPU, `int8`, `beam_size=5`, language hint `fa`
- Metric: WER and CER as unit-cost edit distances over words and characters
  ([scoring.py](scoring.py); identical to the jiwer counts of every stored
  session, which the tests replay)
- Normalization v3 (since 1.13): both the reference and the hypothesis go
  through the product's orthographic polish and
  `sokhan.core.persian.normalize_persian`, so Arabic/Persian look-alike
  characters, ZWNJ habits and digit forms cannot create artificial errors,
  and **punctuation is not scored**: every Unicode punctuation mark becomes
  a word boundary. The polish runs without joining clitics written apart
  (`join_clitics=False`, "کرده ایم" stays two words): that rule reached the
  product after v3 was fixed, and it would move word boundaries

Why punctuation left the score: up to v2 `هست؟` against a reference `هست`
counted as a substituted *word*. On the 2026-12-08 session 13 of turbo's 96
word edits were punctuation only, so a model that punctuates was penalised
wherever the crowd-sourced reference did not (22 of the 37 references carry
some punctuation, inconsistently), and the server numbers could not be set
beside the browser benchmark, which already ignored it. Sessions keep the
old figure as `wer_with_punctuation`, and
[rescore.py](rescore.py) re-scores any stored session exactly from its
per-clip transcripts:

    python benchmarks/rescore.py benchmarks/results/archive/20261208-094341-small-medium-large-v3-turbo.json

## Latest results (v3 stack, 37 clips, normalization v3)

Total audio: 169.4 s across 37 clips (3.0–7.2 s each): the 12 original
clips plus 25 from the mirror's held-out `test` split, each reference
verified by listening (issue #29, [extend_fixture.py](extend_fixture.py)).
Decoded on 2026-12-08 with the v3 decode stack described below
(faster-whisper 1.2.1, CTranslate2 4.9.2, CPU int8) and scored with
normalization v3 by `rescore.py`: the transcripts are the archived ones
(`results/archive/20261208-094341-small-medium-large-v3-turbo.json`), only
the scoring changed. `results/results.json` holds this session plus the
pinned default engine's run, and `results/baseline.json` gates against
both.

| Model | Params | WER | 95% CI | CER | WER with punctuation (v2) |
| --- | --- | --- | --- | --- | --- |
| small | 244 M | 65.0% | 57.7–73.3 | 22.6% | 66.9% |
| medium | 769 M | 44.9% | 37.4–52.7 | 13.3% | 49.8% |
| **large-v3-turbo** (default until 1.13) | 809 M | **31.6%** | 25.3–38.3 | **8.8%** | 36.5% |

Every step is real: paired on the same 37 clips, `small` → `medium`
−20.2 points (95 % CI −25.7 to −14.8), `medium` → `large-v3-turbo`
**−13.3 (−19.7 to −7.0)**, `small` → turbo −33.5 (−40.3 to −26.2). A
fresh decode of small, medium and turbo on 2026-12-09 reproduced these
within half a point (64.6%, 44.1%, 31.2%). Wall times are omitted: both
machines were under unrelated load.

The tiny class and Sokhan's own fine-tuned checkpoints have not been
re-measured on the 37 clips; their rows stay in the 12-clip section below
(normalization v2). Persian fine-tunes by other authors are measured in
[their own section](#persian-fine-tunes-on-held-out-clips-measured-2026-12-09),
because the fixture overlaps their training data.

## Training-data overlap (since 1.13)

A checkpoint fine-tuned on Common Voice may have trained on the very
sentences the fixture scores it on: a different speaker reading the same
sentence is still text the decoder has learned to expect. Before a
fine-tune's fixture WER is quoted, [overlap.py](overlap.py) reads only the
text column of each training split (no audio) and records which fixture
sentences it contains, matching after `normalize_for_search`. Both reports
are committed under [results/overlap/](results/overlap/):

| Corpus (pinned commit) | train | validation | test | Fixture sentences found |
| --- | ---: | ---: | ---: | --- |
| [`pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`](https://huggingface.co/datasets/pymmdrza/Common-Voice-Speech-26.0-Persian-Clean) — the fixture's source and Sokhan's training data | 33,452 | 341 | 341 | test only: **37** |
| [`aliyzd95/common_voice_26_0_fa`](https://huggingface.co/datasets/aliyzd95/common_voice_26_0_fa) — another split of the same release | 30,385 | 10,752 | 10,752 | train: 17, validation: 5, test: 14, test and train: 1 |

The two mirrors split Common Voice 26.0 differently. Sokhan's own
fine-tunes never saw a fixture sentence, as the fixture's design assumed.
Any model trained on the second mirror's train or validation split has seen
23 of the 37 sentences, so only the other **14 clips (100 reference
words)** are held out for it:

    python benchmarks/stats.py RESULTS.json \
        --overlap benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json \
        --trained-on train validation

## Persian fine-tunes on held-out clips (measured 2026-12-09)

[`givia/whisper-large-v3-turbo-persian`](https://huggingface.co/givia/whisper-large-v3-turbo-persian)
is a full fine-tune of `large-v3-turbo` on about 260 hours of openly
licensed Persian speech (CC-BY-4.0). Its v3 release trained on the
`aliyzd95` Common Voice train split; v5 (2026-12-07) added the validation
split and restored timestamp prediction. Both were decoded through this
harness, unchanged, CPU int8:

- v3, the public CTranslate2 conversion
  [`MohammadBeigi/faster-whisper-large-v3-turbo-persian-int8`](https://huggingface.co/MohammadBeigi/faster-whisper-large-v3-turbo-persian-int8)
  pinned at `a965a9c3`;
- v5 at `3cec3f6a`, converted with
  [training/convert_ct2.py](../training/convert_ct2.py) (int8; two
  conversions gave byte-identical weights, `model.bin` SHA-256 `b3355f19…`).

On the 14 clips whose sentences neither release trained on:

| Model | WER | 95% CI | CER | Clips with no word edits | Paired vs turbo |
| --- | --- | --- | --- | --- | --- |
| large-v3-turbo (default until 1.13) | 37.0% | 27.7–49.4 | 10.3% | 0/14 | — |
| givia v3 (MohammadBeigi int8) | 28.0% | 17.9–39.5 | 6.5% | 3/14 | −9.0 (−19.1 to +1.0) |
| **givia v5 (Sokhan int8 conversion, the default since 1.13)** | **22.0%** | 13.2–31.5 | **5.5%** | 4/14 | **−15.0 (−25.6 to −5.9)** |

- **v5 is better than the previous default, and the gap is real**: the
  paired interval excludes zero. v5 also beats v3 on the same clips,
  −6.0 points (−12.8 to −1.0). v3's gain is inconclusive on these 14
  clips; on the 19 its own training split did not contain it measures
  21.7% against turbo's 32.6% (−10.9, −18.8 to −3.1).
- **The full-fixture numbers are not results.** On all 37 clips v5 scores
  9.9% and v3 13.7%, but on the 23 sentences v5 trained on it scores 2.5%
  (19 of 23 without a single word edit). That is memorization, which is
  exactly what the overlap check exists to catch.
- **It punctuates.** v5 writes «،», «.» and «؟» itself; under the old
  scoring its full-fixture WER would read 15.6% instead of 9.9%. Turbo
  loses 4.9 points the same way.
- **Same cost.** Both are 809 M-parameter turbo models: the same RAM class
  and, on the same machine, the same wall time as `large-v3-turbo`.
- **Timestamps.** In a 94-second recording run through the product's
  chunking and merge, v5 produced sentence-level segments (1.5–6.4 s); the
  v3 card documents that v3 lost timestamp prediction.

**Other languages (a smoke check, not a benchmark).** Three English
sentences synthesized with the Windows SAPI voice, decoded through the same
harness options: with the language set to `en`, the Persian engine got
every word of all three right, but in lower case for one, upper case for
another and without punctuation (turbo: exact, punctuated). With automatic
detection it labelled one sentence Persian (probability 0.87) and wrote it
in Persian script («پلیز سند می ده میتیگ نوتس…»); turbo detected all three
as English at 0.999. On two Persian fixture clips it detected Persian at
1.00, where turbo gave 0.99 and 0.23. Hence: send English recordings with
language `en`, and use `WHISPER_MODEL_SIZE=large-v3-turbo` for
English-first deployments.

Reproduce (the conversion needs `pip install -r training/requirements-convert.txt`):

    python training/convert_ct2.py \
        givia/whisper-large-v3-turbo-persian@3cec3f6a877694a08c3b0b53f3a04bba940c2e0a \
        models/givia-v5-ct2-int8
    python benchmarks/benchmark_wer.py --models models/givia-v5-ct2-int8 large-v3-turbo \
        --output /tmp/persian.json
    python benchmarks/stats.py /tmp/persian.json --compare /tmp/persian.json \
        --model-a large-v3-turbo --model-b models/givia-v5-ct2-int8 \
        --overlap benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json \
        --trained-on train validation

**Published and made the default (1.13).** The *Publish engine* workflow
converted the same commit on Linux and published it as
[`Abol0pati/whisper-large-v3-turbo-persian-ct2`](https://huggingface.co/Abol0pati/whisper-large-v3-turbo-persian-ct2)
(commit `88ba02d3`, [run](https://github.com/Abolfazlrwm/sokhan/actions/runs/48419711122)):
its `model.bin` is byte-identical to the local conversion measured above,
and decoding the published repository at that commit reproduced every one
of the 37 transcripts. The backend pins that commit (ADR 0009) and the
weekly gate decodes it.

Sessions: `results/archive/20261209-224000-Abol0pati_whisper-large-v3-turbo-persian-ct2@88ba02d39520.json`
(the published engine), `results/archive/20261209-211700-givia_whisper-large-v3-turbo-persian@3cec3f6a8776-ct2-int8.json`
(the local conversion) and `results/archive/20261209-215400-MohammadBeigi_faster-whisper-large-v3-turbo-persian-int8@a965a9c36c1d.json`.
14 clips and 100 words are still a small sample: the intervals are wide,
and no claim about long interviews or noisy meetings follows from them.

## Review flags: which confidence finds the errors? (measured 2026-12-10)

Sokhan marks segments below `LOW_CONFIDENCE_THRESHOLD` for human review.
Up to 1.13 a segment's confidence was faster-whisper's `exp(avg_logprob)`,
which is computed once per 30-second window and copied to every segment of
that window. With the default engine it also never reached the old 0.5
threshold: on this fixture it stayed between 0.84 and 0.97, even on a clip
with 100% WER, so nothing was ever flagged.
[confidence.py](confidence.py) decodes every clip with word timestamps and
compares three signals with the clip's WER
([stored session](results/confidence-2026-12-10.json); default engine, CPU
int8, beam 5):

| Signal | Spearman vs WER, 37 clips | 14 held-out clips |
| --- | --- | --- |
| `exp(avg_logprob)` of the window (up to 1.13) | −0.26 | −0.42 |
| **mean probability of the words** (since 1.14) | **−0.44** | **−0.77** |
| probability of the least likely word | −0.21 | −0.63 |

More negative is better: low confidence should go with high WER. The
held-out clips are the ones whose sentences the engine never trained on
(`stats.held_out_audio`, the [overlap report](results/overlap/aliyzd95-common_voice_26_0_fa.json)).
On them, at the new default threshold of 0.9:

| Signal below 0.9 | Clips with errors flagged | Word errors in flagged clips | Error-free clips flagged |
| --- | --- | --- | --- |
| window `exp(avg_logprob)` | 4 of 10 | 9 of 22 | 1 of 4 |
| mean word probability | 7 of 10 | **17 of 22** | 1 of 4 |

Word timestamps changed the text of none of the 37 clips, nor of the four
windows the pipeline cut from a 106-second recording. They add an
alignment pass per window; on a desktop CPU shared with other work, four
timing comparisons ranged from 21% faster to 20% slower, so the cost could
not be told apart from run-to-run noise. `WHISPER_WORD_CONFIDENCE=false`
skips them and stores the window value instead.

Re-decoding is not bit-identical across processes on CPU: a first run of
this measurement made the same 26 word errors in total, but two borderline
clips came out differently (2 and 3 errors there, 4 and 1 here), and its
correlations were stronger (−0.89 against −0.59 on the held-out clips).
Within one process the decode repeats exactly. The stored session is the
reference; this recomputes every figure above from it (a test does too):

    python benchmarks/confidence.py --analyse benchmarks/results/confidence-2026-12-10.json \
        --overlap benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json \
        --trained-on train validation

## Do word probabilities point at the wrong words? (measured 2026-12-10: no)

Before underlining "uncertain words" in the dashboard, the same script
measured whether a low word probability marks a wrong word
([stored session](results/word-confidence-2026-12-10.json): every decoded
word with its probability, aligned with the scored text and labelled wrong
unless a minimal edit alignment pairs it with the same reference word).
It does not:

| Underline words below | Words underlined, 37 clips | of them wrong | Held-out: underlined | of them wrong |
| --- | --- | --- | --- | --- |
| 0.5 | 7 | 0 | 2 | 0 |
| 0.6 | 16 | 0 | 7 | 0 |
| 0.7 | 28 | 2 | 12 | 2 |
| 0.8 | 44 | 7 | 19 | 6 |

(261 scored words, 21 of them wrong; held out: 98 and 17.) The real
misrecognitions scored 0.67–0.95 («مردم» for «معلومه», «گذارد» for
«گذرد»), and almost every low score belongs to the **first word of a
segment**: 36 of the 37 first words came back at 0, ½, ⅔, ¾ or ⅘, the
mean of a word's tokens when exactly one of them scores about zero, while
the median word scored 0.99 and only 2 of the other 227 words fell below
0.6. That is an artifact of the word alignment, not hesitation. So the
dashboard does not underline words. The line score (the mean of a line's
word probabilities, previous section) keeps the artifact: it pulls a short
correct line down (a correct four-word line scored 0.84 in a real run),
but removing it made the review flags worse on this fixture (at 0.9 the
flagged clips held 19 of the 26 word errors with the first word counted,
4 without it, and 14 at a comparable number of false alarms), so the score
is left as measured. This third decode again ranked clips by word
probability better than by the window value: Spearman −0.45 against −0.31
on all clips, −0.89 against −0.59 on the held-out ones.

## 12-clip results (v3 stack, measured 2026-11-27, normalization v2)

These rows score punctuation as part of the word (normalization v2), like
every session before 1.13; `python benchmarks/rescore.py <archived session>`
prints any of them under the current rules.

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
| **large-v3-turbo** (then the default) | 809 M | **40.0%** | 29.5–54.7 | **10.2%** | 84.5 s |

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
every clip, the versions of faster-whisper, CTranslate2, PyAV and NumPy, the
Python version, the platform, the git commit and, per run, the commit of the
weights it loaded (pin one with `--models org/name@<commit>`), so a later
run can prove it measured the same inputs with the same stack. The session
file is rewritten after every model, so a crash in a slow model keeps the
runs that finished.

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
own sweep harness agreed under the v1-style normalization it used then:

    python benchmarks/tune_decode.py --models small --beams 1 5

measured 79.3% for both beam widths (since 1.13 the sweep scores with
`scoring.py`, so its figures follow normalization v3). Greedy stays the demo's decode: it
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

[results/baseline.json](results/baseline.json) records the numbers for
`small`, `medium`, `large-v3-turbo` and the default engine at its pinned
commit under normalization v3; the weekly benchmark workflow runs all four
against it with a +2.0-point tolerance. The default engine's full-fixture
figure (9.9%) is inflated by training overlap; in the gate it is only
compared with itself.
If you change the decode stack or the polish module, regenerate the
baseline with the same command so the gate compares apples to apples
(a change of the scoring alone only needs `rescore.py`). A polish rule that
only places ZWNJs — `normalize_persian` removes them — leaves every score
unchanged, and the scoring tests prove it by replaying the stored sessions:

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
The Persian checkpoint's training data is not published, so the
[overlap check](#training-data-overlap-since-113) cannot rule out that it
saw fixture sentences. On the 14 clips held out from the public Common
Voice training splits it scores **27.7%** (95% CI 17.3–39.7) against 81.2%
(66.0–101.1) for multilingual small, a paired −53.5 points (−71.0 to
−35.6); on the other 23 clips, 14.6% against 70.1%. Quote the held-out
figure. The server table uses a different decoder and its own text
normalization; this is not a head-to-head comparison with it.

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

