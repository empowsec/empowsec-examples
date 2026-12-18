"""Offline tests of the Teams weekly summary. Copyright (c) 2026 EmpowSec Corporation. MIT License."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import httpx
import pytest
import respx
import weekly_risk_summary_teams as recipe
from empowsec import CompanyClient
from spec_mock import example, mock_operation

WEBHOOK = "https://prod-00.example.com/workflows/abc/triggers/manual/paths/invoke?sig=SECRETSIG"
TODAY = dt.date(2026, 12, 18)


def mock_reports(api: respx.MockRouter) -> dict[str, respx.Route]:
    return {
        "risk": mock_operation(api, "companyRiskScores"),
        "phishing": mock_operation(api, "companyPhishingReport"),
        "training": mock_operation(api, "companyTrainingReport"),
    }


def all_text(card: dict[str, Any]) -> str:
    return json.dumps(card)


def test_date_range_covers_the_last_seven_days_including_today() -> None:
    assert recipe.date_range(7, TODAY) == (dt.date(2026, 12, 12), TODAY)
    with pytest.raises(ValueError):
        recipe.date_range(0, TODAY)


def test_collect_asks_for_the_date_range(api: respx.MockRouter, company: CompanyClient) -> None:
    routes = mock_reports(api)
    summary = recipe.collect(company, days=7, today=TODAY)

    phishing_query = routes["phishing"].calls.last.request.url.params
    assert phishing_query["start_date"] == "2026-12-12"
    assert phishing_query["end_date"] == "2026-12-18"
    assert routes["training"].calls.last.request.url.params["start_date"] == "2026-12-12"
    assert summary.risk["summary"]["total_users"] == 47


def test_card_shows_the_figures_of_the_reports(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_reports(api)
    card = recipe.build_card(recipe.collect(company, today=TODAY))
    facts = {
        fact["title"]: fact["value"] for block in card["body"] if block["type"] == "FactSet" for fact in block["facts"]
    }

    assert card["type"] == "AdaptiveCard"
    assert card["version"] == "1.4"
    assert facts["Members scored"] == "47"
    assert facts["Average risk score"] == "31.4 / 100"
    assert facts["Critical (76-100)"] == "1"
    assert facts["Sales"] == "38.5 (12 members)"
    assert facts["Click rate"] == "7.4 %"
    assert facts["Report rate"] == "23.7 %"
    assert facts["Completion rate"] == "75.0 %"
    assert facts["Overdue now"] == "6"
    assert "2026-12-12 to 2026-12-18 (UTC)" in all_text(card)


def test_names_appear_only_when_asked_for(api: respx.MockRouter, company: CompanyClient) -> None:
    mock_reports(api)
    summary = recipe.collect(company, today=TODAY)

    assert "John Roe" not in all_text(recipe.build_card(summary))
    assert "john.roe@" not in all_text(recipe.build_card(summary, include_top_users=True))
    assert "John Roe" in all_text(recipe.build_card(summary, include_top_users=True))


def test_empty_period_says_so(api: respx.MockRouter, company: CompanyClient) -> None:
    phishing = example("companyPhishingReport")
    phishing["data"]["summary"]["total_campaigns"] = 0
    training = example("companyTrainingReport")
    training["data"]["summary"]["total_assignments"] = 0
    risk = example("companyRiskScores")
    risk["data"]["by_department"] = []
    mock_operation(api, "companyRiskScores", json=risk)
    mock_operation(api, "companyPhishingReport", json=phishing)
    mock_operation(api, "companyTrainingReport", json=training)

    text = all_text(recipe.build_card(recipe.collect(company, today=TODAY)))
    assert "No e-mail campaigns were created in this period." in text
    assert "No training was assigned in this period." in text
    assert "highest average risk" not in text


def test_teams_envelope_wraps_the_card() -> None:
    message = recipe.teams_message({"type": "AdaptiveCard"})
    attachment = message["attachments"][0]
    assert message["type"] == "message"
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert attachment["content"] == {"type": "AdaptiveCard"}


def test_post_sends_the_message(api: respx.MockRouter) -> None:
    route = api.post(WEBHOOK).respond(202)
    with httpx.Client() as http:
        assert recipe.post_to_teams(WEBHOOK, {"type": "message"}, http) == 202
    assert json.loads(route.calls.last.request.content) == {"type": "message"}


def test_post_error_does_not_reveal_the_webhook_url(api: respx.MockRouter) -> None:
    api.post(WEBHOOK).respond(400)
    with httpx.Client() as http, pytest.raises(RuntimeError) as raised:
        recipe.post_to_teams(WEBHOOK, {}, http)
    assert "SECRETSIG" not in str(raised.value)
    with pytest.raises(ValueError):
        recipe.post_to_teams("http://example.com/hook", {})


@pytest.mark.usefixtures("api_env")
def test_dry_run_prints_the_message_and_posts_nothing(
    api: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    mock_reports(api)
    webhook = api.post(WEBHOOK)

    assert recipe.main(["--dry-run"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["attachments"][0]["content"]["type"] == "AdaptiveCard"
    assert not webhook.called


@pytest.mark.usefixtures("api_env")
def test_main_posts_to_the_webhook(
    api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    mock_reports(api)
    webhook = api.post(WEBHOOK).respond(202)
    monkeypatch.setenv("TEAMS_WEBHOOK_URL", WEBHOOK)

    assert recipe.main([]) == 0
    assert webhook.called
    assert "SECRETSIG" not in capsys.readouterr().out


def test_main_needs_a_webhook_url(capsys: pytest.CaptureFixture[str]) -> None:
    assert recipe.main([]) == 2
    assert "TEAMS_WEBHOOK_URL" in capsys.readouterr().err


@pytest.mark.usefixtures("api_env")
def test_main_reports_api_errors(api: respx.MockRouter, capsys: pytest.CaptureFixture[str]) -> None:
    mock_operation(api, "companyRiskScores", status=403, json=example("companyRiskScores", "403"))
    assert recipe.main(["--dry-run"]) == 1
    assert "EmpowSec API error" in capsys.readouterr().err
