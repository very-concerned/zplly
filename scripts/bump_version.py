#!/usr/bin/env python3
"""Bump zplly's version across Python, npm, lockfiles, and the OpenAPI spec."""

from __future__ import annotations

import argparse
import re
import subprocess
import tomllib
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_BUMP_TYPES = frozenset({"major", "minor", "patch"})
_EXPLICIT_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


def _run(command: Sequence[str]) -> None:
    print(f"+ {' '.join(command)}", flush=True)
    result = subprocess.run(command, cwd=_REPO_ROOT, check=False)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def _read_version() -> str:
    raw = (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    parsed: object = tomllib.loads(raw)
    if not isinstance(parsed, dict):
        raise SystemExit("error: pyproject.toml is not a TOML table")
    project: object = parsed.get("project")
    if not isinstance(project, dict):
        raise SystemExit("error: pyproject.toml has no [project] table")
    package_version: object = project.get("version")
    if not isinstance(package_version, str):
        raise SystemExit("error: pyproject.toml has no string project.version")
    return package_version


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Bump the version in pyproject.toml, uv.lock, web/package.json, "
            "web/package-lock.json, and web/openapi.json."
        )
    )
    parser.add_argument(
        "version",
        help="bump type ('major', 'minor', 'patch') or an explicit X.Y.Z version",
    )
    args = parser.parse_args(argv)

    version_arg: str = args.version
    if version_arg in _BUMP_TYPES:
        uv_version_command = ["uv", "version", "--bump", version_arg, "--no-sync"]
    elif _EXPLICIT_VERSION_PATTERN.fullmatch(version_arg) is not None:
        uv_version_command = ["uv", "version", version_arg, "--no-sync"]
    else:
        parser.error("version must be 'major', 'minor', 'patch', or an explicit X.Y.Z version")

    _run(uv_version_command)
    new_version = _read_version()
    _run(
        [
            "npm",
            "--prefix",
            "web",
            "version",
            new_version,
            "--no-git-tag-version",
        ]
    )
    _run(["uv", "sync", "--locked", "--extra", "server", "--extra", "client"])
    _run(
        [
            "uv",
            "run",
            "--no-sync",
            "zplly",
            "openapi",
            "--output",
            "web/openapi.json",
        ]
    )
    _run(
        [
            "uv",
            "run",
            "--no-sync",
            "zplly",
            "openapi",
            "--check",
            "web/openapi.json",
        ]
    )
    print(f"Bumped version to {new_version}")
    print("Review the diff, then commit the version bump on a release branch.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
