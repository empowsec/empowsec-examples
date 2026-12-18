"""Shared pytest fixtures for the Python recipes. Every test runs offline.

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import respx
from empowsec import CompanyClient, PartnerClient
from spec_mock import BASE_URL

COMPANY_KEY = "csk_test_EXAMPLEcompanyKEY0000000000000000"
PARTNER_KEY = "rsk_test_EXAMPLEpartnerKEY0000000000000000"

ENVIRONMENT = (
    "EMPOWSEC_API_KEY",
    "EMPOWSEC_CLIENT_ID",
    "EMPOWSEC_CLIENT_SECRET",
    "EMPOWSEC_BASE_URL",
    "TEAMS_WEBHOOK_URL",
    "DRY_RUN",
    "OFFBOARD_MODE",
)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def api() -> Iterator[respx.MockRouter]:
    """Answers HTTP requests; a request without a matching route fails the test."""
    with respx.mock(assert_all_called=False, assert_all_mocked=True) as router:
        yield router


@pytest.fixture
def company(api: respx.MockRouter) -> Iterator[CompanyClient]:
    with CompanyClient(COMPANY_KEY, base_url=BASE_URL, max_retries=0) as client:
        yield client


@pytest.fixture
def partner(api: respx.MockRouter) -> Iterator[PartnerClient]:
    with PartnerClient(PARTNER_KEY, base_url=BASE_URL, max_retries=0) as client:
        yield client


@pytest.fixture
def api_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Credentials and base URL for recipes that build their own client from the environment."""
    monkeypatch.setenv("EMPOWSEC_BASE_URL", BASE_URL)
    monkeypatch.setenv("EMPOWSEC_API_KEY", COMPANY_KEY)
