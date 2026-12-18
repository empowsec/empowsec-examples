"""Offline tests of the phishing report export. Copyright (c) 2026 EmpowSec Corporation. MIT License."""

from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import pytest
import respx
from empowsec import CompanyClient
from openpyxl import load_workbook
from phishing_report_export import export, main, month_range, safe_cell
from spec_mock import example, mock_operation


def mock_reports(api: respx.MockRouter, email_campaign_name: str = "Q4 invoice lure") -> dict[str, respx.Route]:
    email = example("companyPhishingReport")
    email["data"]["by_campaign"][0]["campaign_name"] = email_campaign_name
    return {
        "email": mock_operation(api, "companyPhishingReport", json=email),
        "sms": mock_operation(api, "companySmsReport"),
        "voice": mock_operation(api, "companyVoiceReport"),
    }


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def test_month_range() -> None:
    assert month_range("2026-11") == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    assert month_range("2028-02") == (dt.date(2028, 2, 1), dt.date(2028, 2, 29))
    assert month_range(today=dt.date(2026, 12, 18)) == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    assert month_range(today=dt.date(2027, 1, 1)) == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))


def test_safe_cell_neutralises_formulas() -> None:
    assert safe_cell('=HYPERLINK("http://x")') == '\'=HYPERLINK("http://x")'
    assert safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_cell("Q4 invoice lure") == "Q4 invoice lure"
    assert safe_cell(-3) == -3


def test_export_writes_csv_files_and_a_workbook(api: respx.MockRouter, company: CompanyClient, tmp_path: Path) -> None:
    routes = mock_reports(api)
    written = export(company, dt.date(2026, 11, 1), dt.date(2026, 11, 30), tmp_path, label="2026-11")

    assert [path.name for path in written] == [
        "phishing-2026-11-summary.csv",
        "phishing-2026-11-email-campaigns.csv",
        "phishing-2026-11-sms-campaigns.csv",
        "phishing-2026-11-voice-campaigns.csv",
        "phishing-2026-11-email-departments.csv",
        "phishing-2026-11.xlsx",
    ]
    for route in routes.values():
        params = route.calls.last.request.url.params
        assert (params["start_date"], params["end_date"]) == ("2026-11-01", "2026-11-30")

    summary = read_csv(tmp_path / "phishing-2026-11-summary.csv")
    assert {"channel": "email", "metric": "click_rate", "value": "7.4"} in summary
    assert {"channel": "sms", "metric": "total_messages_sent", "value": "45"} in summary
    assert {"channel": "voice", "metric": "answer_rate", "value": "60.0"} in summary

    campaigns = read_csv(tmp_path / "phishing-2026-11-email-campaigns.csv")
    assert campaigns[0]["campaign_name"] == "Q4 invoice lure"
    assert campaigns[0]["click_rate"] == "7.8"
    assert list(campaigns[0])[:3] == ["campaign_id", "campaign_name", "created_at"]
    assert read_csv(tmp_path / "phishing-2026-11-voice-campaigns.csv")[0]["dialed"] == "20"

    workbook = load_workbook(tmp_path / "phishing-2026-11.xlsx")
    assert workbook.sheetnames == [
        "summary",
        "email-campaigns",
        "sms-campaigns",
        "voice-campaigns",
        "email-departments",
    ]
    sheet = workbook["email-campaigns"]
    assert [cell.value for cell in sheet[2]][:2] == ["campaign_id", "campaign_name"]
    assert sheet["B3"].value == "Q4 invoice lure"
    assert workbook["email-departments"]["A3"].value == "Finance"


def test_campaign_names_cannot_inject_formulas(api: respx.MockRouter, company: CompanyClient, tmp_path: Path) -> None:
    mock_reports(api, email_campaign_name="=1+1")
    export(company, dt.date(2026, 11, 1), dt.date(2026, 11, 30), tmp_path, label="x")

    assert read_csv(tmp_path / "phishing-x-email-campaigns.csv")[0]["campaign_name"] == "'=1+1"
    cell = load_workbook(tmp_path / "phishing-x.xlsx")["email-campaigns"]["B3"]
    assert cell.value == "'=1+1"
    assert cell.data_type == "s"


@pytest.mark.usefixtures("api_env")
def test_main_with_a_date_range_and_no_excel(
    api: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mock_reports(api)
    assert main(["--start", "2026-09-01", "--end", "2026-11-30", "--out", str(tmp_path), "--no-excel"]) == 0
    printed = capsys.readouterr().out.split()
    assert len(printed) == 5
    assert all("phishing-2026-09-01_2026-11-30-" in line for line in printed)
    assert not list(tmp_path.glob("*.xlsx"))


@pytest.mark.usefixtures("api_env")
def test_main_reports_api_errors(api: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mock_operation(api, "companyPhishingReport", status=401, json=example("companyRiskScores", "401"))
    assert main(["--month", "2026-11", "--out", str(tmp_path)]) == 1
    assert "EmpowSec API error" in capsys.readouterr().err


def test_main_needs_both_dates() -> None:
    with pytest.raises(SystemExit):
        main(["--start", "2026-09-01"])
