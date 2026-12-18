"""Offline HTTP mocking built from the examples in spec/empowsec-api.yaml.

The recipe tests never reach the network: respx answers every request, and the answers are the
response examples of the published OpenAPI description (changed where a test needs other figures).

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import copy
import functools
import re
from pathlib import Path
from typing import Any, Optional, Union

import respx
import yaml

ROOT = Path(__file__).resolve().parent.parent
SPEC_FILE = ROOT / "spec" / "empowsec-api.yaml"
BASE_URL = "https://api.empowsec.test"
HTTP_METHODS = ("get", "post", "put", "patch", "delete")


@functools.lru_cache(maxsize=1)
def load_spec() -> dict[str, Any]:
    with SPEC_FILE.open(encoding="utf-8") as handle:
        spec: dict[str, Any] = yaml.safe_load(handle)
    return spec


@functools.cache
def operations() -> dict[str, tuple[str, str, dict[str, Any]]]:
    """operationId -> (METHOD, path, operation object)."""
    found: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for path, item in load_spec()["paths"].items():
        for method in HTTP_METHODS:
            if method in item:
                operation = item[method]
                found[operation["operationId"]] = (method.upper(), path, operation)
    return found


def path_pattern(path: str) -> re.Pattern[str]:
    """A regular expression matching a spec path with any value in its ``{parameters}``."""
    parts = re.split(r"(\{[^}]+\})", path)
    regex = "".join("[^/]+" if part.startswith("{") else re.escape(part) for part in parts)
    return re.compile(regex)


def resolve(node: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        target: Any = load_spec()
        for key in node["$ref"].lstrip("#/").split("/"):
            target = target[key]
        node = target
    return node


def example(operation_id: str, status: str = "200") -> Any:
    """A deep copy of the first response example of an operation."""
    _, _, operation = operations()[operation_id]
    response = resolve(operation["responses"][status])
    media = response["content"]["application/json"]
    if "example" in media:
        return copy.deepcopy(media["example"])
    first = next(iter(media["examples"].values()))
    return copy.deepcopy(first["value"])


def mock_operation(
    router: respx.MockRouter,
    operation_id: str,
    *,
    json: Any = None,
    status: int = 200,
    path: Optional[str] = None,
    headers: Optional[dict[str, str]] = None,
) -> respx.Route:
    """Answer an operation with ``json`` (default: the spec's example for ``status``).

    ``path`` narrows the route to one concrete path, for example ``/api/v1/company/users/42``.
    """
    method, spec_path, _ = operations()[operation_id]
    body = json if json is not None else example(operation_id, str(status))
    if path is not None:
        if not path_pattern(spec_path).fullmatch(path):
            raise AssertionError(f"{path} does not match {spec_path} of {operation_id}")
        route = router.route(method=method, path=path)
    else:
        route = router.route(method=method, path__regex=f"^{path_pattern(spec_path).pattern}$")
    return route.respond(status, json=body, headers=headers)


def scope_alternatives(operation_id: str) -> list[frozenset[str]]:
    """The scope sets of which a credential needs one (empty list: no scope, e.g. token endpoints)."""
    _, _, operation = operations()[operation_id]
    security = operation.get("security", load_spec().get("security", []))
    return [frozenset(scope for scopes in requirement.values() for scope in scopes) for requirement in security]


def parameter_names(operation_id: str, location: str = "query") -> set[str]:
    _method, path, operation = operations()[operation_id]
    item = load_spec()["paths"][path]
    parameters = [resolve(p) for p in item.get("parameters", []) + operation.get("parameters", [])]
    return {p["name"] for p in parameters if p["in"] == location}


def request_schema(operation_id: str) -> dict[str, Any]:
    _, _, operation = operations()[operation_id]
    return resolve(operation["requestBody"]["content"]["application/json"]["schema"])


_JSON_TYPES: dict[str, Union[type, tuple[type, ...]]] = {
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "array": list,
    "object": dict,
}


def validate(value: Any, schema: dict[str, Any], where: str = "body") -> list[str]:
    """Problems of ``value`` against a (simple) schema: required, unknown properties, types, array items."""
    schema = resolve(schema)
    problems: list[str] = []
    types = schema.get("type")
    allowed = [types] if isinstance(types, str) else list(types or [])
    if allowed:
        ok = any(
            (value is None if name == "null" else isinstance(value, _JSON_TYPES[name]))
            and not (name in ("integer", "number") and isinstance(value, bool))
            for name in allowed
        )
        if not ok:
            problems.append(f"{where}: expected {allowed}, got {type(value).__name__}")
    if isinstance(value, dict) and "properties" in schema:
        for name in schema.get("required", []):
            if name not in value:
                problems.append(f"{where}: missing {name}")
        for name, item in value.items():
            if name not in schema["properties"]:
                problems.append(f"{where}: unknown property {name}")
            else:
                problems.extend(validate(item, schema["properties"][name], f"{where}.{name}"))
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            problems.extend(validate(item, schema["items"], f"{where}[{index}]"))
    return problems
