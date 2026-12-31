# Security Policy

## Reporting a vulnerability

Please do **not** open a public issue for a security vulnerability.

Use GitHub's **private vulnerability reporting**:
<https://github.com/Abolfazlrwm/sokhan/security/advisories/new> (the
repository's **Security** tab → **Report a vulnerability**). Reports stay
private until you decide to disclose, and no email setup is required on
either side.

## Supported versions

Security fixes land on `main` and ship in the next release; only the
[latest release](https://github.com/Abolfazlrwm/sokhan/releases/latest)
is supported. Self-hosters should upgrade rather than patch old tags.

## What to include

- A short description of the issue and its impact
- Steps to reproduce (or a minimal proof of concept)
- The version or commit you tested against

## Response expectations

This is a small, single-maintainer project: triage usually happens within
a few days, fixes for confirmed vulnerabilities ship as soon as they are
ready, and coordinated disclosure is welcome.

## Code scanning policy

CodeQL (static analysis) runs on every push and weekly; findings land in
the Security tab. Every alert gets one of three dispositions, never
silence:

1. **Fix** — for findings that describe a real, reachable weakness
   (for example the polynomial email-regex backtracking and the worker
   origin check fixed in November 2026).
2. **Dismiss with a written justification** — for framework-standard
   patterns the query cannot see the context of. Each dismissal comment
   on an alert states exactly why the code is safe (for example: API
   tokens are high-entropy secrets hashed with SHA-256, which is the
   industry-standard storage for tokens, distinct from password storage
   which uses scrypt).
3. **Track as an issue** — when a fix needs design work (for example
   moving the dashboard token from localStorage to an httpOnly cookie
   implied a CSRF layer: it was tracked as #33 and has since shipped, so
   the dashboard no longer keeps the token in script-readable storage).

Dismissed alerts stay visible in the Security tab with their
justification, so the reasoning is auditable rather than hidden.

## Fuzzing

The code that parses untrusted input (upload names and download headers,
list cursors, every export format, Persian text post-processing, webhook
signatures and callback URLs) is fuzzed with Atheris: 2 minutes per target
on every pull request that touches it and 10 minutes weekly
(`.github/workflows/fuzz.yml`, targets in `backend/fuzz/`). Inputs the
fuzzer finds become permanent seeds in the regular test suite.

## Dependency pinning

What reaches a deployment is pinned by hash; what only tests
compatibility is not, on purpose:

| Install | Pinning |
| --- | --- |
| API/worker image (`backend/Dockerfile`) | `pip install --require-hashes -r backend/requirements.txt`, then `pip check`; the project itself is installed from the build context with `--no-deps` |
| TinyASR library in that image (`backend/scripts/build_tinyasr.sh`) | built from a pinned commit with a pinned Rust toolchain; rustup's installer is checked against its published SHA-256; the library has no Rust dependencies |
| Bot image (`bot/Dockerfile`) | `pip install --require-hashes -r bot/requirements.txt`; the bot itself from the build context with `--no-deps`, then `pip check` |
| Bot Space (`bot/space/requirements.txt`) | exact versions without hashes, because the Space build installs them next to its own Gradio and `spaces` pins; torch stays at 2.10.0 for CUDA 12, and its two advisories, in code paths the Space does not use, are recorded in `bot/space/osv-scanner.toml` |
| Dashboard image (`web/Dockerfile`) | `npm ci` from `web/package-lock.json` (integrity hashes) |
| CI PostgreSQL and E2E jobs | the image lock plus `backend/requirements-test.txt`, both `--require-hashes` |
| Space sync (holds a write token) | `deploy/requirements-sync.txt`, `--require-hashes` |
| Engine conversion and publish (holds a write token) | `training/requirements-convert.txt` (CPU-only torch), `--require-hashes` |
| Benchmarks (weekly, held-out, conditions, speed) | the image lock by hash; the benchmark-only extras by range |
| CI Python 3.10–3.12 matrix, training smoke test | ranges, deliberately: they exist to catch upstream breakage before Dependabot proposes it for the locks |
| GitHub Actions and base images | pinned by commit SHA and digest |

`make lock` regenerates the lock files with uv; Dependabot keeps the image,
test and sync locks current, while the fuzzing and conversion locks are
re-pinned with `make lock` before they are used. OpenSSF Scorecard reports the
deliberately unpinned installs; those alerts are dismissed with a reference
to this section.

Model weights are data the worker downloads at run time, so they are pinned
too: `WHISPER_MODEL_REVISION` (or the commit Sokhan pins for an engine it
recommends) fixes the Hub commit the worker loads, and the CTranslate2
format faster-whisper reads is not pickle, so loading weights runs no code.
Engines Sokhan converts itself are published by the *Publish engine*
workflow with a `conversion.json` listing the source commit and the
SHA-256 of every file, so the published weights can be rebuilt and compared.

## Verifying a release

Every GitHub release from 1.12.0 on carries the tagged source as
`sokhan-<tag>-source.tar.gz`, its SHA-256, and a Sigstore-signed SLSA
build-provenance bundle produced by the release workflow (also as a bare
in-toto envelope, `sokhan-<tag>-source.intoto.jsonl`). Verify that an
archive was built from this repository by that workflow with:

```bash
gh attestation verify sokhan-v1.12.0-source.tar.gz -R Abolfazlrwm/sokhan \
  --signer-workflow Abolfazlrwm/sokhan/.github/workflows/release.yml
```

The release workflow runs exactly this check on the published assets
before it finishes, and the **Verify release** workflow (Actions, run on
demand with a tag) repeats it for any release - useful where the Sigstore
trust root cannot be fetched locally.

## Container images

Images are scanned with Trivy on every publish. The API image applies
Debian security updates on top of its pinned base and ships without pip;
the dashboard image ships without npm, npx, corepack and yarn, since only
`node server.js` runs there.

