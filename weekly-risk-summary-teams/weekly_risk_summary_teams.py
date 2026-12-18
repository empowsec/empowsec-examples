"""Post a weekly EmpowSec security awareness summary to a Microsoft Teams channel.

Reads the risk score distribution, the e-mail phishing report and the training report of the last
seven days from the EmpowSec Company API and posts them as an Adaptive Card to a Teams Workflows
webhook ("Post to a channel when a webhook request is received").

    export EMPOWSEC_API_KEY="csk_..."            # scope: reports:read
    export TEAMS_WEBHOOK_URL="https://..."       # from the Teams workflow
    python weekly_risk_summary_teams.py --dry-run    # print the card, post nothing
    python weekly_risk_summary_teams.py

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Optional

import httpx
from empowsec import CompanyClient, EmpowSecError
from empowsec.models import CompanyPhishingReport, CompanyTrainingReport, RiskScoreReport

DEFAULT_TITLE = "EmpowSec weekly security awareness summary"
DEFAULT_APP_URL = "https://app.empowsec.com"


@dataclass
class WeeklySummary:
    """The figures of one summary, as the API returned them."""

    start: dt.date
    end: dt.date
    risk: RiskScoreReport
    phishing: CompanyPhishingReport
    training: CompanyTrainingReport


def date_range(days: int, today: Optional[dt.date] = None) -> tuple[dt.date, dt.date]:
    """The last ``days`` days including today (``end_date`` is inclusive in the API)."""
    if days < 1:
        raise ValueError("days must be at least 1")
    end = today or dt.datetime.now(dt.timezone.utc).date()
    return end - dt.timedelta(days=days - 1), end


def collect(client: CompanyClient, days: int = 7, today: Optional[dt.date] = None) -> WeeklySummary:
    """Fetch the three reports (three API requests, scope ``reports:read``)."""
    start, end = date_range(days, today)
    return WeeklySummary(
        start=start,
        end=end,
        risk=client.reports.risk_scores(),
        phishing=client.reports.phishing(start_date=start, end_date=end),
        training=client.reports.training(start_date=start, end_date=end),
    )


def percent(value: float) -> str:
    return f"{value:.1f} %"


def _facts(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    return {"type": "FactSet", "facts": [{"title": title, "value": value} for title, value in pairs]}


def _heading(text: str) -> dict[str, Any]:
    return {"type": "TextBlock", "text": text, "weight": "Bolder", "spacing": "Medium", "wrap": True}


def _note(text: str) -> dict[str, Any]:
    return {"type": "TextBlock", "text": text, "isSubtle": True, "size": "Small", "wrap": True}


def build_card(
    summary: WeeklySummary,
    *,
    title: str = DEFAULT_TITLE,
    include_top_users: bool = False,
    app_url: str = DEFAULT_APP_URL,
) -> dict[str, Any]:
    """An Adaptive Card 1.4 with the risk, phishing and training figures."""
    risk = summary.risk["summary"]
    distribution = risk["distribution"]
    phishing = summary.phishing["summary"]
    training = summary.training["summary"]

    body: list[dict[str, Any]] = [
        {"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Large", "wrap": True},
        _note(f"{summary.start.isoformat()} to {summary.end.isoformat()} (UTC)"),
        _heading("Human risk"),
        _facts(
            [
                ("Members scored", str(risk["total_users"])),
                ("Average risk score", f"{risk['average_risk_score']:.1f} / 100"),
                ("Low (0-25)", str(distribution["low"])),
                ("Medium (26-50)", str(distribution["medium"])),
                ("High (51-75)", str(distribution["high"])),
                ("Critical (76-100)", str(distribution["critical"])),
            ]
        ),
    ]

    departments = sorted(summary.risk["by_department"], key=lambda row: row["average_risk_score"], reverse=True)[:3]
    if departments:
        body.append(_heading("Departments with the highest average risk"))
        body.append(
            _facts(
                [
                    (row["department"], f"{row['average_risk_score']:.1f} ({row['user_count']} members)")
                    for row in departments
                ]
            )
        )

    if include_top_users and summary.risk["top_risk_users"]:
        body.append(_heading("Members with the highest risk scores"))
        body.append(_facts([(row["name"], str(row["risk_score"])) for row in summary.risk["top_risk_users"][:5]]))

    body.append(_heading("Phishing simulations (e-mail)"))
    if phishing["total_campaigns"] == 0:
        body.append(_note("No e-mail campaigns were created in this period."))
    else:
        body.append(
            _facts(
                [
                    ("Campaigns", str(phishing["total_campaigns"])),
                    ("E-mails sent", str(phishing["total_emails_sent"])),
                    ("Click rate", percent(phishing["click_rate"])),
                    ("Report rate", percent(phishing["report_rate"])),
                ]
            )
        )
        body.append(_note("Campaigns created in this period; rates are over e-mails actually sent."))

    body.append(_heading("Training"))
    if training["total_assignments"] == 0:
        body.append(_note("No training was assigned in this period."))
    else:
        body.append(
            _facts(
                [
                    ("Assignments", str(training["total_assignments"])),
                    ("Completed", str(training["completed"])),
                    ("Completion rate", percent(training["completion_rate"])),
                    ("Overdue now", str(training["overdue"])),
                ]
            )
        )
        body.append(_note("Assignments created in this period."))

    return {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
        "actions": [{"type": "Action.OpenUrl", "title": "Open EmpowSec", "url": app_url}],
    }


def teams_message(card: dict[str, Any]) -> dict[str, Any]:
    """The envelope a Teams Workflows webhook expects around an Adaptive Card."""
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}
        ],
    }


def post_to_teams(webhook_url: str, message: dict[str, Any], http: Optional[httpx.Client] = None) -> int:
    """POST the message; returns the HTTP status (Workflows answers 202 Accepted)."""
    if not webhook_url.startswith("https://"):
        raise ValueError("TEAMS_WEBHOOK_URL must start with https://")
    client = http or httpx.Client(timeout=30.0, follow_redirects=False)
    try:
        response = client.post(webhook_url, json=message)
        if response.status_code >= 400:
            # The URL carries a signature: never print it, only the status.
            raise RuntimeError(f"Teams webhook answered HTTP {response.status_code}")
        return response.status_code
    finally:
        if http is None:
            client.close()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Post the weekly EmpowSec summary to Microsoft Teams.")
    parser.add_argument("--days", type=int, default=7, help="days to cover, including today (default 7)")
    parser.add_argument("--dry-run", action="store_true", help="print the Teams message as JSON, post nothing")
    parser.add_argument(
        "--include-top-users", action="store_true", help="also list the 5 members with the highest risk scores"
    )
    parser.add_argument("--title", default=os.environ.get("SUMMARY_TITLE", DEFAULT_TITLE))
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")

    webhook_url = os.environ.get("TEAMS_WEBHOOK_URL", "")
    if not args.dry_run and not webhook_url:
        print("Set TEAMS_WEBHOOK_URL (or use --dry-run).", file=sys.stderr)
        return 2

    try:
        with CompanyClient() as client:
            summary = collect(client, days=args.days)
    except EmpowSecError as error:
        print(f"EmpowSec API error: {error}", file=sys.stderr)
        return 1

    message = teams_message(
        build_card(
            summary,
            title=args.title,
            include_top_users=args.include_top_users,
            app_url=os.environ.get("EMPOWSEC_APP_URL", DEFAULT_APP_URL),
        )
    )
    if args.dry_run:
        print(json.dumps(message, indent=2))
        return 0

    try:
        status = post_to_teams(webhook_url, message)
    except (RuntimeError, httpx.HTTPError) as error:
        # httpx errors can carry the request URL; print only the kind of error.
        detail = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print(f"Could not post to Teams: {detail}", file=sys.stderr)
        return 1
    print(f"Posted the summary for {summary.start} to {summary.end} (HTTP {status}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
