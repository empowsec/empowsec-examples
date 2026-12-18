"""Offline tests of the HR onboarding recipe. Copyright (c) 2026 EmpowSec Corporation. MIT License."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from empowsec import CompanyClient
from hr_onboarding import (
    Change,
    PayloadError,
    Person,
    PersonioClient,
    Settings,
    SignatureError,
    apply_change,
    parse_bamboohr,
    parse_generic,
    parse_personio,
    process,
    sign_generic,
    verify_bamboohr,
    verify_generic,
    verify_personio,
)
from hr_onboarding_app import create_app
from spec_mock import example, mock_operation

PAYLOADS = Path(__file__).resolve().parent / "payloads"
SECRET = "test-secret-0123456789"
NOW = 1_800_000_000.0
EMAIL = "jane.example@example.com"


def member(**overrides: Any) -> dict[str, Any]:
    user = example("companyListUsers")["data"][0]
    user.update({"id": 42, "name": "Jane Example", "email": EMAIL, "department": "Finance", "job_title": "Analyst"})
    user.update(overrides)
    return dict(user)


def users_page(*users: dict[str, Any]) -> dict[str, Any]:
    return {"data": list(users), "meta": {"current_page": 1, "last_page": 1, "per_page": 100, "total": len(users)}}


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"secrets": {"generic": SECRET, "bamboohr": SECRET, "personio": SECRET}}
    values.update(overrides)
    return Settings(**values)


def created_user() -> dict[str, Any]:
    body: dict[str, Any] = example("companyCreateUser", "201")
    return body


# Signatures


def test_generic_signature() -> None:
    body = b'{"a": 1}'
    headers = sign_generic(body, SECRET, timestamp=int(NOW))
    verify_generic(body, headers, SECRET, now=NOW)
    verify_generic(body, {k.lower(): v for k, v in headers.items()}, SECRET, now=NOW)

    with pytest.raises(SignatureError, match="mismatch"):
        verify_generic(b'{"a": 2}', headers, SECRET, now=NOW)
    with pytest.raises(SignatureError, match="window"):
        verify_generic(body, headers, SECRET, now=NOW + 301)
    with pytest.raises(SignatureError, match="missing"):
        verify_generic(body, {}, SECRET, now=NOW)


def test_bamboohr_signature_is_body_then_timestamp() -> None:
    body = b'{"employees": []}'
    stamp = str(int(NOW))
    signature = hmac.new(SECRET.encode(), body + stamp.encode(), hashlib.sha256).hexdigest()
    verify_bamboohr(body, {"X-BambooHR-Timestamp": stamp, "X-BambooHR-Signature": signature}, SECRET, now=NOW)
    with pytest.raises(SignatureError):
        verify_bamboohr(body, {"X-BambooHR-Timestamp": stamp, "X-BambooHR-Signature": "0" * 64}, SECRET, now=NOW)
    with pytest.raises(SignatureError, match="window"):
        verify_bamboohr(body, {"X-BambooHR-Timestamp": stamp, "X-BambooHR-Signature": signature}, SECRET, now=NOW + 999)


def test_personio_signature_accepts_any_listed_signature() -> None:
    body = b'{"event_name": "person.created"}'
    stamp = str(int(NOW))
    good = hmac.new(SECRET.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    headers = {"X-Personio-Webhook-Timestamp": stamp, "X-Personio-Webhook-Signature": f"{'a' * 64}, {good}"}
    verify_personio(body, headers, SECRET, now=NOW)
    with pytest.raises(SignatureError):
        verify_personio(body, {**headers, "X-Personio-Webhook-Signature": "a" * 64}, SECRET, now=NOW)


# Parsers


def test_parse_generic() -> None:
    hired = parse_generic(json.loads((PAYLOADS / "generic-hired.json").read_text()))
    assert hired == [
        Change(
            "join",
            email=EMAIL,
            person=Person(EMAIL, "Jane Example", "Finance", "Analyst", "Berlin"),
            reference="E-1001",
        )
    ]
    terminated = parse_generic(json.loads((PAYLOADS / "generic-terminated.json").read_text()))
    assert terminated == [Change("leave", email=EMAIL, reference="E-1001")]
    assert parse_generic({"event": "employee.hired", "employee": {"id": 1}})[0].action == "skip"
    with pytest.raises(PayloadError):
        parse_generic({"event": "something.else", "employee": {}})


def test_parse_bamboohr() -> None:
    changes = parse_bamboohr(json.loads((PAYLOADS / "bamboohr.json").read_text()))
    assert [(c.action, c.email) for c in changes] == [("join", EMAIL), ("leave", "john.example@example.com")]
    assert changes[0].person == Person(EMAIL, "Jane Example", "Finance", "Analyst", "Berlin")
    assert parse_bamboohr({"employees": [{"id": "9", "fields": {}}]})[0].action == "skip"
    with pytest.raises(PayloadError):
        parse_bamboohr({})


def test_parse_personio() -> None:
    payload = json.loads((PAYLOADS / "personio-person-created.json").read_text())
    person = {"id": "343536", "email": EMAIL, "first_name": "Jane", "last_name": "Example", "status": "ACTIVE"}
    looked_up: list[str] = []

    def lookup(person_id: str) -> dict[str, Any]:
        looked_up.append(person_id)
        return person

    assert parse_personio(payload, lookup) == [
        Change("join", email=EMAIL, person=Person(EMAIL, "Jane Example"), reference="343536")
    ]
    assert looked_up == ["343536"]
    assert parse_personio(payload, lambda _: {**person, "status": "INACTIVE"})[0].action == "leave"
    assert parse_personio({**payload, "event_name": "person.deleted"}, lookup)[0].action == "skip"
    with pytest.raises(PayloadError):
        parse_personio({**payload, "payload": {"person": {"id": "../admin"}}}, lookup)


# Applying changes


def join(**person: Any) -> Change:
    values = {"email": EMAIL, "name": "Jane Example", "department": "Finance", "job_title": "Analyst"}
    values.update(person)
    return Change("join", email=EMAIL, person=Person(**values))


def test_join_creates_a_missing_user(api: respx.MockRouter, company: CompanyClient) -> None:
    listing = mock_operation(api, "companyListUsers", json=users_page())
    create = mock_operation(api, "companyCreateUser", status=201, json=created_user())

    outcome = apply_change(company, join(), settings())

    assert outcome.status == "created"
    assert listing.calls.last.request.url.params["search"] == EMAIL
    assert json.loads(create.calls.last.request.content) == {
        "name": "Jane Example",
        "email": EMAIL,
        "role": "End User",
        "department": "Finance",
        "job_title": "Analyst",
        "send_invite": True,
    }


def test_join_dry_run_writes_nothing(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_operation(api, "companyListUsers", json=users_page())
    create = mock_operation(api, "companyCreateUser", status=201, json=created_user())
    assert apply_change(company, join(), settings(dry_run=True)).status == "would_create"
    assert not create.called


def test_join_is_idempotent_and_matches_case_insensitively(api: respx.MockRouter, company: CompanyClient) -> None:
    other = member(id=7, email="jane.example@example.com.example.org")
    mock_operation(api, "companyListUsers", json=users_page(other, member(email="Jane.Example@Example.com")))
    update = mock_operation(api, "companyUpdateUser")
    create = mock_operation(api, "companyCreateUser", status=201, json=created_user())

    assert apply_change(company, join(), settings()).status == "unchanged"
    assert not update.called
    assert not create.called


def test_join_reactivates_and_updates(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_operation(api, "companyListUsers", json=users_page(member(is_active=False)))
    update = mock_operation(api, "companyUpdateUser", path="/api/v1/company/users/42")

    outcome = apply_change(company, join(department="Sales"), settings())

    assert (outcome.status, outcome.detail) == ("reactivated", "department, is_active")
    assert json.loads(update.calls.last.request.content) == {"department": "Sales", "is_active": True}


def test_join_with_an_existing_account_sends_an_invitation(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_operation(api, "companyListUsers", json=users_page())
    message = f"{EMAIL} already has an account, so we sent them an invitation. They join once they accept it."
    invitation = {
        "message": message,
        "errors": {"email": [message]},
        "error": {"code": "INVITATION_SENT", "message": message},
        "status": "invitation_sent",
        "invitation": {"email": EMAIL, "expires_at": "2026-12-24T10:00:00+00:00", "mailed": True},
    }
    mock_operation(api, "companyCreateUser", status=422, json=invitation)
    assert apply_change(company, join(), settings()).status == "invited"


def test_join_refusal_is_reported(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_operation(api, "companyListUsers", json=users_page())
    seats = example("companyCreateUser", "422")  # the spec's first 422 example: ADMIN_PROTECTED
    seats["error"]["code"] = "SEAT_LIMIT_REACHED"
    mock_operation(api, "companyCreateUser", status=422, json=seats)
    outcome = apply_change(company, join(), settings())
    assert (outcome.status, outcome.detail) == ("refused", "SEAT_LIMIT_REACHED")


def test_leave_deactivates_once(api: respx.MockRouter, company: CompanyClient) -> None:
    listing = mock_operation(api, "companyListUsers", json=users_page(member()))
    update = mock_operation(api, "companyUpdateUser", path="/api/v1/company/users/42")
    assert apply_change(company, Change("leave", email=EMAIL), settings()).status == "deactivated"
    assert json.loads(update.calls.last.request.content) == {"is_active": False}

    listing.respond(200, json=users_page(member(is_active=False)))
    assert apply_change(company, Change("leave", email=EMAIL), settings()).status == "unchanged"
    assert update.call_count == 1


def test_leave_remove_mode_and_unknown_person(api: respx.MockRouter, company: CompanyClient) -> None:
    listing = mock_operation(api, "companyListUsers", json=users_page(member()))
    remove = mock_operation(api, "companyRemoveUser", path="/api/v1/company/users/42")
    dry_run = apply_change(company, Change("leave", email=EMAIL), settings(dry_run=True, offboard_mode="remove"))
    assert dry_run.status == "would_remove"
    assert remove.call_count == 0
    assert apply_change(company, Change("leave", email=EMAIL), settings(offboard_mode="remove")).status == "removed"
    assert remove.call_count == 1

    listing.respond(200, json=users_page())
    assert apply_change(company, Change("leave", email=EMAIL), settings()).status == "not_found"


def test_leave_of_a_company_admin_is_refused(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_operation(api, "companyListUsers", json=users_page(member(role="Company Admin")))
    mock_operation(api, "companyUpdateUser", status=422, json=example("companyUpdateUser", "422"))
    outcome = apply_change(company, Change("leave", email=EMAIL), settings())
    assert (outcome.status, outcome.detail) == ("refused", "ADMIN_PROTECTED")


# Settings and Personio client


def test_settings_from_env() -> None:
    loaded = Settings.from_env({"DRY_RUN": "yes", "OFFBOARD_MODE": "Remove", "GENERIC_WEBHOOK_SECRET": "s"})
    assert (loaded.dry_run, loaded.offboard_mode, loaded.send_invite) == (True, "remove", True)
    assert loaded.secrets == {"generic": "s"}
    with pytest.raises(ValueError):
        Settings.from_env({"OFFBOARD_MODE": "delete-everything"})


def test_personio_client_reuses_its_token(api: respx.MockRouter) -> None:
    token = api.post("https://api.personio.de/v2/auth/token").respond(
        200, json={"access_token": "tok", "token_type": "Bearer", "expires_in": 86400}
    )
    person = api.get("https://api.personio.de/v2/persons/343536").respond(200, json={"id": "343536", "email": EMAIL})
    with httpx.Client() as http:
        personio = PersonioClient("id", "secret", http=http)
        assert personio.get_person("343536")["email"] == EMAIL
        personio.get_person("343536")
    assert token.call_count == 1
    assert person.calls.last.request.headers["Authorization"] == "Bearer tok"
    assert b"grant_type=client_credentials" in token.calls.last.request.content


# End to end through the web endpoint


def deliver(app_client: Any, source: str, body: bytes, headers: dict[str, str]) -> Any:
    return app_client.post(f"/webhooks/{source}", data=body, headers={"Content-Type": "application/json", **headers})


def test_endpoint_processes_a_signed_delivery_twice(api: respx.MockRouter, company: CompanyClient) -> None:
    listing = mock_operation(api, "companyListUsers", json=users_page())
    mock_operation(api, "companyCreateUser", status=201, json=created_user())
    app = create_app(settings(), client=company).test_client()
    body = (PAYLOADS / "generic-hired.json").read_bytes()

    first = deliver(app, "generic", body, sign_generic(body, SECRET))
    assert first.status_code == 200
    assert first.get_json()["results"][0]["status"] == "created"

    listing.respond(200, json=users_page(member(office_location="Berlin")))
    second = deliver(app, "generic", body, sign_generic(body, SECRET))
    assert second.get_json()["results"][0]["status"] == "unchanged"


def test_endpoint_rejects_bad_requests(api: respx.MockRouter, company: CompanyClient) -> None:
    app = create_app(settings(secrets={"generic": SECRET}), client=company).test_client()
    body = (PAYLOADS / "generic-hired.json").read_bytes()

    assert deliver(app, "generic", body, sign_generic(body, "wrong-secret")).status_code == 401
    assert deliver(app, "bamboohr", body, {}).status_code == 404
    assert deliver(app, "workday", body, {}).status_code == 404
    assert deliver(app, "generic", b"not json", sign_generic(b"not json", SECRET)).status_code == 400
    assert app.get("/healthz").get_json() == {"ok": True, "dry_run": False, "sources": ["generic"]}


def test_endpoint_asks_for_a_retry_when_the_api_fails(api: respx.MockRouter, company: CompanyClient) -> None:
    api.get(url__regex=r".*/api/v1/company/users.*").respond(
        503, json={"error": {"code": "SERVICE_UNAVAILABLE", "message": "down"}}
    )
    app = create_app(settings(), client=company).test_client()
    body = (PAYLOADS / "generic-terminated.json").read_bytes()
    assert deliver(app, "generic", body, sign_generic(body, SECRET)).status_code == 503


def test_process_personio_needs_a_lookup(company: CompanyClient) -> None:
    body = (PAYLOADS / "personio-person-created.json").read_bytes()
    stamp = str(int(NOW))
    signature = hmac.new(SECRET.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    headers = {"X-Personio-Webhook-Timestamp": stamp, "X-Personio-Webhook-Signature": signature}
    with pytest.raises(PayloadError, match="PERSONIO_CLIENT_ID"):
        process("personio", body, headers, company, settings(), now=NOW)
