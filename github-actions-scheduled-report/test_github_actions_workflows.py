"""Checks of the workflow recipes (offline). Copyright (c) 2026 EmpowSec Corporation. MIT License."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORKFLOWS = sorted(HERE.glob("*.yml"))


def load(path: Path) -> dict[str, Any]:
    document: dict[Any, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    if True in document:  # YAML 1.1 reads the key "on" as a boolean
        document["on"] = document.pop(True)
    return document


def steps(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for job in document["jobs"].values() for step in job["steps"]]


def test_there_are_workflows() -> None:
    assert [path.name for path in WORKFLOWS] == ["monthly-phishing-report.yml", "weekly-risk-summary.yml"]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_workflow_is_safe_and_points_at_real_files(path: Path) -> None:
    document = load(path)
    readme = (HERE / "README.md").read_text(encoding="utf-8")

    assert document["permissions"] == {"contents": "read"}
    assert "schedule" in document["on"]
    assert "workflow_dispatch" in document["on"]
    for job in document["jobs"].values():
        assert job["timeout-minutes"] <= 15

    for step in steps(document):
        if "uses" in step:
            assert re.fullmatch(r"actions/[a-z-]+@v\d+", step["uses"]), step["uses"]
        run = step.get("run", "")
        assert "secrets." not in run, "secrets go through env:, never into the command line"
        for script in re.findall(r"python ([\w./-]+\.py)", run):
            assert (ROOT / script).is_file(), script
        for requirements in re.findall(r"pip install -r ([\w./-]+)", run):
            assert (ROOT / requirements).is_file(), requirements
        for name, value in step.get("env", {}).items():
            for secret in re.findall(r"secrets\.([A-Z_]+)", str(value)):
                assert secret == name
                assert f"`{secret}`" in readme, f"{secret} is not explained in the README"


def test_report_workflow_refuses_public_repositories() -> None:
    first = steps(load(HERE / "monthly-phishing-report.yml"))[0]
    assert first["if"] == "${{ !github.event.repository.private }}"
    assert "exit 1" in first["run"]
