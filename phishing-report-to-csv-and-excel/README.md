# Monthly phishing report to CSV and Excel

Exports last month's phishing simulation results (e-mail, SMS and voice) from EmpowSec into CSV files
and one Excel workbook with a sheet per table: for the monthly security report, an auditor, or a
spreadsheet you keep over time.

| | |
|---|---|
| Language | Python 3.9+ (`openpyxl` for the workbook) |
| API | Company API: `GET /api/v1/company/reports/phishing`, `/reports/phishing-sms`, `/reports/phishing-voice` (3 requests a run) |
| Scopes | `reports:read` (or `phishing:read`) |
| Changes data | No |

## Output

| File | Content |
|---|---|
| `phishing-2026-11-summary.csv` | Every summary figure per channel: campaigns, sent, opened, clicked, reported, replied, rates, ... |
| `phishing-2026-11-email-campaigns.csv` | One row per e-mail campaign created in the month |
| `phishing-2026-11-sms-campaigns.csv` | One row per SMS campaign |
| `phishing-2026-11-voice-campaigns.csv` | One row per voice campaign |
| `phishing-2026-11-email-departments.csv` | E-mail results per department (empty when departments are not used) |
| `phishing-2026-11.xlsx` | The same five tables as sheets |

The figures count campaigns **created** in the period; rates are percentages over messages actually
sent. CSV files are UTF-8 with a byte order mark, so Excel opens names with accents correctly.
Campaign and department names that start with `=`, `+`, `-` or `@` are written with a leading `'`,
so spreadsheet programs never run them as formulas.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # EmpowSec client from GitHub, openpyxl
export EMPOWSEC_API_KEY="csk_..."        # scope reports:read; see .env.example
```

## Run

```bash
python phishing_report_export.py                                   # last calendar month into ./reports
python phishing_report_export.py --month 2026-11 --out monthly
python phishing_report_export.py --start 2026-09-01 --end 2026-11-30   # a quarter
python phishing_report_export.py --no-excel                        # CSV only, no openpyxl needed
```

## Schedule

- **cron** (the 2nd of every month, 06:00): `0 6 2 * * cd /opt/empowsec-report && .venv/bin/python phishing_report_export.py --out /srv/reports`
- **GitHub Actions:** [`monthly-phishing-report.yml`](../github-actions-scheduled-report/monthly-phishing-report.yml)
  keeps the files as a workflow artifact (private repositories only).
- Put the output on SharePoint or a file share with your usual sync tool; the files carry no secrets
  but do carry campaign results, so store them like other internal reports.

## Sample output

[`sample-output/`](sample-output) holds two of the files for the example data of the API
description. `phishing-2026-11-email-campaigns.csv`:

```csv
campaign_id,campaign_name,created_at,sent,opened,clicked,reported,click_rate,skipped_unverified,delivery_uncertain
501,Q4 invoice lure,2026-11-18T08:00:00+00:00,90,50,7,22,7.8,1,1
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `EmpowSec API error: ... 401` | Key missing, wrong or revoked, or a Partner key: use a Company key (`csk_`). |
| `... 403 ... Missing required scope` | Give the key `reports:read` or `phishing:read`. |
| `... 422 VALIDATION_ERROR` | `--end` before `--start`, or a date in the wrong format (`YYYY-MM-DD`). |
| `ModuleNotFoundError: openpyxl` | `pip install openpyxl`, or use `--no-excel`. |

## Files

| File | What it is |
|---|---|
| `phishing_report_export.py` | The recipe |
| `test_phishing_report_export.py` | Offline tests (`pytest`) |
| `requirements.txt`, `.env.example` | Install and configuration |
