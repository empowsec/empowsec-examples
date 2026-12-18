"""Turn HR webhooks (new hire, change, leaver) into EmpowSec users, idempotently.

The functions here do the work; ``hr_onboarding_app.py`` puts them behind a small web endpoint.

- ``verify_*``: check the HMAC signature of a webhook (generic JSON, BambooHR, Personio).
- ``parse_*``: turn a webhook body into ``Change`` objects (join or leave).
- ``apply_change``: look the person up in EmpowSec by e-mail address and create, update,
  reactivate, deactivate or remove them. Running the same change twice changes nothing the
  second time, so HR systems may retry deliveries safely.

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

import httpx
from empowsec import (
    CompanyClient,
    InvitationSentError,
    PermissionDeniedError,
    UnprocessableEntityError,
)
from empowsec.models import CompanyUser

SIGNATURE_TOLERANCE_SECONDS = 300
SOURCES = ("generic", "bamboohr", "personio")


class SignatureError(Exception):
    """The webhook signature is missing, wrong or too old."""


class PayloadError(Exception):
    """The webhook body is not what this recipe expects."""


@dataclass(frozen=True)
class Person:
    email: str
    name: str
    department: Optional[str] = None
    job_title: Optional[str] = None
    office_location: Optional[str] = None


@dataclass(frozen=True)
class Change:
    """``join`` (hire, change, rehire), ``leave`` (termination) or ``skip`` (nothing to do)."""

    action: str
    email: str = ""
    person: Optional[Person] = None
    reference: str = ""
    detail: str = ""


@dataclass
class Outcome:
    action: str
    email: str
    status: str
    detail: str = ""
    reference: str = ""

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class Settings:
    """Read from the environment by ``Settings.from_env()``."""

    dry_run: bool = False
    offboard_mode: str = "deactivate"
    send_invite: bool = True
    secrets: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> Settings:
        env = os.environ if environ is None else environ
        mode = env.get("OFFBOARD_MODE", "deactivate").strip().lower()
        if mode not in ("deactivate", "remove"):
            raise ValueError("OFFBOARD_MODE must be 'deactivate' or 'remove'")
        secrets = {
            "generic": env.get("GENERIC_WEBHOOK_SECRET", ""),
            "bamboohr": env.get("BAMBOOHR_WEBHOOK_KEY", ""),
            "personio": env.get("PERSONIO_WEBHOOK_SECRET", ""),
        }
        return cls(
            dry_run=_flag(env.get("DRY_RUN", "false")),
            offboard_mode=mode,
            send_invite=_flag(env.get("SEND_INVITE", "true")),
            secrets={name: value for name, value in secrets.items() if value},
        )


def _flag(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _header(headers: Mapping[str, str], name: str) -> str:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value.strip()
    return ""


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _timestamp_seconds(value: str) -> float:
    """Unix seconds (or milliseconds) or an ISO 8601 date-time."""
    try:
        number = float(value)
        return number / 1000 if number > 1e11 else number
    except ValueError:
        pass
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise SignatureError("unreadable timestamp") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


def _check_age(timestamp: str, now: Optional[float]) -> None:
    current = time.time() if now is None else now
    if abs(current - _timestamp_seconds(timestamp)) > SIGNATURE_TOLERANCE_SECONDS:
        raise SignatureError("timestamp outside the allowed window")


def verify_generic(body: bytes, headers: Mapping[str, str], secret: str, now: Optional[float] = None) -> None:
    """``X-Signature-256: sha256=<hex HMAC-SHA256 of "<X-Timestamp>.<raw body>">``, at most 5 minutes old."""
    timestamp = _header(headers, "X-Timestamp")
    signature = _header(headers, "X-Signature-256")
    if not timestamp or not signature.startswith("sha256="):
        raise SignatureError("missing X-Timestamp or X-Signature-256")
    _check_age(timestamp, now)
    expected = _hmac_hex(secret, timestamp.encode("ascii") + b"." + body)
    if not hmac.compare_digest(expected, signature[len("sha256=") :].lower()):
        raise SignatureError("signature mismatch")


def verify_bamboohr(body: bytes, headers: Mapping[str, str], secret: str, now: Optional[float] = None) -> None:
    """BambooHR: ``X-BambooHR-Signature`` = hex HMAC-SHA256 of the raw body followed by ``X-BambooHR-Timestamp``."""
    timestamp = _header(headers, "X-BambooHR-Timestamp")
    signature = _header(headers, "X-BambooHR-Signature")
    if not timestamp or not signature:
        raise SignatureError("missing X-BambooHR-Timestamp or X-BambooHR-Signature")
    try:
        _check_age(timestamp, now)
    except SignatureError as error:
        # BambooHR documents the timestamp header but not its format: check the age when it is readable.
        if str(error) != "unreadable timestamp":
            raise
    expected = _hmac_hex(secret, body + timestamp.encode("ascii"))
    if not hmac.compare_digest(expected, signature.lower()):
        raise SignatureError("signature mismatch")


def verify_personio(body: bytes, headers: Mapping[str, str], secret: str, now: Optional[float] = None) -> None:
    """Personio: ``X-Personio-Webhook-Signature`` lists hex HMAC-SHA256 values of ``"<timestamp>.<raw body>"``
    (two while a secret is being rotated); one must match."""
    timestamp = _header(headers, "X-Personio-Webhook-Timestamp")
    signatures = [part.strip().lower() for part in _header(headers, "X-Personio-Webhook-Signature").split(",")]
    if not timestamp or not any(signatures):
        raise SignatureError("missing X-Personio-Webhook-Timestamp or X-Personio-Webhook-Signature")
    _check_age(timestamp, now)
    expected = _hmac_hex(secret, timestamp.encode("ascii") + b"." + body)
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise SignatureError("signature mismatch")


VERIFIERS: dict[str, Callable[[bytes, Mapping[str, str], str, Optional[float]], None]] = {
    "generic": verify_generic,
    "bamboohr": verify_bamboohr,
    "personio": verify_personio,
}


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _name(first: Any, last: Any, fallback: Any = None) -> str:
    joined = " ".join(part for part in (_text(first), _text(last)) if part)
    return joined or _text(fallback) or ""


def parse_generic(payload: Mapping[str, Any]) -> list[Change]:
    """``{"event": "employee.hired" | "employee.updated" | "employee.terminated", "employee": {...}}``."""
    event = payload.get("event")
    employee = payload.get("employee")
    if not isinstance(employee, Mapping) or event not in ("employee.hired", "employee.updated", "employee.terminated"):
        raise PayloadError("expected 'event' (employee.hired, employee.updated, employee.terminated) and 'employee'")
    email = _text(employee.get("email"))
    reference = _text(employee.get("id")) or ""
    if not email:
        return [Change("skip", reference=reference, detail="no e-mail address")]
    if event == "employee.terminated":
        return [Change("leave", email=email, reference=reference)]
    person = Person(
        email=email,
        name=_name(employee.get("first_name"), employee.get("last_name"), employee.get("name")) or email,
        department=_text(employee.get("department")),
        job_title=_text(employee.get("job_title")),
        office_location=_text(employee.get("office_location")),
    )
    return [Change("join", email=email, person=person, reference=reference)]


def parse_bamboohr(payload: Mapping[str, Any]) -> list[Change]:
    """``{"employees": [{"id": ..., "fields": {...}, "changedFields": [...]}]}``.

    The webhook must post the fields ``workEmail``, ``firstName``, ``lastName``, ``department``,
    ``jobTitle``, ``location`` and ``status`` (``Active`` / ``Inactive``) under these names.
    """
    employees = payload.get("employees")
    if not isinstance(employees, list):
        raise PayloadError("expected an 'employees' list")
    changes: list[Change] = []
    for employee in employees:
        fields = employee.get("fields") if isinstance(employee, Mapping) else None
        reference = _text(employee.get("id")) if isinstance(employee, Mapping) else None
        if not isinstance(fields, Mapping):
            changes.append(Change("skip", reference=reference or "", detail="no 'fields'"))
            continue
        email = _text(fields.get("workEmail"))
        if not email:
            changes.append(Change("skip", reference=reference or "", detail="no workEmail"))
            continue
        if (_text(fields.get("status")) or "").lower() == "inactive":
            changes.append(Change("leave", email=email, reference=reference or ""))
            continue
        person = Person(
            email=email,
            name=_name(fields.get("firstName"), fields.get("lastName")) or email,
            department=_text(fields.get("department")),
            job_title=_text(fields.get("jobTitle")),
            office_location=_text(fields.get("location")),
        )
        changes.append(Change("join", email=email, person=person, reference=reference or ""))
    return changes


PersonLookup = Callable[[str], Mapping[str, Any]]


def parse_personio(payload: Mapping[str, Any], lookup: PersonLookup) -> list[Change]:
    """Personio v2 events carry only the person's id; ``lookup`` fetches the person (see ``PersonioClient``).

    ``person.created`` / ``person.updated``: ``status`` ``INACTIVE`` means leave, anything else join.
    ``person.deleted``: the person is gone from Personio, so the e-mail address is unknown: skipped.
    """
    event = payload.get("event_name")
    person_ref = payload.get("payload", {}).get("person", {}) if isinstance(payload.get("payload"), Mapping) else {}
    person_id = _text(person_ref.get("id")) if isinstance(person_ref, Mapping) else None
    if event not in ("person.created", "person.updated", "person.deleted") or not person_id:
        raise PayloadError(
            "expected event_name person.created, person.updated or person.deleted with payload.person.id"
        )
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", person_id):
        raise PayloadError("unexpected person id")
    if event == "person.deleted":
        return [Change("skip", reference=person_id, detail="person.deleted carries no e-mail address")]
    person = lookup(person_id)
    email = _text(person.get("email"))
    if not email:
        return [Change("skip", reference=person_id, detail="person has no e-mail address")]
    if (_text(person.get("status")) or "").upper() == "INACTIVE":
        return [Change("leave", email=email, reference=person_id)]
    name = _name(person.get("first_name"), person.get("last_name"), person.get("preferred_name")) or email
    return [Change("join", email=email, person=Person(email=email, name=name), reference=person_id)]


class PersonioClient:
    """Minimal Personio API v2 reader: an access token (client credentials) and ``GET /v2/persons/{id}``.

    Needs a Personio API client with the scope ``personio:persons:read``.
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        base_url: str = "https://api.personio.de",
        http: Optional[httpx.Client] = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._base_url = base_url.rstrip("/")
        self._http = http or httpx.Client(timeout=30.0, follow_redirects=False)
        self._token = ""
        self._token_expires = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        response = self._http.post(
            f"{self._base_url}/v2/auth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        response.raise_for_status()
        answer = response.json()
        self._token = str(answer["access_token"])
        self._token_expires = time.time() + float(answer.get("expires_in", 3600))
        return self._token

    def get_person(self, person_id: str) -> Mapping[str, Any]:
        response = self._http.get(
            f"{self._base_url}/v2/persons/{person_id}",
            headers={"Authorization": f"Bearer {self._access_token()}", "Accept": "application/json"},
        )
        response.raise_for_status()
        person: Mapping[str, Any] = response.json()
        return person


def find_member(client: CompanyClient, email: str) -> Optional[CompanyUser]:
    """The member with exactly this e-mail address (case-insensitive), active or not."""
    wanted = email.strip().lower()
    for user in client.users.list(search=email.strip(), per_page=100):
        if user["email"].lower() == wanted:
            return user
    return None


def apply_change(client: CompanyClient, change: Change, settings: Settings) -> Outcome:
    """Bring EmpowSec in line with one change. Safe to repeat."""
    outcome = Outcome(action=change.action, email=change.email, status="skipped", reference=change.reference)
    if change.action == "skip":
        outcome.detail = change.detail
        return outcome
    try:
        user = find_member(client, change.email)
        if change.action == "join" and change.person is not None:
            return _join(client, change.person, user, settings, outcome)
        if change.action == "leave":
            return _leave(client, user, settings, outcome)
    except (UnprocessableEntityError, PermissionDeniedError) as error:
        # For example ADMIN_PROTECTED (an API key cannot change a Company Admin), SEAT_LIMIT_REACHED,
        # SSO_DOMAIN_CLAIMED or USER_ABOVE_OWN: a person has to look at it, retrying will not help.
        outcome.status = "refused"
        outcome.detail = error.code or error.message
        return outcome
    raise ValueError(f"unknown action {change.action!r}")


def _join(
    client: CompanyClient, person: Person, user: Optional[CompanyUser], settings: Settings, outcome: Outcome
) -> Outcome:
    if user is None:
        if settings.dry_run:
            outcome.status = "would_create"
            return outcome
        try:
            optional = {
                name: getattr(person, name)
                for name in ("department", "job_title", "office_location")
                if getattr(person, name) is not None
            }
            client.users.create(name=person.name, email=person.email, send_invite=settings.send_invite, **optional)
        except InvitationSentError:
            outcome.status = "invited"
            outcome.detail = "the address already has an EmpowSec account; it joins once the invitation is accepted"
            return outcome
        except UnprocessableEntityError:
            # A parallel delivery of the same webhook may have created the user a moment ago.
            if find_member(client, person.email) is None:
                raise
            outcome.status = "unchanged"
            return outcome
        outcome.status = "created"
        return outcome

    updates: dict[str, Any] = {}
    if not user["is_active"]:
        updates["is_active"] = True
    for name in ("department", "job_title", "office_location"):
        value = getattr(person, name)
        if value is not None and value != user.get(name):
            updates[name] = value
    if not updates:
        outcome.status = "unchanged"
        return outcome
    outcome.detail = ", ".join(sorted(updates))
    if settings.dry_run:
        outcome.status = "would_reactivate" if "is_active" in updates else "would_update"
        return outcome
    client.users.update(user["id"], **updates)
    outcome.status = "reactivated" if "is_active" in updates else "updated"
    return outcome


def _leave(client: CompanyClient, user: Optional[CompanyUser], settings: Settings, outcome: Outcome) -> Outcome:
    if user is None:
        outcome.status = "not_found"
        return outcome
    if settings.offboard_mode == "remove":
        if settings.dry_run:
            outcome.status = "would_remove"
            return outcome
        client.users.remove(user["id"])
        outcome.status = "removed"
        return outcome
    if not user["is_active"]:
        outcome.status = "unchanged"
        return outcome
    if settings.dry_run:
        outcome.status = "would_deactivate"
        return outcome
    client.users.update(user["id"], is_active=False)
    outcome.status = "deactivated"
    return outcome


def process(
    source: str,
    body: bytes,
    headers: Mapping[str, str],
    client: CompanyClient,
    settings: Settings,
    *,
    personio_lookup: Optional[PersonLookup] = None,
    now: Optional[float] = None,
) -> list[Outcome]:
    """Verify, parse and apply one webhook delivery."""
    secret = settings.secrets.get(source)
    if source not in VERIFIERS or not secret:
        raise PayloadError(f"source {source!r} is not configured")
    VERIFIERS[source](body, headers, secret, now)
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise PayloadError("the body is not JSON") from error
    if not isinstance(payload, Mapping):
        raise PayloadError("the body is not a JSON object")
    if source == "generic":
        changes: Iterable[Change] = parse_generic(payload)
    elif source == "bamboohr":
        changes = parse_bamboohr(payload)
    else:
        if personio_lookup is None:
            raise PayloadError("Personio needs PERSONIO_CLIENT_ID and PERSONIO_CLIENT_SECRET")
        changes = parse_personio(payload, personio_lookup)
    return [apply_change(client, change, settings) for change in changes]


def sign_generic(body: bytes, secret: str, timestamp: Optional[int] = None) -> dict[str, str]:
    """Headers for a generic delivery: use this in the system that sends the webhook (and in tests)."""
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    signature = _hmac_hex(secret, stamp.encode("ascii") + b"." + body)
    return {"X-Timestamp": stamp, "X-Signature-256": f"sha256={signature}"}
