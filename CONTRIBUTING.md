# Contributing to Sokhan

**English** | [فارسی](CONTRIBUTING.fa.md)

Thanks for looking into Sokhan. This repo is a self-hostable Persian
speech-to-text kit: a FastAPI backend with TinyASR and faster-whisper
engines, a Celery worker, a Next.js (Persian-first, RTL) dashboard, an optional
Telegram bot, a measured LoRA fine-tune pipeline, and a public browser
demo on Hugging Face.

## Dev setup

Use a Python virtual environment (CI tests 3.10–3.12) and Node 22:

    pip install -e "backend[dev]" -e "bot[dev]" -e "mcp-server[dev]"
    cd web && npm ci

Only install the [training](training/requirements.txt), [benchmark](benchmarks/requirements.txt)
or [Gradio](space/gradio/requirements.txt) extras when working on those components.

The tests use a fake engine. To transcribe with the API or the worker
outside Docker, build TinyASR's library, which needs a Rust toolchain, and
point `TINYASR_LIBRARY` at it, or set `ENGINE=whisper`:

    sh backend/scripts/build_tinyasr.sh /tmp/tinyasr
    export TINYASR_LIBRARY=/tmp/tinyasr/target/release/libtinyasr.so

## Tests, lint and commit hygiene

From the repository root:

    pytest -m "not gpu_optional" backend/tests bot/tests mcp-server/tests training/tests space/gradio/tests
    ruff check backend bot mcp-server training benchmarks space deploy scripts
    ruff format --check backend bot mcp-server training benchmarks space deploy scripts
    mypy --config-file backend/pyproject.toml backend/sokhan
    mypy --config-file bot/pyproject.toml bot/sokhan_bot
    mypy --config-file mcp-server/pyproject.toml mcp-server/sokhan_mcp
    node space/check_demo_ui.js
    cd web && npm run check && npm run build

Enable the pre-commit hooks (ruff plus basic hygiene) once per clone:

    pip install pre-commit && pre-commit install

Commits follow Conventional Commits (`feat:`, `fix:`, `docs:`, ...) and
the project versions with Semantic Versioning; every user-facing change
gets a line in CHANGELOG.md.

Backend dependencies live in two places on purpose. `backend/pyproject.toml`
declares the supported ranges (the Python matrix in CI tests the newest
versions they allow); `backend/requirements.txt` pins the exact,
hash-verified set the Docker image installs (CI's PostgreSQL and E2E jobs
test that set, with test tools from `backend/requirements-test.txt`). After changing a dependency in `pyproject.toml`, re-pin with
`make lock` (uv); the image build fails with `pip check` if you forget.

### Fuzzing

`backend/fuzz/` holds Atheris fuzz targets for every parser of untrusted
input (upload names, list cursors, exports, Persian text, webhooks); see
[`backend/fuzz/README.md`](backend/fuzz/README.md). The regular suite
replays their seeds on every platform; coverage-guided runs need Linux or
WSL. When the fuzzer finds an input, add it to the seeds before fixing.

### Testing on PostgreSQL

SQLite is the default. For PostgreSQL, use a dedicated development server,
not production. Set `SOKHAN_TEST_DATABASE_URL` to a connection URL for the
control database **`sokhan_test`** (explicit host; optional `sslmode`). The
test role needs `CREATEDB` on that server. Then run `make test-postgres`.
Each app test migrates a database it created with a random name and drops
only that database. The harness never resets the control schema or kills
other sessions. If permissions or cleanup fail, the test fails rather than
falling back to an existing database.

## The browser demo and the sync-space workflow

`space/` is the static demo where Whisper runs in the visitor's browser
(transformers.js). The `Sync demo Space` workflow publishes it to
hf.co/spaces/Abol0pati/sokhan-fa-demo on every push that touches
`space/`, using the repository's `HF_TOKEN` Actions secret, so the public
demo always matches `main`. `space/gradio/` is a separate app for
self-hosting that serves the fine-tuned checkpoint with the production
engine settings on CPU. Since 2026 Hugging Face hosts Gradio and Docker
Spaces on CPU only for paid plans; a free account may host two Gradio
Spaces on ZeroGPU, which is where the Telegram bot Space (`bot/space/`,
published by the `Bot Space` workflow) runs.

## Measurement-first rule

Any accuracy, speed or memory number (WER, CER, seconds per audio minute,
RSS) that lands in the README, the model card or the changelog must come
from a CI run of the benchmark workflows, with the clip set, the run and
the hardware named and the confidence interval given where there is one.
The protocol is in [benchmarks/README.md](benchmarks/README.md). No
invented numbers.

## Licensing your contribution

Sokhan is licensed under the PolyForm Noncommercial License 1.0.0, and
commercial use needs a separate license from the maintainer (see
[LICENSE](LICENSE)). To keep both possible, contributions are accepted on
the following terms. By submitting a contribution (a pull request, a
patch, or code, text, data or media attached to an issue) you agree that:

1. You keep the copyright in your contribution.
2. You license it under the PolyForm Noncommercial License 1.0.0, like the
   rest of the project.
3. You also grant Abolfazl Ranjbaran, the licensor named in LICENSE, a
   perpetual, worldwide, non-exclusive, royalty-free and irrevocable
   license to use, reproduce, modify, display, distribute and sublicense
   your contribution, as part of Sokhan or of works based on it, under any
   terms, including commercial ones. This is what lets the commercial
   license cover the whole project.
4. The grant in point 3 includes any patent you own or control that covers
   your contribution.
5. The contribution is your own work, or you have the right to submit it
   on these terms. If an employer or client has rights in it, they have
   agreed. Anything taken from elsewhere is marked with its source and
   license, and that license allows these terms.
6. You provide the contribution as is, without warranty.

If you cannot agree, open an issue to discuss the change instead of
sending code. [CONTRIBUTING.fa.md](CONTRIBUTING.fa.md) carries a Persian
translation of these terms; where the two differ, this English text
applies.

## Security

Do not open public issues for security reports - see SECURITY.md for
private disclosure.
