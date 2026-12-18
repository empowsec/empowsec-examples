"""Monthly summary per client company for partners (MSPs, resellers): one CSV for the portfolio and
one Markdown page per client, ready for quarterly business reviews.

    export EMPOWSEC_API_KEY="rsk_..."                     # Partner API key, scope: reports:read
    python partner_client_summary.py                       # last calendar month
    python partner_client_summary.py --month 2026-11 --out qbr

Read-only: the script changes nothing in EmpowSec.

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Optional

from empowsec import EmpowSecError, PartnerClient

COLUMNS = [
    "company_id", "company_name", "status", "seats_used", "seat_limit", "seat_limit_type", "seat_utilization_percent",
    "training_assignments", "training_completed", "training_completion_rate",
    "phishing_campaigns", "emails_sent", "links_clicked", "click_rate",
    "sms_campaigns", "sms_sent", "sms_links_clicked", "sms_click_rate",
    "voice_campaigns", "calls_placed", "calls_answered", "key_presses", "answer_rate",
]  # fmt: skip


def month_range(month: Optional[str] = None, today: Optional[dt.date] = None) -> tuple[dt.date, dt.date]:
    """First and last day of ``YYYY-MM``; default: the last full calendar month."""
    if month:
        start = dt.datetime.strptime(month, "%Y-%m").date()
    else:
        first_of_this_month = (today or dt.datetime.now(dt.timezone.utc).date()).replace(day=1)
        start = (first_of_this_month - dt.timedelta(days=1)).replace(day=1)
    next_month = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return start, next_month - dt.timedelta(days=1)


def _by_company(rows: Iterable[Mapping[str, Any]]) -> dict[int, Mapping[str, Any]]:
    return {int(row["company_id"]): row for row in rows}


def collect(client: PartnerClient, start: dt.date, end: dt.date) -> list[dict[str, Any]]:
    """Five API requests: usage, training, phishing, SMS and voice reports. One row per client company."""
    usage = client.reports.usage()
    training = _by_company(client.reports.training(start_date=start, end_date=end)["by_company"])
    phishing = _by_company(client.reports.phishing(start_date=start, end_date=end)["by_company"])
    sms = _by_company(client.reports.sms(start_date=start, end_date=end)["by_company"])
    voice = _by_company(client.reports.voice(start_date=start, end_date=end)["by_company"])

    companies: dict[int, dict[str, Any]] = {
        int(company["id"]): {"name": company["name"], "status": company["status"], "seats": dict(company["seats"])}
        for company in usage["companies"]
    }
    for company_id in set(training) | set(phishing) | set(sms) | set(voice):
        companies.setdefault(company_id, {"name": f"Company {company_id}", "status": None, "seats": {}})

    rows: list[dict[str, Any]] = []
    for company_id, company in sorted(companies.items(), key=lambda item: str(item[1]["name"]).lower()):
        seats = company["seats"]
        t = training.get(company_id, {})
        p = phishing.get(company_id, {})
        s = sms.get(company_id, {})
        v = voice.get(company_id, {})
        rows.append(
            {
                "company_id": company_id,
                "company_name": company["name"],
                "status": company["status"],
                "seats_used": seats.get("used"),
                "seat_limit": seats.get("limit"),
                "seat_limit_type": seats.get("limit_type"),
                "seat_utilization_percent": seats.get("utilization_percent"),
                "training_assignments": t.get("total_assignments", 0),
                "training_completed": t.get("completed", 0),
                "training_completion_rate": t.get("completion_rate"),
                "phishing_campaigns": p.get("campaigns", 0),
                "emails_sent": p.get("emails_sent", 0),
                "links_clicked": p.get("links_clicked", 0),
                "click_rate": p.get("click_rate"),
                "sms_campaigns": s.get("campaigns", 0),
                "sms_sent": s.get("messages_sent", 0),
                "sms_links_clicked": s.get("links_clicked", 0),
                "sms_click_rate": s.get("click_rate"),
                "voice_campaigns": v.get("campaigns", 0),
                "calls_placed": v.get("calls_dialed", 0),
                "calls_answered": v.get("answered", 0),
                "key_presses": v.get("dtmf", 0),
                "answer_rate": v.get("answer_rate"),
            }
        )
    return rows


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "company"


def md(text: Any) -> str:
    """Plain text for a Markdown table cell or heading."""
    return re.sub(r"\s+", " ", str(text)).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;")


def rate(value: Any) -> str:
    return "-" if value is None else f"{float(value):.1f} %"


def seats_text(row: Mapping[str, Any]) -> str:
    if row["seat_limit_type"] == "unlimited":
        return f"{row['seats_used'] or 0} (no limit)"
    if row["seat_limit"] is None:
        return str(row["seats_used"] if row["seats_used"] is not None else "-")
    return f"{row['seats_used'] or 0} of {row['seat_limit']} ({row['seat_limit_type']} limit)"


def client_page(row: Mapping[str, Any], start: dt.date, end: dt.date) -> str:
    measures = [
        ("Seats in use", seats_text(row)),
        ("Training assigned", str(row["training_assignments"])),
        ("Training completed", f"{row['training_completed']} ({rate(row['training_completion_rate'])})"),
        ("Phishing e-mail campaigns", str(row["phishing_campaigns"])),
        ("Phishing e-mails sent", str(row["emails_sent"])),
        ("Links clicked", f"{row['links_clicked']} ({rate(row['click_rate'])})"),
    ]
    if row["sms_campaigns"]:
        measures.append(("SMS simulations sent", f"{row['sms_sent']}, clicked {row['sms_links_clicked']}"))
    if row["voice_campaigns"]:
        measures.append(
            ("Voice simulation calls", f"{row['calls_placed']}, answered {row['calls_answered']}, keys pressed "
             f"{row['key_presses']}")
        )  # fmt: skip
    lines = [
        f"# {md(row['company_name'])}: security awareness summary, {start:%B %Y}",
        "",
        f"Period: {start} to {end}. Training and simulation figures count assignments and campaigns created in"
        " this period; rates are over messages actually sent.",
        "",
        "| Measure | Value |",
        "|---|---|",
        *[f"| {name} | {md(value)} |" for name, value in measures],
        "",
    ]
    return "\n".join(lines)


def portfolio_page(rows: list[dict[str, Any]], start: dt.date, end: dt.date) -> str:
    lines = [
        f"# Client portfolio summary, {start:%B %Y}",
        "",
        f"Period: {start} to {end}.",
        "",
        "| Client | Seats | Training completion | Phishing e-mails sent | Click rate |",
        "|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {md(row['company_name'])} | {md(seats_text(row))} | {rate(row['training_completion_rate'])} | "
        f"{row['emails_sent']} | {rate(row['click_rate'])} |"
        for row in rows
    )
    lines.append("")
    return "\n".join(lines)


def write_outputs(rows: list[dict[str, Any]], start: dt.date, end: dt.date, out_dir: Path, label: str) -> list[Path]:
    clients_dir = out_dir / "clients"
    clients_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    csv_path = out_dir / f"client-summary-{label}.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            name = str(row["company_name"])
            writer.writerow({**row, "company_name": "'" + name if name.startswith(("=", "+", "-", "@")) else name})
    written.append(csv_path)

    portfolio = out_dir / f"client-summary-{label}.md"
    portfolio.write_text(portfolio_page(rows, start, end), encoding="utf-8")
    written.append(portfolio)

    for row in rows:
        page = clients_dir / f"{row['company_id']}-{slug(str(row['company_name']))}-{label}.md"
        page.write_text(client_page(row, start, end), encoding="utf-8")
        written.append(page)
    return written


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Monthly summary per client company (Partner API).")
    parser.add_argument("--month", help="YYYY-MM (default: the last full calendar month)")
    parser.add_argument("--out", type=Path, default=Path("reports"), help="output folder (default: reports)")
    parser.add_argument("--active-only", action="store_true", help="leave out companies whose status is not active")
    args = parser.parse_args(argv)

    start, end = month_range(args.month)
    try:
        with PartnerClient() as client:
            rows = collect(client, start, end)
    except EmpowSecError as error:
        print(f"EmpowSec API error: {error}", file=sys.stderr)
        return 1
    if args.active_only:
        rows = [row for row in rows if row["status"] == "active"]
    written = write_outputs(rows, start, end, args.out, start.strftime("%Y-%m"))
    print(f"{len(rows)} client companies, {len(written)} files in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
