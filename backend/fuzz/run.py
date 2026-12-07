"""Coverage-guided fuzzing of Sokhan's untrusted-input code with Atheris.

Usage (Linux or WSL; Atheris ships manylinux wheels only)::

    pip install --require-hashes -r fuzz/requirements.txt
    python fuzz/run.py filenames -max_total_time=60
    python fuzz/run.py exports corpus/exports -timeout=10

The first argument names a target from ``targets.TARGETS``; the rest are
libFuzzer flags. A failing input is written to ``crash-<sha1>`` and can be
replayed with ``python fuzz/run.py <target> crash-<sha1>``.
"""

import sys

import atheris

with atheris.instrument_imports(include=["sokhan"]):
    from targets import TARGETS


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in TARGETS:
        print(f"usage: run.py {{{','.join(TARGETS)}}} [libFuzzer flags]", file=sys.stderr)
        raise SystemExit(2)
    target = TARGETS[sys.argv.pop(1)]
    atheris.Setup(sys.argv, target)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
