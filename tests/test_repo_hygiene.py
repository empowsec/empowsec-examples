"""Repository rules: ASCII and LF text, license notices, no credentials, every recipe documented.

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from spec_mock import ROOT

SKIP_DIRS = {".git", ".venv", "node_modules", "dist", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}
TEXT_SUFFIXES = {".py", ".ts", ".ps1", ".json", ".md", ".yml", ".yaml", ".toml", ".txt", ".csv", ".example", ""}
NOTICE = "Copyright (c) 2026 EmpowSec Corporation"
TOKEN = re.compile(r"\b(?:csk|rsk|cst|rst)_[A-Za-z0-9]{16,}")
SLACK_HOOK = re.compile(r"hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+")
UPSTREAM_COPIES = {Path("spec", "empowsec-api.yaml")}
"""Verbatim copies of upstream files (UTF-8, refreshed by scripts/update_spec.py): not required to be ASCII."""


def files() -> list[Path]:
    found = []
    for path in sorted(ROOT.rglob("*")):
        if any(part in SKIP_DIRS or part.startswith(".venv") for part in path.relative_to(ROOT).parts):
            continue
        if path.is_file() and (path.suffix in TEXT_SUFFIXES or path.name.startswith(".")):
            found.append(path)
    return found


def recipes() -> list[Path]:
    skip = {"spec", "scripts", "tests"}
    return sorted(
        p for p in ROOT.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in skip | SKIP_DIRS
    )


@pytest.mark.parametrize("path", files(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_text_is_ascii_with_lf_and_has_no_credentials(path: Path) -> None:
    data = path.read_bytes()
    if path.suffix == ".csv":  # sample CSV files: UTF-8 BOM for Excel, CRLF as the csv module writes
        data = data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n")
    if path.relative_to(ROOT) in UPSTREAM_COPIES:
        text = data.decode("utf-8")
    else:
        assert data.isascii(), "non-ASCII characters"
        text = data.decode("ascii")
    assert b"\r" not in data, "CRLF line endings"
    for token in TOKEN.findall(text):
        assert "EXAMPLE" in token or "test" in token, f"credential-like value {token[:8]}..."
    assert not SLACK_HOOK.search(text), "Slack webhook URL"


@pytest.mark.parametrize("path", [p for p in files() if p.suffix in {".py", ".ts", ".ps1"}], ids=lambda p: p.name)
def test_source_files_carry_the_license_notice(path: Path) -> None:
    assert NOTICE in path.read_text(encoding="ascii")


@pytest.mark.parametrize("recipe", recipes(), ids=lambda p: p.name)
def test_recipe_has_readme_and_env_example(recipe: Path) -> None:
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    assert (recipe / "README.md").is_file()
    if catalog[recipe.name]["language"] in ("Python", "TypeScript", "PowerShell"):
        assert (recipe / ".env.example").is_file(), "recipes that use secrets document them in .env.example"


def test_root_files() -> None:
    for name in ("README.md", "LICENSE", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md", "CODE_OF_CONDUCT.md"):
        assert (ROOT / name).is_file(), name
    assert NOTICE in (ROOT / "LICENSE").read_text(encoding="ascii")
    assert "support@empowsec.com" in (ROOT / "SECURITY.md").read_text(encoding="ascii")
