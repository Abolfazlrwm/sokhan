# Persian Whisper fine-tuning

A runnable pipeline that adapts a Whisper checkpoint to Persian speech and
converts it back into the faster-whisper format Sokhan serves.

**Status: run end to end on CPU and on a free GPU.** The chain
`prepare → LoRA train → merge → CTranslate2 convert` passes on CPU
(`whisper-tiny`, 8 synthetic clips, a few seconds per epoch). On 2026-11-15
it ran on real Persian data, 518 Common Voice (fa) clips or 45 minutes:
trained, converted, served through faster-whisper and benchmarked, with no
WER gain at that scale (the rows are in `benchmarks/HISTORY.md`). Run
`python training/smoke_test.py` to check the chain on your machine before
a real run.

## What exists today

| file | purpose |
| --- | --- |
| `prepare_common_voice.py` | filters a Common Voice (fa) release into a training manifest (JSONL) |
| `train_whisper_lora.py` | LoRA fine-tune of a Whisper checkpoint with epoch-wise Persian WER evaluation |
| `smoke_test.py` | one-command CPU verification of the whole chain, no GPU needed |
| `finetune_fa_colab.ipynb` | one-click Google Colab notebook: data → train → convert → download, on a free T4 |
| `requirements.txt` | the training-only dependency set |

## No GPU? Train on a free one

You do not need your own GPU. Verified options (2026-11):

| platform | free allotment | hardware | notes |
| --- | --- | --- | --- |
| Google Colab (free) | dynamic quota, not published | T4 16 GB | fastest to start; sessions can stop at ~12 h / idle timeouts |
| Kaggle Notebooks | ~30 GPU-hours/week, published | P100 or 2×T4 | most predictable; 12 h sessions; works with the same notebook |
| Lightning AI Studio | ~15 free credits/month (~22 T4 h) | T4 | notebook UX closest to Colab |

Details and tips: [docs/free-gpu.md](../docs/free-gpu.md). The Colab notebook
also runs on Kaggle: upload it there and select a GPU accelerator.

## Why LoRA

Full fine-tuning of `whisper-small` (~244 M parameters) in fp32 needs memory
most self-hosters do not have. LoRA freezes the base weights and trains small
rank-decomposed adapters on the attention projections instead, which brings
the memory requirement down to a single consumer GPU (8–16 GB) while keeping
the model convertible back to a dense checkpoint. A free T4's 16 GB is enough.

## The loop, end to end

1. **Data.** The Colab notebook (cell 5) streams the *train* split of
   `pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`, a public CC-0
   parquet subset of Persian Common Voice (cv-corpus-26.0), the release the
   benchmark fixture comes from. It needs no account, token or gating.

   This mirror's train split holds most of the sentences of the held-out
   benchmark set, which is built against a different mirror
   (`benchmarks/heldout.py`). Score a model trained here on the held-out
   clips it never saw: `overlap.py --manifest
   benchmarks/data/heldout/manifest.csv` and `stats.py --overlap`.

   Do **not** use `mozilla-foundation/common_voice_17_0` any more: verified
   2026-11-15, its repo no longer ships data files, and script-based loaders
   are unsupported since `datasets` 3.

   For offline Common Voice releases (tsv + clips on disk) the preparer
   still works and keeps clips with community consensus (two or more
   up-votes, no down-votes) and sane durations:

   ```bash
   python training/prepare_common_voice.py \
       --cv-root ~/datasets/cv-corpus-XX.X-YYYY-MM-DD/fa \
       --output training/data/cv-fa/manifest.jsonl \
       --max-hours 100
   ```

   Real Common Voice releases ship no `duration` column, so the script reads
   the audio headers with soundfile instead of decoding the files.

   **No evaluation leakage.** `validated.tsv` also lists every clip of
   Common Voice's official `test`/`dev` splits. When `test.tsv`/`dev.tsv`
   sit next to it, the preparer drops their clips, *every* clip of their
   speakers and every recording of their sentences (spelling-insensitive),
   so the official splits stay a clean evaluation set
   (`--allow-eval-overlap` disables the guard). `--max-per-sentence`
   (default 2) caps how often one prompt enters the manifest, and every
   record keeps its `client_id` for the speaker-disjoint eval split below.

2. **Train.** LoRA adapters on `q_proj`/`v_proj` of `openai/whisper-small`.
   The in-loop eval set holds out *whole speakers* (`--eval-fraction`,
   default 2 %) in an order fixed by `--seed` (default 1403), which also
   seeds shuffling and initialisation, so reruns are reproducible and the
   eval WER is not measured on voices the model trained on:

   ```bash
   pip install -r training/requirements.txt
   python training/train_whisper_lora.py \
       --manifest training/data/cv-fa/manifest.jsonl \
       --output training/runs/whisper-small-fa-lora \
       --epochs 3
   ```

   The eval callback normalizes reference and hypothesis with the
   product's `normalize_persian`. The benchmark's normalization v3 also
   applies the orthography polish and strips punctuation, so the two WERs
   are close but not identical.

3. **Convert.** Merge the adapter, then produce a CTranslate2 model:

   ```bash
   ct2-transformers-converter \
       --model training/runs/whisper-small-fa-lora/merged \
       --output_dir models/whisper-small-fa-ct2 \
       --quantization float16
   ```

   faster-whisper can load float16 weights with `compute_type="int8"` on
   CPU, which is how Sokhan serves models.

4. **Serve and measure.** Point `WHISPER_MODEL_SIZE` at
   `models/whisper-small-fa-ct2` and score it on the held-out set:
   `python benchmarks/benchmark_wer.py --manifest
   benchmarks/data/heldout/manifest.csv --models <that-dir>`, restricted
   to the clips it did not train on as in step 1. Only measured numbers go
   into `benchmarks/`.

## Bugs found and fixed while verifying (2026-11-14 / 2026-11-15)

The pipeline was executed end to end on CPU; real incompatibilities with the
current ML stack surfaced and are fixed:

- `torchaudio.load` now requires the TorchCodec layer; audio loading moved
  to `soundfile`, which reads Common Voice formats without a codec backend
- `Dataset.map` round-trips tensors through Arrow, so the collate function
  rebuilds them with `torch.as_tensor` before stacking
- transformers ≥ 5 accepts the language name `persian`, not `farsi`
- `mozilla-foundation/common_voice_17_0` ships no data files any more and
  script datasets stopped working in `datasets` ≥ 3, so the notebook
  streams the public CC-0 mirror `pymmdrza/Common-Voice-Speech-26.0-Persian-Clean`
- faster-whisper 1.2.1 with PyAV ≥ 15 is a broken combination (`av.open` lost
  `metadata_errors`); the benchmark pins `av<14`, as the backend does
- the trainer now checkpoints every 150 steps (not only per epoch), so a
  preempted session loses at most ~3 minutes of work

## What is *not* done yet

- The GPU run (2026-11-18, free Colab T4): `whisper-small` with LoRA on
  500 clips, about 45 minutes of speech, 3 epochs in about 7 minutes. On
  the 12-clip fixture it scored 79.3% against 80.5% for untuned `small`
  under the v1 harness, 75.0% under v2, and 68.8% against 72.5% under the
  v3 decode stack (per-utterance WER, `benchmarks/HISTORY.md`): 3.7 points
  on the point estimate, inside the 95% interval of the difference (−20.5
  to +11.3). The same notebook at `MAX_SAMPLES = 0` (the full 10-hour
  manifest, about 1.5 to 2 hours on a T4), scored on the held-out set, is
  the next run.
- **LoRA on `whisper-medium`.** Untuned, medium scored 50.0% against 72.5%
  for small on the fixture under v3, so the base model matters more than
  the adapter. The same notebook with
  `MODEL_NAME = "openai/whisper-medium"` fits a free T4 (about 1.5 GB of
  LoRA state in int8 and bf16); whether it pays off is unmeasured.
- To put the fine-tuned engine **inside the browser demo**, run
  [export_web_onnx.py](export_web_onnx.py) (merge → ONNX → int8 → Hub) on
  Colab and add the resulting repo id to `space/index.html`. No new demo
  code is needed: the worker loads any Xenova-style Whisper repo.
- The default in-training eval split (2%) is small; the held-out set is the
  evaluation to report.
- Data augmentation (noise, speed perturbation) is untried. The conditions
  benchmark shows competing voices are where the default engine fails
  ([benchmarks/README.md](../benchmarks/README.md#long-recordings-and-babble)).
