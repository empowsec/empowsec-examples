# Monthly client summary for partners (QBR pages)

For MSPs and resellers: one row per client company in a CSV, one portfolio page and one Markdown page
per client with seats, training and phishing simulation figures for the month. Paste the pages into
quarterly business review decks, a PSA ticket or a client portal, or convert them with pandoc.

| | |
|---|---|
| Language | Python 3.9+ |
| API | Partner API: `GET /api/v1/reseller/reports/usage`, `/reports/training`, `/reports/phishing`, `/reports/phishing-sms`, `/reports/phishing-voice` (5 requests a run, for all clients at once) |
| Scopes | `reports:read` |
| Changes data | No |

## Output

```
reports/
  client-summary-2026-11.csv          one row per client company
  client-summary-2026-11.md           portfolio table
  clients/101-acme-corp-2026-11.md    one page per client
```

| CSV column | From |
|---|---|
| `company_id`, `company_name`, `status`, `seats_used`, `seat_limit`, `seat_limit_type`, `seat_utilization_percent` | usage report |
| `training_assignments`, `training_completed`, `training_completion_rate` | training report (assignments created in the month) |
| `phishing_campaigns`, `emails_sent`, `links_clicked`, `click_rate` | e-mail phishing report |
| `sms_campaigns`, `sms_sent`, `sms_links_clicked`, `sms_click_rate` | SMS report |
| `voice_campaigns`, `calls_placed`, `calls_answered`, `key_presses`, `answer_rate` | voice report |

Companies without activity in the month get zeros and empty rates. Rates are percentages over the
messages actually sent.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt           # EmpowSec client from GitHub
export EMPOWSEC_API_KEY="rsk_..."         # Partner API key, scope reports:read; see .env.example
```

Partner API keys and OAuth clients are created by a Partner Admin in the partner portal under
**API Access**.

## Run

```bash
python partner_client_summary.py                           # last calendar month into ./reports
python partner_client_summary.py --month 2026-11 --out qbr
python partner_client_summary.py --active-only             # leave out suspended companies
pandoc qbr/clients/101-acme-corp-2026-11.md -o acme.docx   # optional: to Word
```

## Schedule

Monthly, after the 1st: `0 6 2 * * cd /opt/empowsec-qbr && .venv/bin/python partner_client_summary.py --out /srv/qbr`,
or with GitHub Actions like [`monthly-phishing-report.yml`](../github-actions-scheduled-report/monthly-phishing-report.yml).

## Sample output

[`sample-output/clients/101-acme-corp-2026-11.md`](sample-output/clients/101-acme-corp-2026-11.md),
for the example data of the API description:

```markdown
# Acme Corp: security awareness summary, November 2026

| Measure | Value |
|---|---|
| Seats in use | 45 of 100 (hard limit) |
| Training assigned | 240 |
| Training completed | 180 (75.0 %) |
| Phishing e-mail campaigns | 6 |
| Phishing e-mails sent | 540 |
| Links clicked | 41 (7.6 %) |
| SMS simulations sent | 90, clicked 9 |
| Voice simulation calls | 40, answered 22, keys pressed 5 |
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `EmpowSec API error: ... 401` | Key missing, wrong or revoked, or a Company key (`csk_`): use a Partner key (`rsk_`). |
| `... 403 ... Missing required scope: reports:read` | Give the key `reports:read`. |
| `... 403 API_NOT_INCLUDED` | API access is not part of your partner plan. |
| A client shows `Company 123` | The company appears in a report but not in the usage report (for example, deleted during the month). |

## Files

| File | What it is |
|---|---|
| `partner_client_summary.py` | The recipe |
| `test_partner_client_summary.py` | Offline tests (`pytest`) |
| `requirements.txt`, `.env.example` | Install and configuration |
