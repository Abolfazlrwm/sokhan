# Sokhan roadmap

Versioned, measurable phases. The project rule applies to everything
below: **a claim ships only with a measurement** (WER from
`benchmarks/benchmark_wer.py` on the fixed fixture, or a test that
reproduces it). Dated entries move to `CHANGELOG.md` when they land.

## v1.3 — public face (shipped, v1.3.0)

- [x] Demo app (`space/`) — RTL Persian UI, mic + file + bundled sample
      clip. Shipped in two flavors: the free **Static Space** runs Whisper
      client-side (transformers.js, ONNX q8, base/small selectable,
      nothing uploaded), and the **Gradio app** (`space/gradio/`) serves
      the fine-tuned checkpoint with the production faster-whisper config
      for self-hosting — HF's 2026 pricing gates hosted Gradio/Docker
      Spaces behind a PRO subscription, which is what made the split
      necessary (discovered live: `402 Payment Required` on
      `create_repo(sdk="gradio")`)
- [x] Space published and verified end to end: a headless browser loaded
      it, transcribed a real Common Voice (fa) clip on-device (3.5 s clip,
      5.0 s wall) — https://huggingface.co/spaces/Abol0pati/sokhan-fa-demo
- [x] Model card on the whisper-small repo (the tiny repo already had
      one): measured numbers, honest caveats, usage snippet

The open items below moved to [next — current work](#next--current-work)
when v1.4.0 shipped.

## v1.4 — engine quality (shipped, v1.4.0)

- [x] Streaming/chunked decode in the worker: the pipeline streams PyAV
  blocks and emits the same 30-second windows from the block stream —
  measured peak RSS 86.4 MB for a 30-minute file vs 355.6 MB fully decoded
  (10-minute: 84.9 MB vs 169.6 MB), and both paths produce identical chunks
  by test. Diarization engines that need the whole signal keep the full
  decode automatically
- [x] Persian punctuation restoration as a post-pass: a deterministic,
  rule-based pass (no LLM dependency) ships behind `PUNCTUATION_ENABLED` —
  Persian `؟` on question sentences, sentence periods, spacing fixed around
  every mark, Latin `,`/`;`/`?` mapped to their Persian counterparts, with
  decimals and clock times deliberately left intact. The WER benchmark path
  is untouched, so measured numbers stay comparable. Search normalization
  (`normalize_for_search`) strips punctuation on both column and query so
  phrase matching survives the new marks. The browser demo ports the same
  rule family, so product and demo show transcripts in the same shape
- [x] Initial-prompt lexicon: `WHISPER_INITIAL_PROMPT` (plus
  `WHISPER_BEAM_SIZE`) passes a domain vocab to the decoder so names and
  technical terms survive
- [x] Benchmark regression gate: the weekly `benchmark.yml` workflow runs
  the fixture against `benchmarks/results/baseline.json` and fails if
  `small` WER degrades > 1 point (guards engine/dependency upgrades;
  since widened to small, medium and large-v3-turbo with a 2-point
  tolerance)
- [x] Release-grade packaging: dynamic package versions driven by
  `__version__`, full PEP 621 metadata on both Python packages, MIT
  `license_info` on `/docs`, `CITATION.cff` for academic citation, and
  `deploy/docker-compose.yml` passing the plan/admin variables through
  so every compose deployment is feature-complete (v1.4.0)

## v1.5 — product surface (shipped in v1.4.0)

- [x] Notify when a job finishes — the Telegram bot now pushes the
  transcript (or a failure notice) the moment the backend completes, and
  external callers get push too: `POST /jobs` accepts a `callback_url` and
  the worker delivers an HMAC-signed `job.completed` / `job.failed` event
  (Stripe-style `X-Sokhan-Signature`, replay window 5 minutes, best-effort
  delivery that never flips the job status)
- [x] Confidence-aware SRT: the engine's exp(avg_logprob) is persisted per
  segment (`segments.confidence`, Alembic 0002), exposed on the API, the
  JSON export and verbose_json, flagged with `⚠` in SRT/VTT/DOCX below
  `LOW_CONFIDENCE_THRESHOLD` and badged "needs review" in the dashboard —
  human reviewers know exactly where to re-listen
- [ ] Speaker identification on top of diarization (ADR 0003/0004 define
  the interface; pyannote is the default neural engine today)
- [x] Docker image publish to GHCR so self-hosting skips the build step:
  `docker.yml` builds `sokhan-api` (serves the API and, with the Celery
  command override, the worker) and `sokhan-web` on every push to `main`
  and every version tag

- [x] Plans & quotas: two tiers out of the box — **Free** (10-minute
  files, 30 minutes/month) and **Pro** (180-minute files, 1200
  minutes/month) — enforced as honest HTTP 402 responses
  (`quota_exceeded` / `file_too_long`), with expiry-based downgrade,
  stacked renewals, and operator-issued subscriptions via
  `POST /admin/users/{email}/plan` (`X-Admin-Key`, constant-time
  compare; no payment gateway by design — see CHANGELOG 1.4.0)
- [x] Dashboard and bot respect the plans: the bot answers `/quota`,
  shows a `/upgrade` catalogue, and rejects over-cap voices before
  upload; the dashboard renders the 402 limits

## next — current work

The open [good-first-issues](https://github.com/Abolfazlrwm/sokhan/issues)
plus the highest-value experiments:

- [ ] **The scaled fine-tune.** The v1.2.0 run (500 clips) beat the
  baseline by 1.2 WER points — at the edge of the fixture's noise
  floor. The same notebook at `MAX_SAMPLES = 0` (~10 h of speech,
  ~2 h on a free T4) is the single highest-value experiment left in the
  training kit. After it: re-benchmark, update the model card, publish
  the new checkpoint — then the 500-clip run becomes the ablation row
- [x] ~~**Fine-tuned checkpoint in the browser.**~~ Superseded: the demo's
  CPU default became a Persian-tuned base checkpoint (1.8), measured live
  at 19.6% WER on the 37 clips and 27.7% on the 14 held out from public
  Common Voice training splits, far ahead of the small fine-tune (68.8%
  on 12 clips). If the `-web` export is ever published, the demo offers
  it as an option without changing the default
- [x] **A Persian-tuned server engine** (shipped in 1.13.0, ADR 0009). On
  the 14 held-out clips the CTranslate2 int8 conversion of
  `givia/whisper-large-v3-turbo-persian` (v5) measured 22.0% WER against
  37.0% for `large-v3-turbo`, a paired −15.0 points (95 % CI −25.6 to
  −5.9) at the same size and speed. Published with its provenance by the
  *Publish engine* workflow, pinned by commit, gated weekly
- [ ] **A larger held-out evaluation.** 14 clips (100 words) give wide
  intervals. Next: more Common Voice clips whose sentences appear in no
  public training split (`benchmarks/overlap.py` checks it), plus the
  consented recordings of issue #61 for long-form and noisy speech
- [x] **Review flags that find the errors** (1.14): a segment's
  confidence is the mean probability of its words, not its 30-second
  window's `exp(avg_logprob)`; on the 14 held-out clips it ranks clips by
  WER at Spearman −0.77 instead of −0.42 (`benchmarks/confidence.py`)
- [x] **Windows cut at pauses** (1.14): no word is split between two
  windows; 81 → 74 word edits on three long recordings, 79 of 79 cuts
  between sentences
- [x] ~~**Word-level review.**~~ Measured, not shipped: underlining words
  below a probability would mostly mark correct words (at 0.8, 7 of 44
  underlined words were wrong; the misrecognitions scored 0.67–0.95), and
  the first word of every segment carries an alignment artifact
  (benchmarks/README.md)
- [ ] **The first-word probability artifact.** One token of each segment's
  first word comes back at about zero probability. Find where faster-whisper
  or CTranslate2 loses it; a fixed score would rate short lines fairly
- [ ] **Attached ezafe after a silent ه** («قلعهی» → «قلعه‌ی»): the
  engine writes it in about 3% of the benchmark transcript lines. A
  generic rule would break real words: in a sample of Persian Wikipedia
  an attached «هی» was correct as written almost every time (توجهی ×77,
  گروهی ×45, فرماندهی ×15). It needs a lexicon of silent-ه nouns, shared
  with the browser demo's port
- [ ] **Reproducible CPU decoding.** Within one process a decode repeats
  exactly, but in another process two of the 37 clips decoded differently
  (same 26 errors in total). Find the CTranslate2 thread or math-library
  setting that makes runs bit-identical, or report the spread
- [x] Fixture extended from 12 to 37 verified clips (issue #29,
  2026-12-08): intervals halved, medium → turbo now significant
- [ ] Grow the fixture toward ~200 clips stratified by age/gender and
  accent bands so even small decode changes become measurable. `benchmarks/extend_fixture.py` now
  automates everything except the listening step: held-out-split
  sampling, two-engine agreement under the v3 protocol, candidate CSV
  with a human-verify column — promotion into `manifest.csv` stays a
  human decision
- [x] **Next.js 16** (shipped in 1.11.0): `middleware` → `proxy`,
  native flat ESLint config from eslint-config-next 16, Turbopack builds;
  measured in the changelog (build 41.8 s → 11.8 s, standalone server
  58 → 25 MB, first-load JS +29 KB gzip from the framework runtime)
- [ ] **ESLint 10** — blocked upstream: the latest eslint-plugin-react,
  jsx-a11y and import releases (bundled by eslint-config-next 16) declare
  peer `eslint <= 9`. ESLint 9 left maintenance on 2026-08-06; it only
  lints, nothing of it ships. Take the major once those plugins support it
- [x] **Periodic orphan sweep** (shipped in 1.11.0, ADR 0006): every
  Celery worker republishes jobs whose last publication is older than
  `JOB_STALE_SECONDS`, duplicate-free across workers through a
  compare-and-set on the new `published_at` column, so a message the
  broker lost is recovered without a worker restart
- [x] Punctuation post-pass edge cases pinned and covered (issue #30,
  closed): date slash-groups (`۱۴۰۴/۰۹/۰۲`, `2026/11/23`), Latin digits
  mixed into Persian sentences, abbreviations ending in a Latin dot, and
  ellipsis/repeated marks each have tests that pin current behavior in
  `backend/tests/test_punctuation.py`
- [x] Translate CONTRIBUTING.md to Persian (issue #31, closed):
  `CONTRIBUTING.fa.md` ships, both files link each other, commands stay
  copy-pasteable

## v2.0 — direction candidates (decide by measurement, not vibes)

- Persian TTS — the mirror of STT, completing "speech" in the name
- Real-time streaming transcription (mic-in, text-out live)
- Own-voice adaptation: LoRA adapters per speaker on top of the
  Persian checkpoint
- distil-large-v3 distillation for Persian: quality of `large` at a
  CPU-servable footprint

## Release hygiene (ongoing)

- SemVer + Keep-a-Changelog; a GitHub Release per minor version
- Never bump a model version without re-running the benchmark; archived
  sessions in `benchmarks/results/` are the paper trail
- CI stays green; ruff/mypy/pytest are blocking, not advisory
- [x] Coverage is measured in CI (branch coverage over `sokhan` +
      `sokhan_bot`, per-file table in the job summary) so untested paths
      are visible instead of guessed
- [x] A GitHub Pages landing page ([site/](site/)) auto-deploys from
      `main` — the shareable, always-current product face at
      https://abolfazlrwm.github.io/sokhan/
- [x] Dependabot version updates (pip/npm/actions/docker) on a weekly
      cadence, plus a PR template that repeats the measurement-first rule
