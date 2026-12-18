# Scheduled reports with GitHub Actions

Run the [weekly Teams summary](../weekly-risk-summary-teams) and the
[monthly phishing export](../phishing-report-to-csv-and-excel) on a schedule in GitHub Actions, with
the credentials in repository secrets. No server needed.

| | |
|---|---|
| Runs | `weekly-risk-summary.yml`: Mondays 07:00 UTC. `monthly-phishing-report.yml`: the 2nd of every month, 06:00 UTC |
| API | Company API |
| Scopes | `reports:read` |
| Changes data | No |

## Setup

1. Create a **private** repository (the phishing export is stored as a workflow artifact, and
   artifacts of public repositories can be downloaded by anyone; the monthly workflow refuses to run
   in a public repository).
2. Copy the recipe folders you need into it (`weekly-risk-summary-teams/`,
   `phishing-report-to-csv-and-excel/`) and the workflow files into `.github/workflows/`.
3. Add the repository secrets (Settings > Secrets and variables > Actions, or with the GitHub CLI):

   ```bash
   gh secret set EMPOWSEC_API_KEY      # Company API key, scope reports:read
   gh secret set TEAMS_WEBHOOK_URL     # only for the weekly summary
   ```

   | Secret | Used by |
   |---|---|
   | `EMPOWSEC_API_KEY` | both workflows |
   | `TEAMS_WEBHOOK_URL` | `weekly-risk-summary.yml` |

   For OAuth instead of an API key, add `EMPOWSEC_CLIENT_ID` and `EMPOWSEC_CLIENT_SECRET` as
   secrets and pass them in the step's `env:` instead of `EMPOWSEC_API_KEY`.
4. Test: Actions > *Weekly EmpowSec summary* > *Run workflow*. A manual run is a dry run by default:
   the Teams message is printed in the log, nothing is posted. Untick *dry run* to post.

## Good to know

- Secrets are passed to the scripts as environment variables only, never on the command line, and
  GitHub masks them in logs.
- Use a dedicated API key with only `reports:read`, so a leaked key can read reports but change
  nothing. Rotate it in EmpowSec and update the secret.
- Scheduled runs can start some minutes late when GitHub is busy. Change the times with the `cron`
  lines (UTC).
- GitHub turns off scheduled workflows of public repositories after 60 days without activity;
  private repositories use the Actions minutes of your plan (each run takes about a minute).
- The same commands run in any other scheduler: Azure DevOps pipelines, GitLab CI schedules, cron or
  Windows Task Scheduler.

## Files

| File | What it is |
|---|---|
| `weekly-risk-summary.yml` | Weekly Teams summary workflow |
| `monthly-phishing-report.yml` | Monthly phishing export, kept as an artifact for 30 days |
| `test_github_actions_workflows.py` | Checks that the workflows point at real files and handle secrets safely |
