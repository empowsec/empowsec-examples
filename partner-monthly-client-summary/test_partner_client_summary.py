"""Offline tests of the partner client summary. Copyright (c) 2026 EmpowSec Corporation. MIT License."""

from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import pytest
import respx
from empowsec import PartnerClient
from partner_client_summary import collect, main, md, month_range, slug, write_outputs
from spec_mock import example, mock_operation

NOVEMBER = (dt.date(2026, 11, 1), dt.date(2026, 11, 30))


def mock_reports(api: respx.MockRouter) -> dict[str, respx.Route]:
    usage = example("partnerUsageReport")
    usage["data"]["companies"].append(
        {
            "id": 102,
            "name": "Globex | Example",
            "status": "suspended",
            "seats": {"limit": None, "limit_type": "unlimited", "used": 12, "utilization_percent": None},
        }
    )
    return {
        "usage": mock_operation(api, "partnerUsageReport", json=usage),
        "training": mock_operation(api, "partnerTrainingReport"),
        "phishing": mock_operation(api, "partnerPhishingReport"),
        "sms": mock_operation(api, "partnerSmsReport"),
        "voice": mock_operation(api, "partnerVoiceReport"),
    }


def test_collect_joins_the_reports_per_company(api: respx.MockRouter, partner: PartnerClient) -> None:
    routes = mock_reports(api)
    rows = collect(partner, *NOVEMBER)

    for name in ("training", "phishing", "sms", "voice"):
        params = routes[name].calls.last.request.url.params
        assert (params["start_date"], params["end_date"]) == ("2026-11-01", "2026-11-30")
    assert [row["company_name"] for row in rows] == ["Acme Corp", "Globex | Example"]

    acme = rows[0]
    assert (acme["seats_used"], acme["seat_limit"], acme["seat_limit_type"]) == (45, 100, "hard")
    assert (acme["training_assignments"], acme["training_completed"], acme["training_completion_rate"]) == (
        240,
        180,
        75.0,
    )
    assert (acme["emails_sent"], acme["links_clicked"], acme["click_rate"]) == (540, 41, 7.6)
    assert (acme["sms_sent"], acme["calls_placed"], acme["key_presses"]) == (90, 40, 5)

    globex = rows[1]
    assert (globex["training_assignments"], globex["emails_sent"], globex["click_rate"]) == (0, 0, None)


def test_company_only_in_a_report_is_kept(api: respx.MockRouter, partner: PartnerClient) -> None:
    mock_reports(api)
    phishing = example("partnerPhishingReport")
    phishing["data"]["by_company"].append(
        {"company_id": 999, "campaigns": 1, "emails_sent": 5, "links_clicked": 0, "click_rate": 0.0,
         "skipped_unverified": 0}
    )  # fmt: skip
    mock_operation(api, "partnerPhishingReport", json=phishing)
    assert "Company 999" in [row["company_name"] for row in collect(partner, *NOVEMBER)]


def test_outputs(api: respx.MockRouter, partner: PartnerClient, tmp_path: Path) -> None:
    mock_reports(api)
    rows = collect(partner, *NOVEMBER)
    written = write_outputs(rows, *NOVEMBER, tmp_path, "2026-11")

    assert sorted(path.relative_to(tmp_path).as_posix() for path in written) == [
        "client-summary-2026-11.csv",
        "client-summary-2026-11.md",
        "clients/101-acme-corp-2026-11.md",
        "clients/102-globex-example-2026-11.md",
    ]
    with (tmp_path / "client-summary-2026-11.csv").open(encoding="utf-8-sig", newline="") as handle:
        table = list(csv.DictReader(handle))
    assert table[0]["company_name"] == "Acme Corp"
    assert table[0]["training_completion_rate"] == "75.0"

    acme = (tmp_path / "clients" / "101-acme-corp-2026-11.md").read_text(encoding="utf-8")
    assert acme.startswith("# Acme Corp: security awareness summary, November 2026")
    assert "| Seats in use | 45 of 100 (hard limit) |" in acme
    assert "| Training completed | 180 (75.0 %) |" in acme
    assert "| Links clicked | 41 (7.6 %) |" in acme
    assert "| SMS simulations sent | 90, clicked 9 |" in acme

    portfolio = (tmp_path / "client-summary-2026-11.md").read_text(encoding="utf-8")
    assert "| Globex \\| Example | 12 (no limit) | - | 0 | - |" in portfolio


def test_text_helpers() -> None:
    assert slug("Acme Corp. (EU)") == "acme-corp-eu"
    assert slug("!!!") == "company"
    assert md("a|b\nc<script>") == "a\\|b c&lt;script>"
    assert month_range(today=dt.date(2026, 12, 18)) == NOVEMBER


@pytest.mark.usefixtures("api_env")
def test_main(
    api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EMPOWSEC_API_KEY", "rsk_test_EXAMPLEpartnerKEY0000000000000000")
    mock_reports(api)
    assert main(["--month", "2026-11", "--out", str(tmp_path), "--active-only"]) == 0
    assert capsys.readouterr().out.strip() == f"1 client companies, 3 files in {tmp_path}"


@pytest.mark.usefixtures("api_env")
def test_main_reports_api_errors(
    api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EMPOWSEC_API_KEY", "rsk_test_EXAMPLEpartnerKEY0000000000000000")
    mock_operation(api, "partnerUsageReport", status=403, json=example("partnerUsageReport", "403"))
    assert main(["--month", "2026-11"]) == 1
    assert "EmpowSec API error" in capsys.readouterr().err
