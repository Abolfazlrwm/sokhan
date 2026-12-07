# Fuzzing

Coverage-guided fuzz targets for the code that handles untrusted input,
driven by [Atheris](https://github.com/google/atheris) (libFuzzer for
Python). Each target decodes the fuzzer's bytes into what a client or the
speech engine could send and asserts a contract, not just "no crash".

| Target | Code under test | Contract |
|---|---|---|
| `filenames` | `core/filenames.py` | upload names are bounded, free of separators, controls, bidi overrides and surrogates, NFC, and stable when cleaned again; `Content-Disposition` stays one valid ASCII header |
| `cursor` | `api/pagination.py` | any `?before=` value is a cursor or a 422, never a 500; real cursors round-trip exactly |
| `exports` | `core/formats.py` | SRT has one 3-line block per segment, WebVTT one cue per segment, JSON parses, whatever the text holds |
| `docx` | `core/formats.py` | the Word export is a valid package with XML 1.0 parts for any text and title |
| `text` | `core/punctuation.py`, `core/fa_polish.py`, `core/persian.py` | Persian post-processing never fails (a ReDoS shows up as a libFuzzer timeout); search keys are idempotent |
| `webhooks` | `core/webhooks.py` | signatures verify exactly and reject any body/secret change; hostile headers never raise; a literal private address is never accepted as a callback |

## Run locally

Atheris ships Linux wheels only (WSL works on Windows):

```bash
pip install --require-hashes -r backend/requirements.txt -r backend/fuzz/requirements.txt
cd "$(mktemp -d)"   # libFuzzer writes crash-* files to the working directory
PYTHONPATH=/path/to/sokhan/backend python /path/to/sokhan/backend/fuzz/run.py filenames -max_total_time=120
```

A failure writes `crash-<sha1>`; replay it with
`python backend/fuzz/run.py filenames crash-<sha1>`, add the input to
`SEEDS` in `backend/tests/test_fuzz_targets.py`, then fix the code.

## In CI

- `.github/workflows/fuzz.yml`: 2 minutes per target on pull requests that
  touch the code above, 10 minutes weekly; a failing input is uploaded as
  an artifact.
- `backend/tests/test_fuzz_targets.py` replays the seeds (including every
  input the fuzzer has found) and pseudo-random bytes in the regular test
  suite on every Python version, Windows included.

## Findings

- 1.11.1: `display_filename` returned names that were not NFC when an
  unsafe character sat between a letter and its combining mark (found from
  an empty corpus in about 12 s, 164 000 inputs); fixed by removing unsafe
  characters before normalizing.
