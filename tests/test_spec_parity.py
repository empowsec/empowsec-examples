"""Every recipe uses only operations of spec/empowsec-api.yaml, and catalog.json and the READMEs say
exactly which operations and scopes each recipe needs.

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from spec_mock import (
    ROOT,
    load_spec,
    operations,
    path_pattern,
    request_schema,
    scope_alternatives,
    validate,
)

CATALOG: dict[str, dict[str, Any]] = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
NOT_RECIPES = {".git", ".github", ".venv", "spec", "scripts", "tests", "node_modules", "__pycache__"}
TEXT_SUFFIXES = {".py", ".ts", ".ps1", ".json", ".md", ".yml", ".example"}
CODE_SUFFIXES = {".py", ".ts", ".ps1"}

# Client methods of the empowsec (Python) and @empowsec/api (TypeScript) packages -> operationId.
COMPANY_METHODS = {
    "reports.risk_scores": "companyRiskScores",
    "reports.riskScores": "companyRiskScores",
    "reports.phishing": "companyPhishingReport",
    "reports.training": "companyTrainingReport",
    "reports.sms": "companySmsReport",
    "reports.voice": "companyVoiceReport",
    "users.list": "companyListUsers",
    "users.create": "companyCreateUser",
    "users.update": "companyUpdateUser",
    "users.remove": "companyRemoveUser",
}
PARTNER_METHODS = {
    "reports.usage": "partnerUsageReport",
    "reports.training": "partnerTrainingReport",
    "reports.phishing": "partnerPhishingReport",
    "reports.sms": "partnerSmsReport",
    "reports.voice": "partnerVoiceReport",
}
METHOD_CALL = re.compile(r"\bclient\.((?:users|reports)\.\w+)\(")
API_PATH = re.compile(r"/api/v1/(?:reseller|company)/[A-Za-z0-9_{}./-]*[A-Za-z0-9_}]")


def recipe_dirs() -> list[str]:
    return sorted(
        path.name
        for path in ROOT.iterdir()
        if path.is_dir() and path.name not in NOT_RECIPES and not path.name.startswith(".")
    )


def recipe_files(recipe: str, suffixes: set[str], *, tests: bool = True) -> list[Path]:
    found = []
    for path in sorted((ROOT / recipe).rglob("*")):
        if "node_modules" in path.parts or "dist" in path.parts or not path.is_file():
            continue
        if path.suffix not in suffixes and path.name not in {".env.example"}:
            continue
        is_test = (
            path.name.startswith("test_") or ".test." in path.name or "tests" in path.parts or "test" in path.parts
        )
        if is_test and not tests:
            continue
        found.append(path)
    return found


def operations_of_path(path: str) -> list[str]:
    path = re.sub(r"\{\d+\}", "1", path)  # PowerShell format placeholders such as {0}
    return [
        operation_id
        for operation_id, (_, spec_path, _) in operations().items()
        if path_pattern(spec_path).fullmatch(path)
    ]


def detected_operations(recipe: str) -> set[str]:
    """Operations the recipe's code really calls (client methods, or paths for PowerShell)."""
    methods = PARTNER_METHODS if CATALOG[recipe]["api"] == "Partner" else COMPANY_METHODS
    found: set[str] = set()
    for path in recipe_files(recipe, CODE_SUFFIXES, tests=False):
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".ps1":
            for api_path in API_PATH.findall(text):
                candidates = operations_of_path(api_path)
                gets = [op for op in candidates if operations()[op][0] == "GET"]
                found.update(gets or candidates)
            continue
        for call in METHOD_CALL.findall(text):
            assert call in methods, f"{path.name}: add {call} to the method table of this test"
            found.add(methods[call])
    return found


def test_catalog_lists_every_recipe_folder() -> None:
    assert sorted(CATALOG) == recipe_dirs()


@pytest.mark.parametrize("recipe", sorted(CATALOG))
def test_catalog_operations_exist_and_scopes_suffice(recipe: str) -> None:
    entry = CATALOG[recipe]
    scopes = set(entry["scopes"])
    prefix = "partner" if entry["api"] == "Partner" else "company"
    for operation_id in entry["operations"]:
        assert operation_id in operations(), f"{operation_id} is not in the API description"
        assert operation_id.startswith(prefix)
        alternatives = scope_alternatives(operation_id)
        assert not alternatives or any(needed <= scopes for needed in alternatives), (
            f"{recipe}: {operation_id} needs one of {[sorted(a) for a in alternatives]}"
        )


@pytest.mark.parametrize("recipe", sorted(CATALOG))
def test_readme_names_every_scope(recipe: str) -> None:
    readme = (ROOT / recipe / "README.md").read_text(encoding="utf-8")
    for scope in CATALOG[recipe]["scopes"]:
        assert f"`{scope}`" in readme, f"{recipe}/README.md does not mention `{scope}`"


@pytest.mark.parametrize(
    "recipe",
    [name for name, entry in sorted(CATALOG.items()) if entry["language"] in ("Python", "TypeScript", "PowerShell")],
)
def test_code_calls_exactly_the_catalog_operations(recipe: str) -> None:
    assert detected_operations(recipe) == set(CATALOG[recipe]["operations"])


@pytest.mark.parametrize("recipe", sorted(CATALOG))
def test_every_api_path_mentioned_exists(recipe: str) -> None:
    for path in recipe_files(recipe, TEXT_SUFFIXES):
        for api_path in API_PATH.findall(path.read_text(encoding="utf-8")):
            assert operations_of_path(api_path), f"{path.relative_to(ROOT)}: {api_path} is not in the API description"


def test_paths_in_root_readme_exist() -> None:
    for api_path in API_PATH.findall((ROOT / "README.md").read_text(encoding="utf-8")):
        assert operations_of_path(api_path), api_path


def test_path_detection_and_validation_catch_mistakes() -> None:
    assert operations_of_path("/api/v1/company/users/42/training") == ["companyGetUserTraining"]
    assert operations_of_path("/api/v1/company/users/{0}/training") == ["companyGetUserTraining"]
    assert operations_of_path("/api/v1/company/no-such-thing") == []
    schema = request_schema("companyCreateUser")
    assert validate({"name": "Jane Example", "email": "jane@example.com", "role": "End User"}, schema) == []
    assert validate({"name": "Jane Example", "email": "jane@example.com"}, schema) == ["body: missing role"]
    assert validate({"name": "J", "email": "j@example.com", "role": "End User", "manager": "x"}, schema) == [
        "body: unknown property manager"
    ]


def test_spec_copy_is_the_published_description() -> None:
    spec = load_spec()
    assert spec["openapi"].startswith("3.1")
    assert spec["servers"][0]["url"] == "https://app.empowsec.com"
    assert spec["info"]["license"]["identifier"] == "MIT"
