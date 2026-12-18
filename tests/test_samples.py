"""The sample output in the READMEs is what the recipes really produce from the spec's examples.

Regenerate after a change: UPDATE_SAMPLES=1 pytest tests/test_samples.py

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import partner_client_summary
import phishing_report_export
import respx
import weekly_risk_summary_teams
from empowsec import CompanyClient, PartnerClient
from spec_mock import ROOT, mock_operation

NOVEMBER = (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
UPDATE = os.environ.get("UPDATE_SAMPLES") == "1"


def check(produced: Path, committed: Path) -> None:
    text = produced.read_bytes().replace(b"\r\n", b"\n")
    if UPDATE:
        committed.parent.mkdir(parents=True, exist_ok=True)
        committed.write_bytes(text)
    assert committed.read_bytes().replace(b"\r\n", b"\n") == text, f"{committed} is out of date (UPDATE_SAMPLES=1)"


def test_teams_sample(api: respx.MockRouter, company: CompanyClient, tmp_path: Path) -> None:
    for operation in ("companyRiskScores", "companyPhishingReport", "companyTrainingReport"):
        mock_operation(api, operation)
    summary = weekly_risk_summary_teams.collect(company, today=dt.date(2026, 12, 18))
    message = weekly_risk_summary_teams.teams_message(weekly_risk_summary_teams.build_card(summary))
    produced = tmp_path / "teams-message.json"
    produced.write_text(json.dumps(message, indent=2) + "\n", encoding="utf-8")
    check(produced, ROOT / "weekly-risk-summary-teams" / "sample-output" / "teams-message.json")


def test_phishing_export_sample(api: respx.MockRouter, company: CompanyClient, tmp_path: Path) -> None:
    for operation in ("companyPhishingReport", "companySmsReport", "companyVoiceReport"):
        mock_operation(api, operation)
    phishing_report_export.export(company, *NOVEMBER, tmp_path, label="2026-11", excel=False)
    for name in ("phishing-2026-11-summary.csv", "phishing-2026-11-email-campaigns.csv"):
        check(tmp_path / name, ROOT / "phishing-report-to-csv-and-excel" / "sample-output" / name)


def test_partner_summary_sample(api: respx.MockRouter, partner: PartnerClient, tmp_path: Path) -> None:
    for operation in (
        "partnerUsageReport",
        "partnerTrainingReport",
        "partnerPhishingReport",
        "partnerSmsReport",
        "partnerVoiceReport",
    ):
        mock_operation(api, operation)
    rows = partner_client_summary.collect(partner, *NOVEMBER)
    partner_client_summary.write_outputs(rows, *NOVEMBER, tmp_path, "2026-11")
    target = ROOT / "partner-monthly-client-summary" / "sample-output"
    for name in ("client-summary-2026-11.csv", "client-summary-2026-11.md", "clients/101-acme-corp-2026-11.md"):
        check(tmp_path / name, target / name)
