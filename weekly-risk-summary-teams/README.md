# Weekly risk summary to Microsoft Teams

Posts a short security awareness summary to a Teams channel once a week: human risk scores, phishing
simulation results and training progress of the last seven days, as an Adaptive Card.

| | |
|---|---|
| Language | Python 3.9+ |
| API | Company API: `GET /api/v1/company/reports/risk-scores`, `/reports/phishing`, `/reports/training` (3 requests a run) |
| Scopes | `reports:read` |
| Changes data | No |

## What it posts

- **Human risk:** members scored, average risk score, how many are low (0-25), medium (26-50), high
  (51-75) and critical (76-100), and the three departments with the highest average (when
  departments are used).
- **Phishing simulations (e-mail):** campaigns created in the last seven days, e-mails sent, click
  rate and report rate (rates over e-mails actually sent).
- **Training:** assignments created in the last seven days, completed, completion rate, and how many
  of them are overdue now.
- Names are left out unless you pass `--include-top-users` (then the five members with the highest
  risk scores, names only). Think about who reads the channel before you turn that on.

## Setup

1. **Teams webhook.** Microsoft is retiring the Office 365 connectors in Teams, including the
   classic *Incoming Webhook*; this recipe uses a **Workflows** webhook instead. In Teams, open the
   channel > *...* > *Workflows* and pick the template *Post to a channel when a webhook request is
   received* (called *Send webhook alerts to a channel* in some tenants). Choose the team and
   channel and copy the URL. The URL contains a signature: keep it secret. The workflow runs as the
   person who created it; give it a co-owner or create it with a service account so it keeps
   working when people leave.
2. **EmpowSec key.** In EmpowSec, company settings > API, create an API key with only
   `reports:read`.
3. **Install** (Python 3.9 or newer):

   ```bash
   python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
   pip install -r requirements.txt                    # installs the EmpowSec client from GitHub
   ```

4. **Configure** with environment variables (see [`.env.example`](.env.example)):

   | Variable | Required | Meaning |
   |---|---|---|
   | `EMPOWSEC_API_KEY` | yes (or the two OAuth variables) | Company API key `csk_...` |
   | `EMPOWSEC_CLIENT_ID`, `EMPOWSEC_CLIENT_SECRET` | instead of the key | OAuth client with `reports:read` |
   | `TEAMS_WEBHOOK_URL` | yes, unless `--dry-run` | The Workflows webhook URL |
   | `SUMMARY_TITLE` | no | Card title |
   | `EMPOWSEC_APP_URL` | no | Target of the *Open EmpowSec* button (default `https://app.empowsec.com`) |

## Run

```bash
python weekly_risk_summary_teams.py --dry-run    # prints the Teams message as JSON, posts nothing
python weekly_risk_summary_teams.py              # posts it
python weekly_risk_summary_teams.py --days 30    # a monthly summary instead
```

To try the card without posting, paste the `content` part of the dry-run output into the
[Adaptive Cards designer](https://adaptivecards.io/designer/).

## Schedule

- **cron** (Mondays 08:00): `0 8 * * 1 cd /opt/empowsec-summary && set -a && . ./.env && set +a && .venv/bin/python weekly_risk_summary_teams.py`
- **Windows Task Scheduler:** run `.venv\Scripts\python.exe weekly_risk_summary_teams.py` weekly,
  with the variables set for the task's account (not in the command line).
- **GitHub Actions:** see [github-actions-scheduled-report](../github-actions-scheduled-report).

## Sample output

[`sample-output/teams-message.json`](sample-output/teams-message.json) is the message for the
example data of the API description. In Teams it shows as:

```
EmpowSec weekly security awareness summary
2026-12-12 to 2026-12-18 (UTC)

Human risk
  Members scored        47
  Average risk score    31.4 / 100
  Low (0-25)            10
  Medium (26-50)        33
  High (51-75)          3
  Critical (76-100)     1
Departments with the highest average risk
  Sales                 38.5 (12 members)
Phishing simulations (e-mail)
  Campaigns 3, E-mails sent 270, Click rate 7.4 %, Report rate 23.7 %
Training
  Assignments 120, Completed 90, Completion rate 75.0 %, Overdue now 6
[Open EmpowSec]
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `EmpowSec API error: ... 401` | Key missing, wrong or revoked, or a Partner key (`rsk_`): use a Company key (`csk_`). |
| `... 403 FORBIDDEN Missing required scope` | Give the key `reports:read`. |
| `... 403 API_NOT_INCLUDED` | API access is not part of your plan. |
| `... 429` | More than 60 requests a minute for this key; the client waits and retries. |
| `Teams webhook answered HTTP 400` | The workflow expects a different format: use the template named above. |
| `HTTP 401/403` from Teams | The webhook URL changed or the workflow was turned off; copy the URL again. |

## Files

| File | What it is |
|---|---|
| `weekly_risk_summary_teams.py` | The recipe |
| `test_weekly_risk_summary_teams.py` | Offline tests (`pytest`, HTTP answered from the API description's examples) |
| `requirements.txt`, `.env.example` | Install and configuration |
