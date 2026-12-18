# EmpowSec API examples

[![CI](https://github.com/empowsec/empowsec-examples/actions/workflows/ci.yml/badge.svg)](https://github.com/empowsec/empowsec-examples/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Small, copy-paste-ready recipes for the [EmpowSec](https://empowsec.com) **Company API** and
**Partner API**: post a weekly security awareness summary to Teams or Slack, onboard new hires from
your HR system, remind managers of overdue training, export phishing reports, and build monthly
client summaries as an MSP.

Each recipe is one folder with a README (what it does, the scopes it needs, setup, schedule, sample
output), a `.env.example`, and offline tests. Take the folder you need and adapt it.

| Recipe | Language | API | Scopes | What it does |
|---|---|---|---|---|
| [weekly-risk-summary-teams](weekly-risk-summary-teams) | Python | Company | `reports:read` | Risk scores, phishing and training of the last 7 days to a Teams channel (Workflows webhook, Adaptive Card) |
| [weekly-risk-summary-slack](weekly-risk-summary-slack) | TypeScript | Company | `reports:read` | The same summary to Slack (incoming webhook, Block Kit) |
| [hr-new-hire-onboarding](hr-new-hire-onboarding) | Python (Flask) | Company | `users:read`, `users:write` (`users:delete`) | HR webhooks (generic signed JSON, BambooHR, Personio) to EmpowSec users: create, update, reactivate, deactivate; idempotent, dry run |
| [overdue-training-reminder](overdue-training-reminder) | PowerShell 5.1 / 7 | Company | `users:read` | One e-mail per manager listing their people's overdue training, through Microsoft Graph; `-WhatIf` dry run |
| [phishing-report-to-csv-and-excel](phishing-report-to-csv-and-excel) | Python | Company | `reports:read` | Monthly e-mail, SMS and voice simulation results to CSV and an Excel workbook |
| [partner-monthly-client-summary](partner-monthly-client-summary) | Python | Partner | `reports:read` | One CSV row and one Markdown page per client company, for QBRs |
| [github-actions-scheduled-report](github-actions-scheduled-report) | GitHub Actions | Company | `reports:read` | Runs the Teams summary weekly and the phishing export monthly, with repository secrets |
| [zapier-make-webhook-recipes](zapier-make-webhook-recipes) | No code | Company | `users:read`, `users:write`, `reports:read` | Ready requests for Webhooks by Zapier and the Make HTTP module |

## Before you start

**Credentials.** Every recipe reads its credentials from environment variables, never from files in
the repository:

| API | Who creates credentials | Where | Variable |
|---|---|---|---|
| Company API | A Company Admin | Company settings > API | `EMPOWSEC_API_KEY=csk_...` |
| Partner API | A Partner Admin | Partner portal > API Access | `EMPOWSEC_API_KEY=rsk_...` |

Instead of an API key, every recipe also accepts an OAuth client: `EMPOWSEC_CLIENT_ID` and
`EMPOWSEC_CLIENT_SECRET` (client credentials grant, tokens last 24 hours). Give each recipe its own
key with only the scopes in the table. API access must be part of your plan (otherwise 403
`API_NOT_INCLUDED`).

**Client libraries.** The Python recipes use the [`empowsec`](https://github.com/empowsec/empowsec-python)
package and the TypeScript recipe uses [`@empowsec/api`](https://github.com/empowsec/empowsec-js).
Until they are published on PyPI and npm, the recipes install them from GitHub:

```bash
pip install "empowsec @ git+https://github.com/empowsec/empowsec-python@v0.1.0"
npm install github:empowsec/empowsec-js#v0.1.0
```

The PowerShell recipe has no dependencies (`Invoke-WebRequest` only).

**Limits.** Each API key or OAuth client may send 60 requests a minute. The clients wait for
`Retry-After` and retry on 429 and 5xx answers; the PowerShell recipe does the same.

**Dry runs.** Recipes that change something (create users, send e-mail, post messages) have a dry
run: `DRY_RUN=true`, `--dry-run` or `-WhatIf`. Start there.

## Troubleshooting

| Answer | Meaning |
|---|---|
| 401 `UNAUTHORIZED` | Key missing, wrong or revoked, or a key of the other API (`csk_` keys work only with the Company API, `rsk_` keys only with the Partner API) |
| 403 `FORBIDDEN` "Missing required scope: ..." | Add the named scope to the key or OAuth client |
| 403 `API_NOT_INCLUDED` | API access is not part of the plan |
| 422 | The request was refused; `error.code` says why (for example `SEAT_LIMIT_REACHED`, `ADMIN_PROTECTED`, `VALIDATION_ERROR`) |
| 429 `TOO_MANY_REQUESTS` | Over 60 requests a minute; wait for `Retry-After` seconds |

All error codes: <https://www.empowsec.com/docs/errors>.

## Development

All tests run offline: HTTP requests are answered from the examples in
[`spec/empowsec-api.yaml`](spec/empowsec-api.yaml), a copy of the public
[OpenAPI description](https://app.empowsec.com/docs/api/openapi.yaml).

```bash
# Python recipes (3.9+)
python -m venv .venv && . .venv/bin/activate
pip install "empowsec @ git+https://github.com/empowsec/empowsec-python@v0.1.0" -r requirements-dev.txt
pytest
ruff check . && ruff format --check . && mypy

# TypeScript recipe (Node.js 20+)
cd weekly-risk-summary-slack && npm install && npm run typecheck && npm test

# PowerShell recipe
powershell -NoProfile -File overdue-training-reminder/tests/Send-OverdueTrainingReminder.Tests.ps1
pwsh -NoProfile -File overdue-training-reminder/tests/Send-OverdueTrainingReminder.Tests.ps1
```

`tests/test_spec_parity.py` checks that every recipe calls only operations of the API description,
that [`catalog.json`](catalog.json) lists exactly the operations and scopes each recipe uses, and
that every API path named anywhere exists. `python scripts/update_spec.py` refreshes the copy of the
description. Sample outputs are regenerated with `UPDATE_SAMPLES=1 pytest tests/test_samples.py`
(and `UPDATE_SAMPLES=1 npm test` for Slack).

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems
privately as described in [SECURITY.md](SECURITY.md).

## Links

- API documentation: <https://app.empowsec.com/docs>
- OpenAPI description: <https://app.empowsec.com/docs/api/openapi.yaml> (also `.json`)
- Python client: <https://github.com/empowsec/empowsec-python>
- TypeScript client: <https://github.com/empowsec/empowsec-js>

## License

[MIT](LICENSE). Copyright (c) 2026 EmpowSec Corporation. Use of the EmpowSec API is governed by the
[EmpowSec Terms of Service](https://www.empowsec.com/en/terms).
