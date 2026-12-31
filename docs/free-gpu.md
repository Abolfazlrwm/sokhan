# Fine-tuning without your own GPU

You do not need to own a GPU to fine-tune Persian Whisper for Sokhan. The
LoRA pipeline (`training/`) trains `whisper-small` inside a 16 GB VRAM
budget, which every platform below gives away for free. Facts checked
2026-11-14; free tiers change, so re-check before planning long runs.

## Where to get free GPU time

| platform | free allotment | hardware | session cap | best for |
| --- | --- | --- | --- | --- |
| [Google Colab](https://colab.research.google.com) (free tier) | dynamic, not published | T4 16 GB | ~12 h, idle timeouts | the quickest start; `training/finetune_fa_colab.ipynb` opens directly |
| [Kaggle Notebooks](https://www.kaggle.com/code) | ~30 GPU-hours/week, published in your account settings | P100 or 2× T4 | 12 h | longer runs; the most predictable quota; runs the same notebook |
| [Lightning AI Studio](https://lightning.ai) | ~15 free credits/month (~22 T4-hours) | T4 class | per-session | a second free lane when Colab/Kaggle quotas run dry |

Combined, Colab + Kaggle give you roughly 30–60 free GPU-hours per week with
no credit card. Start with Kaggle for anything longer than an hour: its
allowance is published, its sessions can run with the browser tab closed, and
it supports scheduled notebooks. Colab's free quota fluctuates and it stops
when you close the tab.

## How to run the Persian fine-tune on them

1. Open `training/finetune_fa_colab.ipynb` in Colab (or upload the same file
   to Kaggle and switch the accelerator on).
2. Run the cells top to bottom. The training data (cell 5) is a public CC-0
   Persian Common Voice mirror, so no Hugging Face account is needed until
   you want to push the converted model to the Hub in cell 9 (a write token
   then, not a read token).
3. The pipeline was checked without a GPU first
   (`python training/smoke_test.py`), and a CPU fine-tune of `whisper-tiny`
   on 518 mirror clips ran end to end on 2026-11-15 (see
   `benchmarks/HISTORY.md`); a failure on these platforms is more likely a
   data or quota problem than a script problem.
4. First run small (`MAX_HOURS=5`, `MAX_SAMPLES=3000`) to learn the loop and
   timings on the specific GPU you got, then scale up across sessions.

Keep artifacts outside the session disk, which is wiped: download the
converted CT2 folder (cell 9 zip) or push it to the Hugging Face Hub; the
notebook does both.

## Colab error: "Failed to assign a backend … restriction in your location"

Colab does not assign GPU backends in some regions, and the error appears
before any cell runs; nothing is wrong with the notebook. Kaggle has its
own availability rules and may work where Colab does not. Check each
platform's terms for your location before relying on it. To run the
notebook on Kaggle:

1. Sign in at [kaggle.com](https://www.kaggle.com).
2. Verify a phone number (Settings → Phone verification); GPU and Internet
   access stay disabled until this passes.
3. Code → New Notebook → File → **Import Notebook** → paste the GitHub URL
   `https://github.com/Abolfazlrwm/sokhan/blob/main/training/finetune_fa_colab.ipynb`.
4. Right panel: Accelerator → **GPU T4 x2**, Internet → **On**.
5. Run the same cells top to bottom. The save cell is guarded against
   `google.colab` imports, so zip mode falls back to printing the file path
   on Kaggle; prefer `SAVE_MODE = "hf_hub"` there.

## Free hosting for the result

- **Weights:** the Hugging Face Hub hosts public model repositories for
  free; the notebook's `hf_hub` mode uploads `whisper-small-fa-ct2`.
- **A demo:** since 2026 Hugging Face hosts Gradio and Docker Spaces on CPU
  only for paid plans. A free account may host two Gradio Spaces on
  ZeroGPU; `bot/space/` shows one running Sokhan's Whisper engine there.
- **Self-hosting:** `deploy/docker-compose.yml` is the main path; point
  `WHISPER_MODEL_SIZE` at the converted model folder.

## Notes

- Free tiers are best-effort and a session can be stopped mid-run. The
  training script saves a checkpoint every 150 optimizer steps in
  `--output`, so a stopped session loses a few minutes at most; rerun with
  the same output directory and `--resume` to continue.
- This file makes no accuracy claim. The first CPU fine-tune (2026-11-15,
  `whisper-tiny`, 45 minutes of data) measured no WER improvement
  (`benchmarks/HISTORY.md`). Score a GPU run on the held-out set with
  `python benchmarks/benchmark_wer.py --manifest
  benchmarks/data/heldout/manifest.csv --models <dir-or-repo-id>`,
  restricted to the clips it did not train on (`training/README.md`).
