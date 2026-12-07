# ADR 0007: Accuracy and performance claims need a reproducible measurement

- Status: accepted
- Date: 2026-12-07 (records the practice since 1.7.0)

## Context

Speech-to-text quality is easy to overstate. The Persian fixture is small
(a dozen Common Voice clips), so a few points of WER between two engines can
be noise, and a single "WER x%" headline hides which clips moved.
Performance claims have the same problem.

## Decision

- **Versioned fixtures.** Clips and references live in the repository
  (`benchmarks/data/`), CC-0, with attribution; anyone can rerun the exact
  evaluation.
- **One normalization.** References and hypotheses pass the product's own
  `normalize_persian`, so look-alike characters cannot create errors.
- **Uncertainty with every number.** Corpus WER/CER come with 95% bootstrap
  intervals over clips (2,000 resamples, fixed seed 1403), and engine
  comparisons use *paired* bootstrap intervals on the same clips. When an
  interval contains zero, the README says the fixture cannot separate them.
- **Per-utterance results are stored**, not only totals, so regressions can
  be traced to clips (`benchmarks/results/`).
- **Performance changes ship with a script and before/after numbers from the
  same machine and command** (`benchmarks/api_list_latency.py`, the
  streaming-decode memory figures in `docs/architecture.md`).
- **Regression gate.** `benchmarks/regression.py` (run weekly by
  `benchmark.yml`) fails when a model's WER rises more than the tolerated
  number of points above `benchmarks/results/baseline.json`.

## Consequences

- Claims in the README and release notes point to a result file and the
  command that produced it; numbers that were not measured are not quoted.
- Wider evaluation (voice notes, interviews, noisy meetings) needs consented
  recordings and stays tracked in issues #29 and #61.
