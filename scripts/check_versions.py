"""Fail when the version declarations of a release disagree.

A release touches eight places: the three Python packages, the dashboard's
package.json and both version fields of its lockfile, CITATION.cff and the
project site. CI runs this on every change; the Release workflow passes the
tag, which must match too and must have a CHANGELOG.md section.

    python scripts/check_versions.py           # all declarations agree
    python scripts/check_versions.py v1.9.1    # ... and equal the tag
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _match(relative: str, pattern: str) -> str:
    text = (ROOT / relative).read_text(encoding="utf-8")
    found = re.search(pattern, text, re.MULTILINE)
    if found is None:
        raise SystemExit(f"{relative}: no version found (pattern {pattern!r})")
    return found.group(1)


def declared_versions() -> dict[str, str]:
    lockfile = json.loads((ROOT / "web/package-lock.json").read_text(encoding="utf-8"))
    package = json.loads((ROOT / "web/package.json").read_text(encoding="utf-8"))
    python_version = r'^__version__ = "([^"]+)"'
    return {
        "backend/sokhan/__init__.py": _match("backend/sokhan/__init__.py", python_version),
        "bot/sokhan_bot/__init__.py": _match("bot/sokhan_bot/__init__.py", python_version),
        "mcp-server/sokhan_mcp/__init__.py": _match(
            "mcp-server/sokhan_mcp/__init__.py", python_version
        ),
        "web/package.json": package["version"],
        "web/package-lock.json": lockfile["version"],
        'web/package-lock.json packages[""]': lockfile["packages"][""]["version"],
        "CITATION.cff": _match("CITATION.cff", r'^version: "([^"]+)"'),
        "site/index.html": _match("site/index.html", r"noncommercial use · v([0-9][^<\s]*)</p>"),
    }


def main(argv: list[str]) -> int:
    versions = declared_versions()
    distinct = sorted(set(versions.values()))
    if len(distinct) != 1:
        for where, version in versions.items():
            print(f"{version:>10}  {where}")
        print(f"version declarations disagree: {', '.join(distinct)}", file=sys.stderr)
        return 1
    version = distinct[0]
    if argv:
        tag = argv[0]
        if tag != f"v{version}":
            print(f"tag {tag} does not match the declared version {version}", file=sys.stderr)
            return 1
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        if not re.search(rf"^## \[{re.escape(version)}\]", changelog, re.MULTILINE):
            print(f"CHANGELOG.md has no section for [{version}]", file=sys.stderr)
            return 1
    print(f"all {len(versions)} version declarations agree: {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
