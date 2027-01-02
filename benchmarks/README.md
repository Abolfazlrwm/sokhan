# Benchmarks

Every accuracy and speed number Sokhan publishes comes from a workflow in
this repository, run on public audio, and can be run again. There are two
test sets:

- the **held-out Common Voice set**: 500 clips whose speakers and sentences
  the Whisper engine's published training data does not contain (TinyASR's
  is not fully published, see below). The accuracy numbers in the main
  README come from it;
- the **fixture**: 37 clips in `data/`, references checked by listening. The
  Whisper engine trained on 23 of its sentences, so the fixture only guards
  against regressions.

Measurements made before the held-out set, most of them local runs, are in
[HISTORY.md](HISTORY.md): a record, not current claims.

## Held-out Common Voice set

Results of the [Held-out benchmark](../.github/workflows/benchmark-heldout.yml)
workflow on #186 at `c5a7cf0`
([run 52965266447](https://github.com/Abolfazlrwm/sokhan/actions/runs/52965266447),
2026-12-31): 500 clips, 2,499.78 seconds of audio, 3,421 reference words.
Lower is better; the intervals are 95% bootstrap intervals over clips.

| Engine | WER | 95% interval | CER | Clips without a word error |
| --- | ---: | ---: | ---: | ---: |
| Default: TinyASR `fa` at `0b8ad96` | 10.87% | 9.41–12.35 | 2.58% | 317 |
| Whisper: `Abol0pati/whisper-large-v3-turbo-persian-ct2` at `88ba02d3` | 13.83% | 12.06–15.60 | 3.83% | 281 |
| TinyASR `en-fa` at `0b8ad96` | 13.77% | 12.05–15.40 | 3.65% | 280 |
| `large-v3-turbo` | 35.31% | 32.58–38.37 | 12.53% | 103 |
| `medium` | 45.60% | 43.08–48.23 | 15.09% | 59 |
| `small` | 71.44% | 68.73–74.11 | 25.12% | 8 |

Paired on the same clips, each engine's WER minus the Whisper engine's:
TinyASR `fa` -2.95 points (-4.21 to -1.66), TinyASR `en-fa` -0.06 (-1.59 to
1.47), `large-v3-turbo` +21.48 (19.27 to 23.91), `medium` +31.77 (29.52 to
33.99), `small` +57.61 (54.91 to 60.06). Per-clip transcripts and provenance
are in [results/heldout/2026-12-31.json](results/heldout/2026-12-31.json);
the previous run, on `main` at `d252260`
([run 52832979658](https://github.com/Abolfazlrwm/sokhan/actions/runs/52832979658),
2026-12-30), is in [results/heldout/2026-12-30.json](results/heldout/2026-12-30.json).
OpenAI does not publish the training data of the multilingual models, so
they may have seen these clips.

### TinyASR

[TinyASR](https://github.com/dkaraush/tinyasr) (Apache-2.0) ships int4
Zipformer language packs with a Rust library: `fa` for Persian
(35,815,690 bytes gzipped) and `en-fa` for English with Persian
(30,111,631 bytes). The workflow builds the library from
`dkaraush/tinyasr` at `c2e03f2`, downloads the packs from
[`TelegramMessenger/TinyASR`](https://huggingface.co/TelegramMessenger/TinyASR)
at `0b8ad96`, and decodes the same 16 kHz audio the Whisper engines get,
with the library's own defaults for a recorded file: beam 4 and its
built-in Silero VAD. Each run records the library commit, its API version,
rustc and the SHA-256 of both downloaded files. The wall times in the
accuracy run are not a speed comparison: the packs ran on different CPUs.

TinyASR's card says its models were trained primarily on YODAS v3 and does
not list the rest of their training data, so whether they saw these Common
Voice clips cannot be checked; rule 2 below already drops sentences found
in the Persian part of YODAS2. In this run `fa` decoded on an AMD EPYC 9V74
(AVX-512 VNNI) and `en-fa` on an AMD EPYC 7763 (AVX2). In a second run of
the workflow on #186
([run 52979739868](https://github.com/Abolfazlrwm/sokhan/actions/runs/52979739868))
`en-fa` decoded on an AMD EPYC 9V74 and gave the same 500 transcripts, so
TinyASR's AVX2 and AVX-512 kernels agreed on this set; `fa` ran on the same
CPU model both times, also with the same transcripts.

#### Compare the packs

    python benchmarks/pack_lab.py

This replays [the saved CI transcripts](results/heldout/2026-12-31.json)
without downloading audio or loading either model. It checks the recorded
fixture hashes, matches every clip to the manifest and re-scores each raw
hypothesis. Missing clips, duplicates and changed scores stop the report.
WER, CER and their differences (`en-fa` minus `fa`) are exact fractions,
not percentages. Intervals use the existing 95% clip bootstrap with 2,000
samples and seed 1403; the difference resamples matching clips together.
The results apply to Persian read speech, not English or mixed speech.

The speed workflow also runs both packs in separate processes on the same
runner. Its artifact contains the speed session and a combined report.
To reproduce the latter from the downloaded session:

    python benchmarks/pack_lab.py --speed speed-session.json

The review signal compares the two raw hypotheses after NFKC, case and
Persian letter/digit folding, ignoring spacing, punctuation and marks. It
flags a whole clip if the strings differ. A positive reference outcome means
at least one word edit in the Persian run. The report counts misses and false
alarms and bootstraps precision and recall over clips. This is not a word
confidence score. It does not validate alignment of longer recordings or
measure browser playback. Both models can make the same mistake.

The workflow adds `--repack` after the speed measurements. It reads only
the verified Persian gzip already in the runner cache, tries gzip level 9
and XZ preset 6 and checks the decompressed bytes against the original.
These are transfer sizes, not RAM savings or smaller networks. The browser
uses gzip, not XZ. No repacked weights are distributed.

The combined report checks pack and VAD hashes, library commit, beam and
thread count. It uses the median of three wall times in nanoseconds and the
exact WAV frame count, not the rounded summary table. Peak RSS in KiB covers
the whole process. Compressed pack bytes exclude the shared VAD, reported
separately. The recording is for throughput, not the source of the accuracy
scores. The two runs have separate provenance.

### How the set is built

[heldout.py](heldout.py) draws it from the test split of the Common Voice
26.0 mirror whose train and validation splits the Whisper engine trained on
(`aliyzd95/common_voice_26_0_fa` at `842a5820`), by rules fixed before any
model ran on it:

1. the clip's speaker (`client_id`) is in neither of those splits;
2. the clip's sentence, after `normalize_for_search`, occurs in none of the
   text sources on the engine's model card (FLEURS fa_ir, Neyshekar,
   Mana-TTS, the Persian part of YODAS2, the same Common Voice mirror);
3. one clip per speaker, so a few prolific speakers cannot dominate the
   score and the clip-level bootstrap stays meaningful;
4. the first 500 clips in SHA-256 order of their file names.

Of the 10,752 test clips, none had a speaker from the training splits and
551 had a sentence found in a text source; 10,201 clips from 2,830 speakers
remained. [selection.json](data/heldout/selection.json) has these counts and
the pinned commit of every source.

Not checked: the YouTube subtitles in givia's training data are not public.
The references are Common Voice's validated sentences as published; unlike
the fixture's, they were not checked by listening. The clips are short read
sentences, so the set says nothing about long, conversational or noisy
recordings (#61).

The mirror Sokhan's own fine-tunes trained on
(`pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`) is not a filter. It is a
cleaned subset whose train split holds most of these test sentences (a first
selection that excluded them kept 1,426 of 10,752 clips, mostly ones its
cleaning had dropped), so filtering on it would skew the set. Those
fine-tunes can be scored on the clips they never saw with
`overlap.py --manifest benchmarks/data/heldout/manifest.csv` and
`stats.py --overlap`.

### The same result on another CPU

Prebuilt CTranslate2 uses Intel MKL on Intel CPUs and oneDNN on others, and
their int8 results differ slightly. Before the workflows pinned the kernels,
the weekly fixture run of 2026-12-28 changed four of the Whisper engine's 37
transcripts with the same code, weights and decoding packages as the week
before ([before](https://github.com/Abolfazlrwm/sokhan/actions/runs/50783065446),
[after](https://github.com/Abolfazlrwm/sokhan/actions/runs/52287492714)),
most likely because the runner had a different CPU. Both benchmark workflows
now set `CT2_USE_MKL=0` and `CT2_FORCE_CPU_ISA=AVX2`. In the 2026-12-30 run
on `main` and an earlier full run on #148
([run 52813841584](https://github.com/Abolfazlrwm/sokhan/actions/runs/52813841584))
every engine ran on two different CPU models, three of them across AMD and
Intel. The Whisper engine produced the same 500 transcripts in both; for the
others, up to 5 transcripts differed and the word-error totals by at most 1.

The pinned kernels do not make the results identical everywhere. In the
2026-12-31 run above, with the same code paths, packages and settings as
on 2026-12-30, the Whisper engine ran on an AMD EPYC 7763 instead of an
Intel Xeon Platinum 8370C: 46 of its 500 transcripts differed, and its WER
was 13.83% instead of 13.97%. For the other Whisper engines 494 to 499
transcripts were the same, including `small`, which ran on the same CPU
model both times. The cause has not been isolated; one candidate is Silero
VAD, whose ONNX Runtime kernels are chosen per CPU and are not pinned. A
difference of this size moves the Whisper engine's WER by tenths of a
point, well inside its interval.

The weekly run fails if an engine's WER rises more than one point above
[results/heldout/baseline.json](results/heldout/baseline.json), and if the
rebuilt selection differs from the committed
[manifest](data/heldout/manifest.csv).

### Reproduce

The fetch step downloads the test split, about 376 MB:

    python benchmarks/heldout.py select
    python benchmarks/heldout.py fetch
    python benchmarks/benchmark_wer.py --manifest benchmarks/data/heldout/manifest.csv \
        --models small --output /tmp/heldout-small.json

A TinyASR pack needs the library built with its C API, which
`backend/scripts/build_tinyasr.sh` does as the workflow and the API image
do, and `TINYASR_LIBRARY` pointing at it:

    sh backend/scripts/build_tinyasr.sh /tmp/tinyasr
    TINYASR_LIBRARY=/tmp/tinyasr/target/release/libtinyasr.so python benchmarks/benchmark_wer.py \
        --manifest benchmarks/data/heldout/manifest.csv \
        --models tinyasr:fa@0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239

## Speed and memory on CPU

[speed.py](speed.py) joins held-out clips, in manifest order, into one
10-minute recording and runs it through the same steps as
`POST /v1/audio/transcriptions`: streaming decode, windows cut at pauses,
the engine with the product's default settings (CPU int8, beam 5, VAD, word
timestamps for line confidence; TinyASR with beam 4 and its own VAD), merge
and post-processing. Each model runs in its own process, one after the
other on the same runner.

Three runs of the [Speed benchmark](../.github/workflows/benchmark-speed.yml)
workflow on GitHub runners with 4 vCPUs, recording of 601.03 seconds from 121
clips, median of three passes:

| Runner CPU | Engine | Load (s) | Seconds per audio minute | CPU seconds per audio minute | Resident after load (MB) | Peak resident (MB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Intel Xeon Platinum 8573C, `main` ([run](https://github.com/Abolfazlrwm/sokhan/actions/runs/52838729959)) | Whisper | 0.78 | 24.01 | 53.10 | 1741.4 | 2126.8 |
| | `small` | 0.84 | 17.71 | 37.88 | 819.6 | 1593.9 |
| AMD EPYC 7763, #149 ([run](https://github.com/Abolfazlrwm/sokhan/actions/runs/52833208720)) | Whisper | 0.67 | 33.59 | 118.85 | 1011.8 | 1389.3 |
| | `small` | 0.78 | 22.06 | 70.57 | 604.7 | 1602.7 |
| AMD EPYC 7763, #187 ([run](https://github.com/Abolfazlrwm/sokhan/actions/runs/52969743570)) | Whisper | 0.58 | 33.52 | 117.33 | 1011.1 | 1389.4 |
| | `small` | 0.80 | 22.74 | 73.12 | 604.1 | 1721.2 |
| | TinyASR `fa` (default) | 0.24 | 2.66 | 8.14 | 177.4 | 308.3 |

The kernels are not pinned here, so each runner shows what a deployment on
that CPU would get. On Intel, CTranslate2 uses MKL, which pre-packs the
weight matrices at load time by default (`CT2_PACKED_GEMM`); that is the
likely reason for the larger resident memory there. Every pass and the
provenance are in [results/speed/](results/speed/). A continuous recording is
the cheap case: Whisper encodes 30-second windows, so many short clips cost
more per minute of audio than one long file. TinyASR decoded on the 4 vCPUs
(`threads` 4); its memory is the whole Python process, engine included.

    python benchmarks/heldout.py fetch
    python benchmarks/speed.py run --model small --out /tmp/speed-small.json
    sh backend/scripts/build_tinyasr.sh /tmp/tinyasr
    TINYASR_LIBRARY=/tmp/tinyasr/target/release/libtinyasr.so python benchmarks/speed.py run \
        --model tinyasr:fa@0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239 --out /tmp/speed-tinyasr.json

## Long recordings and babble

Issue #61 needs consented recordings of voice notes, interviews and noisy
meetings. Until they exist, [conditions.py](conditions.py) builds three
conditions from the held-out clips and runs each through the same steps as
`POST /v1/audio/transcriptions` with the product's default settings,
post-processing included. The clean figure here is therefore not the one
in the table above, which decodes with `benchmark_wer.py`.

- **clean**: each clip as its own file, the way a short voice note arrives,
  also split by clip length.
- **long**: the clips joined in manifest order into recordings of about 10
  minutes, each transcribed as one file, so the windows are cut at pauses
  and merged. A recording's transcript is aligned with its joined
  references, and the clean transcripts of the same clips are joined and
  aligned the same way, so the paired difference measures the long-file
  path and not the scoring. An inserted word counts against the clip
  before it. The interval resamples 30-second windows rather than clips,
  because errors around a window boundary are not independent.
- **babble**: each clip mixed with four overlapping voices taken from
  other held-out clips (one clip per speaker, so never the same voice), at
  20, 10, 5 and 0 dB, with the SNR measured over the clip's speech. The
  voices depend only on the clip's name, so every level mixes in the same
  babble.

The clips are read sentences with their own pauses between them, and the
babble is synthetic: these runs show where the product starts to fail, not
how it does on a real interview or meeting. The
[Conditions benchmark](../.github/workflows/benchmark-conditions.yml)
workflow runs each condition in its own job and pairs it with the clean
run.

Two runs of the workflow, both on the 500 held-out clips (2,499.78
seconds, 3,421 reference words) with each condition in its own job:

- **Whisper**, the Persian fine-tune at `88ba02d3` (`ENGINE=whisper`), on
  `main` at `13698f9`
  ([run 52914272812](https://github.com/Abolfazlrwm/sokhan/actions/runs/52914272812),
  2026-12-31), with the CTranslate2 kernels pinned as in the held-out run.
- **TinyASR**, the `fa` pack at `0b8ad96c` (`ENGINE=tinyasr`), its library
  at `c2e03f2`, on #188
  ([run 53031050861](https://github.com/Abolfazlrwm/sokhan/actions/runs/53031050861),
  2026-12-31).

| Condition | Engine | WER | 95% interval | CER | Paired difference from clean, points (95% interval) |
| --- | --- | ---: | ---: | ---: | ---: |
| Clean, each clip its own file | Whisper | 13.65% | 11.90–15.42 | 3.80% | |
| | TinyASR | 10.87% | 9.41–12.35 | 2.58% | |
| Babble at 20 dB | Whisper | 18.80% | 16.85–20.88 | 6.33% | +5.14 (+3.82 to +6.52) |
| | TinyASR | 14.56% | 12.86–16.42 | 4.95% | +3.68 (+2.60 to +4.83) |
| Babble at 10 dB | Whisper | 35.22% | 32.08–38.31 | 17.72% | +21.57 (+18.93 to +24.27) |
| | TinyASR | 26.86% | 24.17–29.54 | 14.94% | +15.99 (+13.54 to +18.43) |
| Babble at 5 dB | Whisper | 56.56% | 52.58–60.70 | 35.14% | +42.91 (+39.15 to +46.66) |
| | TinyASR | 49.78% | 46.20–53.32 | 37.01% | +38.91 (+35.47 to +42.36) |
| Babble at 0 dB | Whisper | 95.26% | 90.86–99.58 | 67.49% | +81.61 (+77.28 to +86.06) |
| | TinyASR | 81.82% | 78.65–84.70 | 71.41% | +70.94 (+67.79 to +73.99) |

Joined into five recordings, the clips were cut into 101
windows, every one at a pause; 15 of those pauses fell inside a clip's
speech rather than between clips. The windows come before the engine, so
both runs decoded the same ones. Scored per recording, Whisper's WER was
14.94% (13.46–16.52, resampling windows) against 13.62% for its clean
transcripts of the same clips joined and scored the same way: the
long-file path adds 1.32 points (+0.23 to +2.46). The same job on #156, on
another CPU model, produced the same five transcripts. TinyASR's WER was
11.78% (10.56–13.13) against 10.87%, 0.91 points more (+0.18 to +1.63). A
second run of the workflow on #188
([run 53033851709](https://github.com/Abolfazlrwm/sokhan/actions/runs/53033851709)),
with five of the six jobs on other CPU models, gave TinyASR's same
transcripts for every clip and recording.

| Clean clips by length | Clips | Words | Whisper WER | 95% interval | TinyASR WER | 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Under 3 s | 34 | 95 | 22.11% | 10.53–35.62 | 23.16% | 11.70–36.46 |
| 3 to 5 s | 262 | 1,323 | 13.23% | 10.83–15.56 | 10.66% | 8.41–12.86 |
| 5 to 7 s | 134 | 1,174 | 14.40% | 11.07–17.74 | 9.97% | 7.63–12.31 |
| 7 s and longer | 70 | 829 | 12.30% | 8.85–16.27 | 11.10% | 8.16–14.27 |

Competing voices are the weak point of both engines. TinyASR's WER is the
lower one at every level, though the intervals overlap at 5 dB, and the
two fail differently: at 5 and 0 dB TinyASR returned no text for 114 and
245 of the 500 clips, while Whisper wrote more words than the references
hold (3,751 and 3,844 against 3,421). A clip with no text counts every one
of its characters as an error, while a wrong word usually still matches
some letters of the right one, which is why TinyASR's CER is the higher
one at those two levels. Decoding long files instead of single sentences
costs 1.32 points with Whisper and 0.91 with TinyASR. Clips under three
seconds score worst with both, but 34 clips (95 words) are too few to say
by how much.

For TinyASR the clean figure is also the held-out one: after normalization
its 500 transcripts match those of `benchmark_wer.py` in the held-out run,
so the product's post-processing changed only punctuation and spacing,
which the scoring drops. Per-clip transcripts and provenance are in
[results/conditions/2026-12-31.json](results/conditions/2026-12-31.json)
(Whisper) and
[results/conditions/2026-12-31-tinyasr.json](results/conditions/2026-12-31-tinyasr.json).

    python benchmarks/heldout.py fetch
    python benchmarks/conditions.py run --condition clean --model small --out /tmp/clean.json
    python benchmarks/conditions.py run --condition babble --snr 10 --model small \
        --out /tmp/babble-10.json
    python benchmarks/conditions.py report /tmp/clean.json /tmp/babble-10.json \
        --out /tmp/conditions.json

For TinyASR, build the library as for the speed benchmark, set
`TINYASR_LIBRARY` and pass `--model tinyasr:fa@0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239`.

## Scoring

- **WER and CER** are unit-cost edit distances (substitutions, deletions,
  insertions) over words and characters ([scoring.py](scoring.py)). Each
  clip is aligned on its own; the edits are summed over all clips and
  divided by the total reference words or characters.
- **Normalization v3** applies to reference and hypothesis alike: the
  product's orthographic polish without clitic joining, then
  `normalize_persian` (Arabic look-alikes, ZWNJ, tatweel, digit forms), then
  every Unicode punctuation mark becomes a space, so punctuation is not
  scored. The polish is product code: the tests re-score every stored
  session and fail if a change to it moves a number.
  v3 is not idempotent in one case: a suffix written after punctuation
  ("آیا، تر") stays a word of its own in one pass and joins the previous
  word in a second, once the comma is gone. Sessions are scored in one pass
  from the raw transcript and re-scored from it, so the stored numbers are
  exact; a later version should strip punctuation before the polish.
- **Intervals** are 95% percentile bootstraps over clips, 2,000 resamples
  with a fixed seed ([stats.py](stats.py)); the difference between two
  engines is resampled over the clips they share.
- **Provenance**: every session records the SHA-256 of the manifest and the
  clips, the package versions, Python, the platform, the CPU model and its
  vector extensions, the CTranslate2 kernel settings, the git commit and the
  commit of the weights it loaded.

Decoding of the Whisper engines mirrors the product's: CPU int8, beam 5,
VAD filter, no initial prompt, and one deterministic retry when a
forced-Persian decode comes back in another script. TinyASR decodes with
its own defaults for a recorded file, as the product does: beam 4 and its
built-in Silero VAD. Changing the scoring or the decoding changes
the protocol: it goes into the CHANGELOG, and [rescore.py](rescore.py)
re-scores stored sessions under new scoring rules without decoding again.

## The 37-clip fixture and the weekly gate

The fixture's clips and references are in [data/](data/).
[overlap.py](overlap.py) records which fixture sentences a training corpus
contains ([results/overlap/](results/overlap/)): the Whisper engine trained
on a split that holds 23 of the 37, so its fixture WER says little about its
accuracy, and TinyASR's training data cannot be checked. The weekly
[fixture gate](../.github/workflows/benchmark.yml) decodes the fixture with
five engines and fails when one gets more than two WER points worse than
[results/baseline.json](results/baseline.json); it guards engine and
dependency upgrades. TinyASR's `fa` pack entered the baseline with a run
of the workflow on #189
([run 53035366521](https://github.com/Abolfazlrwm/sokhan/actions/runs/53035366521)):
10.27% (5.79–15.16) on the 37 clips.

## Telegram bot accuracy

[Run 53207367275](https://github.com/Abolfazlrwm/sokhan/actions/runs/53207367275),
2027-01-01 · [transcripts, settings and counts](results/bot-37-2027-01-01.json).
The live bot made **22 word edits in 100 words** on 14 short Persian
recordings, one fewer than the CPU control. The paired intervals include
zero. This sample does not establish a winner or show equivalence.
The other 23 recordings match train or validation sentences and do not
enter the table. These are read sentences, not Telegram voice messages.

| On the 14 held-out clips | WER (95% interval) | CER (95% interval) |
| --- | --- | --- |
| ZeroGPU, `int8_float16` | 22/100 (12/91 to 5/16) | 27/474 (15/436 to 19/235) |
| CPU, `int8` | 23/100 (7/51 to 1/3) | 28/474 (18/517 to 45/523) |
| GPU minus CPU, paired | −1/100 (−9/95 to 6/107) | −1/474 (−3/148 to 1/86) |

Rates and bootstrap endpoints are fractions, not percentages. The text
matched after normalization on 11 of the 14 clips. In the other three,
GPU added two word edits on «اندازت», saved three on «اینکارو» versus
«این کار رو», and tied on the sentence about France. A different word
boundary can move this score without changing the meaning.

Both runs used source `180839b`, weights `88ba02d3` and identical decoded
samples. The devices were an NVIDIA RTX PRO 6000 Blackwell MIG partition
and an Intel Xeon Platinum 8573C. Python and NumPy versions differed;
this compares deployments, not an isolated change of arithmetic precision.

    python benchmarks/bot_accuracy.py verify benchmarks/results/bot-37-2027-01-01.json

Run [Bot accuracy](../.github/workflows/benchmark-bot.yml) manually on main
once [Bot Space](../.github/workflows/bot-space.yml) has deployed. The CPU
job runs first. The live Space then requests one 90-second ZeroGPU slot for
all 37 recordings. That is a reservation, not a measured time. The endpoint
accepts only the fingerprint of the bundled CC0 fixture, not uploads. Each
recording goes through its own window, VAD, Whisper decode, merge and text
polish. No reference text goes to the decoder. This measures the text path,
not Telegram compression, message delivery or subtitle timing.

The CPU control uses the same pinned Whisper weights, word timestamps and
post-processing as the bot, **not** the weekly gate's raw transcripts.
[bot_accuracy.py](bot_accuracy.py) checks the WAV and decoded sample hashes,
engine versions and settings before pairing by filename. Silence counts as
deletions. The primary result excludes the train and validation matches in
[the overlap scan](results/overlap/aliyzd95-common_voice_26_0_fa.json).
The full fixture includes 23 matching sentences and is only a diagnostic.
Both WER and CER use the scoring rules above, including paired intervals for
GPU minus CPU. To verify the downloaded artifact without a model or token:

    python benchmarks/bot_accuracy.py verify bot-37.json

### Simulated voice notes

Choose `voice` in [Bot accuracy](../.github/workflows/benchmark-bot.yml).
The Space processes all 37 public recordings in one allocation, interleaved
by source. The same 14 outside the train and validation matches are scored.
The other 23 stay in the artifact for inspection. No Telegram account,
recording from a user or physical microphone participates in this test.

- **WAV**: the bot's mono 16 kHz samples from the original recording.
- **Opus**: encode those samples in Ogg with libopus, mono, VoIP mode, VBR
  targeting 24 kbit/s, then decode through the bot. The bitrate is a test
  choice, not a claim about Telegram clients.
- **Hiss**: before the same encode, add white Gaussian noise at 10 dB SNR
  over the full clip. NumPy PCG64 uses the first 64 bits of the WAV SHA-256.
- **Band**: instead of adding noise, keep only the 300–3400 Hz FFT bins
  before encoding. This isolates loss of bandwidth, not room acoustics.

Signals exceeding full scale are attenuated as a whole. The comparisons
pair Opus with WAV, then hiss and band separately with Opus. WER and CER
use the same normalization and paired intervals as above. The Opus views
use the same decode: compare raw and reading text with the first reply.
The scorer counts a clip as flagged if any segment falls below the existing
threshold. This does not test word localization or calibrate probabilities.

    python benchmarks/bot_voice.py verify voice.json

## Browser demo accuracy

Measured on 2027-01-01 by the
[Browser ASR benchmark](../.github/workflows/browser-asr.yml) workflow on
#190, against the checkout served the way it is published
([run 53084205390](https://github.com/Abolfazlrwm/sokhan/actions/runs/53084205390)).
The three models ran one after the other in headless Chromium 161 on
CPU/WASM, with the same 37 short recordings (169.39 seconds, 265 reference
words) and the browser scoring rules; the runner captured the displayed
transcript after each real worker reply. Decoding time leaves out
downloading and loading the model.

| Browser model | Word edits | Corpus WER (95% bootstrap CI) | Clips with no word edits | Decoding time, 37 clips |
| --- | ---: | ---: | ---: | ---: |
| TinyASR `fa` (default) | 34 | 12.83% (7.41–18.85) | 21/37 | 20.54 s |
| Persian-tuned Whisper base | 52 | 19.62% (13.67–25.68) | 13/37 | 112.19 s |
| Multilingual small | 197 | 74.34% (66.29–83.20) | 0/37 | 416.05 s |

Paired on the same clips, TinyASR scored 6.79 points below the Persian base
(95% interval -12.15 to -1.84), with fewer edits on 13 clips and more on 4.
No model returned an empty transcript. Neither TinyASR's nor the Persian
checkpoint's training data is fully published, so the
[overlap check](#the-37-clip-fixture-and-the-weekly-gate) cannot rule out
that they saw fixture sentences. On the 14 clips held out from the public
Common Voice training splits, TinyASR scored **22.77%** (12.04–34.78), the
Persian base **27.72%** (17.31–39.73) and multilingual small 81.19%
(66.02–101.12); the paired difference between the first two, -4.95 points
(-13.04 to 2.08), is not settled by 14 clips. On the other 23 clips: 6.71%
against 14.63%. Quote the held-out figures.

The WebAssembly build's transcripts had the same letters as the server
library's fixture run ([results/results.json](results/results.json)) on 34
of the 37 clips; the three others differ in one word each. The page
resamples every recording through the Web Audio API, so the two did not
necessarily decode the same samples. These are normalized **word** errors,
not punctuation scores or a measure of accuracy on noisy meetings, and the
server tables use their own text normalization.

In the live run of 2026-12-08 (Chromium 159,
[run 48157323078](https://github.com/Abolfazlrwm/sokhan/actions/runs/48157323078))
the Persian base also made 52 edits in total and small 197; that run is in
[results/browser-live-37.json](results/browser-live-37.json) and feeds the
listening page.

    python benchmarks/stats.py benchmarks/results/browser-37-2027-01-01.json
    python benchmarks/stats.py benchmarks/results/browser-37-2027-01-01.json \
        --overlap benchmarks/results/overlap/aliyzd95-common_voice_26_0_fa.json \
        --trained-on train validation \
        --compare benchmarks/results/browser-37-2027-01-01.json \
        --model-a armantee/whisper-base-persian-onnx --model-b tinyasr-fa

[All references and the three model outputs](results/browser-37-2027-01-01.json) ·
[Listen and compare each clip (2026-12-08 run)](https://abolfazlrwm.github.io/sokhan/listen/).

For an offline presentation, run `python benchmarks/listening_report.py benchmarks/listen.html`
from the checkout and open the generated page. It uses the WAVs under `benchmarks/data/`;
no web server, model download or API token is needed. The build verifies the fixture
fingerprint and pairs rows by recording, not by array position.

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

## Data attribution

- Held-out set: Mozilla Common Voice 26.0, Persian (fa),
  [CC0](https://creativecommons.org/publicdomain/zero/1.0/), test split of
  the mirror `aliyzd95/common_voice_26_0_fa` (commit `842a5820`, which
  declares no licence of its own). The audio is downloaded when the
  benchmark runs and is not stored in this repository.
- Fixture: Mozilla Common Voice 26.0, Persian (fa), CC0, via the mirror
  `pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`. 12 clips sampled with a
  fixed seed (`random.seed(7)`) from the 96 test rows whose audio shipped in
  that mirror; 25 more (`clips/cv_fa_test_*.wav`, named by audio SHA-256)
  sampled from its `test` split by `extend_fixture.py --seed 42` and checked
  by listening on 2026-12-08.
- The overlap checks read only the text of the datasets on the Whisper
  engine's model card: `google/fleurs`, `shekar-ai/Neyshekar`,
  `MahtaFetrat/Mana-TTS` and `espnet/yodas2`.
