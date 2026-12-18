# Weekly risk summary to Slack

Posts a short security awareness summary to a Slack channel once a week: human risk scores, phishing
simulation results and training progress of the last seven days, as a Block Kit message. The same
summary as the [Teams recipe](../weekly-risk-summary-teams), in TypeScript.

| | |
|---|---|
| Language | TypeScript, Node.js 20+ |
| API | Company API: `GET /api/v1/company/reports/risk-scores`, `/reports/phishing`, `/reports/training` (3 requests a run) |
| Scopes | `reports:read` |
| Changes data | No |

## What it posts

- **Human risk:** members scored, average risk score, the low / medium / high / critical
  distribution and the three departments with the highest average (when departments are used).
- **Phishing simulations (e-mail):** campaigns created in the last seven days, e-mails sent, click
  rate and report rate.
- **Training:** assignments created in the last seven days, completed, completion rate, overdue now.
- Names only with `--include-top-users` (the five members with the highest risk scores).

## Setup

1. **Slack webhook.** Create a Slack app (api.slack.com/apps > *Create New App* > *From scratch*),
   turn on *Incoming Webhooks*, *Add New Webhook to Workspace* and pick the channel. Copy the URL
   (`https://hooks.slack.com/services/...`) and treat it as a secret.
2. **EmpowSec key.** In EmpowSec, company settings > API, create an API key with only
   `reports:read`.
3. **Install and build:**

   ```bash
   npm install          # installs the EmpowSec client from GitHub
   npm run build
   ```

4. **Configure** with environment variables (see [`.env.example`](.env.example)):

   | Variable | Required | Meaning |
   |---|---|---|
   | `EMPOWSEC_API_KEY` | yes (or the two OAuth variables) | Company API key `csk_...` |
   | `EMPOWSEC_CLIENT_ID`, `EMPOWSEC_CLIENT_SECRET` | instead of the key | OAuth client with `reports:read` |
   | `SLACK_WEBHOOK_URL` | yes, unless `--dry-run` | Incoming webhook URL |
   | `SUMMARY_TITLE` | no | Message title |
   | `EMPOWSEC_APP_URL` | no | Target of the *Open EmpowSec* button |

## Run

```bash
node --env-file=.env dist/index.js --dry-run    # prints the Slack message as JSON, posts nothing
node --env-file=.env dist/index.js              # posts it
node --env-file=.env dist/index.js --days 30    # a monthly summary
```

Paste the dry-run output into Slack's [Block Kit Builder](https://app.slack.com/block-kit-builder)
to see it before posting.

## Schedule

- **cron** (Mondays 08:00): `0 8 * * 1 cd /opt/empowsec-slack && node --env-file=.env dist/index.js`
- **GitHub Actions:** like [github-actions-scheduled-report](../github-actions-scheduled-report),
  with `actions/setup-node`, `npm install && npm run build` and `node dist/index.js`.
- **Serverless** (AWS Lambda, Azure Functions, Cloud Run jobs): call `main([])` from
  `dist/index.js` on a timer, with the variables in the platform's secret store.

## Sample output

[`sample-output/slack-message.json`](sample-output/slack-message.json): the message for the example
data of the API description. The notification text reads:

```
EmpowSec weekly security awareness summary: average risk score 31.4, phishing click rate 7.4 %, training completion 75.0 %
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `EmpowSec API error: ... 401` | Key missing, wrong or revoked, or a Partner key (`rsk_`): use a Company key (`csk_`). |
| `... 403 ... Missing required scope` | Give the key `reports:read`. |
| `... 429` | More than 60 requests a minute for this key; the client waits and retries. |
| `Slack webhook answered HTTP 403: invalid_token` / `404: no_service` | The webhook was removed or the app uninstalled; create a new one. |
| `HTTP 400: invalid_blocks` | A block was changed by hand and Slack rejects it; check it in the Block Kit Builder. |

## Files

| File | What it is |
|---|---|
| `src/summary.ts` | Collects the reports and builds the message |
| `src/index.ts` | Command line entry point |
| `test/summary.test.ts` | Offline tests (`npm test`, HTTP answered from the API description's examples) |
| `package.json`, `tsconfig*.json`, `.env.example` | Build and configuration |
