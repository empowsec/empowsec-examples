"""The ready-made requests match the API description. Copyright (c) 2026 EmpowSec Corporation. MIT License."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from spec_mock import operations, parameter_names, path_pattern, request_schema, scope_alternatives, validate

FILES = sorted((Path(__file__).resolve().parent / "requests").glob("*.json"))


def load(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def test_there_are_requests() -> None:
    assert len(FILES) == 6


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_request_matches_the_spec(path: Path) -> None:
    request = load(path)
    method, spec_path, operation = operations()[request["operationId"]]
    url = urlsplit(request["url"])

    assert request["method"] == method
    assert (url.scheme, url.netloc, url.query) == ("https", "app.empowsec.com", "")
    assert path_pattern(spec_path).fullmatch(url.path), f"{url.path} does not match {spec_path}"
    assert set(request.get("query", {})) <= parameter_names(request["operationId"])
    assert any(request["scope"] in scopes for scopes in scope_alternatives(request["operationId"]))

    headers = request["headers"]
    assert headers["Authorization"] == "Bearer csk_your_key"
    assert headers["Accept"] == "application/json"
    if "requestBody" in operation:
        assert headers["Content-Type"] == "application/json"
        assert validate(request["body"], request_schema(request["operationId"])) == []
    else:
        assert "body" not in request
