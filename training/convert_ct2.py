#!/usr/bin/env python3
"""Convert a Hugging Face Whisper checkpoint to the CTranslate2 format Sokhan serves.

Reproducible by construction: the source is pinned to a commit, and the
output folder gets a ``conversion.json`` with that commit, the SHA-256 of
every input and output file, the library versions and the options used, so
anyone can repeat the conversion and compare hashes.

    pip install -r training/requirements-convert.txt
    python training/convert_ct2.py \\
        givia/whisper-large-v3-turbo-persian@3cec3f6a877694a08c3b0b53f3a04bba940c2e0a \\
        models/whisper-large-v3-turbo-persian-ct2 --quantization int8

``--card TEMPLATE`` renders a model card (``README.md``) into the output, and
``--push ORG/NAME`` uploads the folder to the Hub with the token in
``HF_TOKEN`` and prints the commit to pin (``WHISPER_MODEL_REVISION``).
A local checkpoint folder works as the source too (no ``@revision``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import time
from importlib import metadata
from pathlib import Path

# What faster-whisper needs next to model.bin; the rest of a transformers
# checkpoint (merges, vocab, generation config) is folded into the model.
COPY_FILES = ("tokenizer.json", "preprocessor_config.json")
# Source files fetched from the Hub: weights, configs and tokenizer data -
# never GGML/ONNX exports or training logs that may share the repository.
SOURCE_PATTERNS = ("*.json", "*.txt", "*.safetensors", "README.md")
QUANTIZATIONS = ("int8", "int8_float16", "float16", "float32")


def parse_source(spec: str) -> tuple[str, str | None]:
    """``org/name@commit`` -> ``("org/name", "commit")``; a local folder has no revision."""
    if Path(spec).is_dir():
        return spec, None
    repo, separator, revision = spec.partition("@")
    if repo.count("/") != 1 or not all(repo.split("/")):
        raise ValueError(f"{spec!r} is neither a folder nor ORG/NAME[@REVISION]")
    if separator and not revision:
        raise ValueError(f"{spec!r}: empty revision after '@'")
    return repo, revision or None


def file_digests(folder: Path) -> dict[str, str]:
    """SHA-256 of every regular file under `folder`, by POSIX relative path."""
    digests: dict[str, str] = {}
    for path in sorted(item for item in folder.rglob("*") if item.is_file()):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 22), b""):
                digest.update(block)
        digests[path.relative_to(folder).as_posix()] = digest.hexdigest()
    return digests


def package_versions(names: tuple[str, ...]) -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for name in names:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def ci_run_url() -> str | None:
    """The GitHub Actions run that performed the conversion, if any."""
    server, repository, run_id = (
        os.environ.get(name) for name in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")
    )
    if not (server and repository and run_id):
        return None
    return f"{server}/{repository}/actions/runs/{run_id}"


def render_card(template: str, values: dict[str, str]) -> str:
    """Fill ``{{key}}`` placeholders; an unknown placeholder is an error, not a blank."""
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    if "{{" in rendered:
        start = rendered.index("{{")
        raise ValueError(f"unfilled placeholder in card template: {rendered[start : start + 40]!r}")
    return rendered


def fetch_source(repo: str, revision: str | None, destination: Path) -> tuple[Path, str]:
    """Download the checkpoint at `revision`; returns (folder, resolved commit)."""
    from huggingface_hub import HfApi, snapshot_download

    commit = HfApi().model_info(repo, revision=revision).sha
    if commit is None:
        raise RuntimeError(f"could not resolve a commit for {repo}@{revision}")
    folder = snapshot_download(
        repo,
        revision=commit,
        local_dir=destination,
        allow_patterns=list(SOURCE_PATTERNS),
    )
    return Path(folder), commit


def convert(source: Path, output: Path, quantization: str) -> None:
    from ctranslate2.converters import TransformersConverter

    converter = TransformersConverter(
        str(source), copy_files=list(COPY_FILES), low_cpu_mem_usage=True
    )
    converter.convert(str(output), quantization=quantization, force=True)


def normalize_line_endings(folder: Path) -> list[str]:
    """Rewrite JSON outputs that use CRLF line endings with LF; returns their names.

    The converter writes config.json and vocabulary.json in text mode, so a
    conversion on Windows ends their lines with CRLF while one on Linux does
    not. With LF everywhere the output is byte-identical across platforms;
    model.bin already was.
    """
    rewritten = []
    for path in sorted(folder.glob("*.json")):
        data = path.read_bytes()
        if b"\r\n" in data:
            path.write_bytes(data.replace(b"\r\n", b"\n"))
            rewritten.append(path.name)
    return rewritten


def push(output: Path, repo_id: str, message: str) -> str:
    """Upload `output` to a (public) Hub model repository; returns the commit."""
    from huggingface_hub import HfApi

    token = os.environ.get("HF_TOKEN")
    if not token:
        raise RuntimeError("HF_TOKEN is not set")
    api = HfApi(token=token)
    api.create_repo(repo_id, repo_type="model", exist_ok=True)
    result = api.upload_folder(folder_path=str(output), repo_id=repo_id, commit_message=message)
    return str(result.oid)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source", help="ORG/NAME@COMMIT on the Hub, or a local checkpoint folder")
    parser.add_argument("output", type=Path, help="folder for the CTranslate2 model")
    parser.add_argument("--quantization", default="int8", choices=QUANTIZATIONS)
    parser.add_argument("--work-dir", type=Path, help="where the source is downloaded")
    parser.add_argument("--card", type=Path, help="model card template rendered to README.md")
    parser.add_argument("--push", metavar="ORG/NAME", help="upload the output to this Hub repo")
    args = parser.parse_args(argv)

    try:
        repo, revision = parse_source(args.source)
    except ValueError as error:
        parser.error(str(error))
    if Path(repo).is_dir():
        source_dir, commit, origin = Path(repo), None, str(Path(repo).resolve())
    else:
        if revision is None:
            print("warning: no @revision given; the current main commit is pinned", file=sys.stderr)
        work_dir = args.work_dir or args.output.with_name(args.output.name + "-source")
        source_dir, commit = fetch_source(repo, revision, work_dir)
        origin = repo

    started = time.perf_counter()
    convert(source_dir, args.output, args.quantization)
    normalize_line_endings(args.output)
    seconds = round(time.perf_counter() - started, 1)

    record = {
        "source": origin,
        "source_revision": commit,
        "source_files": file_digests(source_dir),
        "quantization": args.quantization,
        "copied_files": list(COPY_FILES),
        "converter": "ctranslate2.converters.TransformersConverter",
        "packages": package_versions(("ctranslate2", "transformers", "torch", "huggingface-hub")),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "converted_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "conversion_seconds": seconds,
        "ci_run": ci_run_url(),
    }
    record["output_files"] = file_digests(args.output)
    if args.card:
        source_url = f"https://huggingface.co/{origin}/tree/{commit}" if commit else origin
        card = render_card(
            args.card.read_text(encoding="utf-8"),
            {
                "source": origin,
                "source_url": source_url,
                "source_revision": commit or "local",
                "quantization": args.quantization,
                "ctranslate2": str(record["packages"]["ctranslate2"]),
                "model_sha256": record["output_files"]["model.bin"],
                "repo_id": args.push or "",
            },
        )
        (args.output / "README.md").write_text(card, encoding="utf-8", newline="\n")
    (args.output / "conversion.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"converted {origin}@{commit or 'local'} -> {args.output} in {seconds} s")
    print(f"model.bin sha256: {record['output_files']['model.bin']}")

    if args.push:
        label = f"{origin}@{(commit or 'local')[:12]}"
        message = f"Convert {label} to CTranslate2 ({args.quantization})"
        published = push(args.output, args.push, message)
        print(f"published: https://huggingface.co/{args.push}/tree/{published}")
        print(f"pin it with: WHISPER_MODEL_SIZE={args.push} WHISPER_MODEL_REVISION={published}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
