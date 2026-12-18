"""Export the monthly EmpowSec phishing simulation report (e-mail, SMS, voice) to CSV files and an Excel workbook.

    export EMPOWSEC_API_KEY="csk_..."                     # scope: reports:read (or phishing:read)
    python phishing_report_export.py                       # last calendar month
    python phishing_report_export.py --month 2026-11 --out reports
    python phishing_report_export.py --start 2026-09-01 --end 2026-11-30 --no-excel

Read-only: the script changes nothing in EmpowSec.

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from empowsec import CompanyClient, EmpowSecError

# Columns per table, in the order of the API description. Rates are percentages.
EMAIL_CAMPAIGN_COLUMNS = [
    "campaign_id", "campaign_name", "created_at", "sent", "opened", "clicked", "reported", "click_rate",
    "skipped_unverified", "delivery_uncertain",
]  # fmt: skip
SMS_CAMPAIGN_COLUMNS = [
    "campaign_id", "campaign_name", "created_at", "sent", "delivered", "clicked", "replied", "opted_out",
    "click_rate", "not_sent",
]  # fmt: skip
VOICE_CAMPAIGN_COLUMNS = [
    "campaign_id", "campaign_name", "created_at", "dialed", "answered", "voicemail", "dtmf", "opted_out",
    "answer_rate", "not_placed",
]  # fmt: skip
DEPARTMENT_COLUMNS = ["department", "sent", "clicked", "click_rate"]
SUMMARY_COLUMNS = ["channel", "metric", "value"]

# A text cell that starts with one of these is read as a formula by spreadsheet programs.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[dict[str, Any]]


def month_range(month: Optional[str] = None, today: Optional[dt.date] = None) -> tuple[dt.date, dt.date]:
    """First and last day of ``YYYY-MM``; default: the last full calendar month."""
    if month:
        start = dt.datetime.strptime(month, "%Y-%m").date()
    else:
        first_of_this_month = (today or dt.datetime.now(dt.timezone.utc).date()).replace(day=1)
        start = (first_of_this_month - dt.timedelta(days=1)).replace(day=1)
    next_month = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return start, next_month - dt.timedelta(days=1)


def safe_cell(value: Any) -> Any:
    """Keep spreadsheet programs from running campaign or department names as formulas."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def fetch_tables(client: CompanyClient, start: dt.date, end: dt.date) -> list[Table]:
    """Three API requests: the e-mail, SMS and voice reports for campaigns created in the range."""
    email = client.reports.phishing(start_date=start, end_date=end)
    sms = client.reports.sms(start_date=start, end_date=end)
    voice = client.reports.voice(start_date=start, end_date=end)

    summary: list[dict[str, Any]] = []
    for channel, figures in (("email", email["summary"]), ("sms", sms["summary"]), ("voice", voice["summary"])):
        summary.extend({"channel": channel, "metric": key, "value": value} for key, value in figures.items())

    def rows(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return [dict(item) for item in items]

    return [
        Table("summary", SUMMARY_COLUMNS, summary),
        Table("email-campaigns", EMAIL_CAMPAIGN_COLUMNS, rows(email["by_campaign"])),
        Table("sms-campaigns", SMS_CAMPAIGN_COLUMNS, rows(sms["by_campaign"])),
        Table("voice-campaigns", VOICE_CAMPAIGN_COLUMNS, rows(voice["by_campaign"])),
        Table("email-departments", DEPARTMENT_COLUMNS, rows(email["by_department"])),
    ]


def write_csv(table: Table, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:  # BOM: Excel opens UTF-8 correctly
        writer = csv.DictWriter(handle, fieldnames=table.columns, extrasaction="ignore")
        writer.writeheader()
        for row in table.rows:
            writer.writerow({column: safe_cell(row.get(column)) for column in table.columns})


def write_excel(tables: Sequence[Table], path: Path, title: str) -> None:
    from openpyxl import Workbook  # only needed for the workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    first = True
    for table in tables:
        sheet = workbook.active if first and workbook.active is not None else workbook.create_sheet()
        first = False
        sheet.title = table.name[:31]
        sheet.append([title] if table.name == "summary" else [])
        sheet.append(table.columns)
        for cell in sheet[2]:
            cell.font = Font(bold=True)
        for row in table.rows:
            sheet.append([safe_cell(row.get(column)) for column in table.columns])
        sheet.freeze_panes = "A3"
        for index, column in enumerate(table.columns, start=1):
            width = max([len(column)] + [len(str(row.get(column, ""))) for row in table.rows])
            sheet.column_dimensions[get_column_letter(index)].width = min(width + 2, 60)
    workbook.save(path)


def export(
    client: CompanyClient, start: dt.date, end: dt.date, out_dir: Path, *, label: str, excel: bool = True
) -> list[Path]:
    """Write one CSV per table and, unless ``excel=False``, one workbook. Returns the files written."""
    tables = fetch_tables(client, start, end)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for table in tables:
        path = out_dir / f"phishing-{label}-{table.name}.csv"
        write_csv(table, path)
        written.append(path)
    if excel:
        path = out_dir / f"phishing-{label}.xlsx"
        write_excel(tables, path, f"EmpowSec phishing simulations, campaigns created {start} to {end}")
        written.append(path)
    return written


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export the EmpowSec phishing report to CSV and Excel.")
    parser.add_argument("--month", help="YYYY-MM (default: the last full calendar month)")
    parser.add_argument("--start", type=dt.date.fromisoformat, help="first day, YYYY-MM-DD (instead of --month)")
    parser.add_argument("--end", type=dt.date.fromisoformat, help="last day, YYYY-MM-DD (inclusive)")
    parser.add_argument("--out", type=Path, default=Path("reports"), help="output folder (default: reports)")
    parser.add_argument("--no-excel", action="store_true", help="write the CSV files only")
    args = parser.parse_args(argv)

    if (args.start is None) != (args.end is None):
        parser.error("--start and --end go together")
    if args.start:
        start, end = args.start, args.end
        label = f"{start.isoformat()}_{end.isoformat()}"
    else:
        start, end = month_range(args.month)
        label = start.strftime("%Y-%m")

    try:
        with CompanyClient() as client:
            written = export(client, start, end, args.out, label=label, excel=not args.no_excel)
    except EmpowSecError as error:
        print(f"EmpowSec API error: {error}", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
