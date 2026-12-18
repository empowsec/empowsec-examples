# Overdue training reminders to managers

Finds everyone with overdue security awareness training in EmpowSec, looks up their manager in
Microsoft Entra ID, and sends each manager one e-mail listing their people and courses, through
Microsoft Graph `sendMail` from a shared mailbox. Run it with `-WhatIf` first: it reads everything,
shows who would get which reminder, and sends nothing.

| | |
|---|---|
| Language | PowerShell: Windows PowerShell 5.1 and PowerShell 7 (Windows, Linux, macOS); no modules needed |
| API | Company API: `GET /api/v1/company/users` (100 per page), `GET /api/v1/company/users/{id}/training` (one per member) |
| Scopes | `users:read` |
| Microsoft Graph | Application permissions `User.Read.All` (manager lookup) and `Mail.Send` (restricted to one mailbox, see below) |
| Changes data | Sends e-mail. Nothing changes in EmpowSec. `-WhatIf` sends nothing |

"Overdue" is the API's `is_overdue`: not completed, past the due date, not exempt and not archived.

## Setup

### 1. EmpowSec

Company settings > API: create an API key with only `users:read`.

### 2. Entra app registration

1. Entra admin center > App registrations > *New registration* ("EmpowSec training reminders").
2. *API permissions* > Microsoft Graph > **Application permissions**: `Mail.Send` and
   `User.Read.All`. *Grant admin consent*.
3. *Certificates & secrets*: create a client secret (or use a certificate and adapt
   `Get-GraphAuthHeader`). Note the tenant ID, client ID and secret.

### 3. Limit Mail.Send to one mailbox (application access policy)

The application permission `Mail.Send` on its own lets the app send mail **as any mailbox in your
tenant**. Restrict it to the sender mailbox with an Exchange Online application access policy
(Exchange Online PowerShell, as an Exchange administrator):

```powershell
Connect-ExchangeOnline
# A mail-enabled security group that contains only the sender mailbox
New-DistributionGroup -Name 'EmpowSec reminder senders' -Type Security -Members security-awareness@example.com
New-ApplicationAccessPolicy -AppId '<client id>' -PolicyScopeGroupId 'EmpowSec reminder senders' `
    -AccessRight RestrictAccess -Description 'EmpowSec reminders: send only as the reminder mailbox'

# Check: Granted for the sender, Denied for everyone else
Test-ApplicationAccessPolicy -Identity security-awareness@example.com -AppId '<client id>'
Test-ApplicationAccessPolicy -Identity jane.example@example.com -AppId '<client id>'
```

The policy can take an hour or more to apply. Microsoft also offers *RBAC for Applications* in
Exchange Online (`New-ManagementScope` plus `New-ManagementRoleAssignment -Role 'Application
Mail.Send'`), the successor of application access policies; either keeps the app to the one mailbox.

### 4. Variables

| Variable | Meaning |
|---|---|
| `EMPOWSEC_API_KEY` (or `EMPOWSEC_CLIENT_ID` + `EMPOWSEC_CLIENT_SECRET`) | EmpowSec Company API credential |
| `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET` | The app registration |
| `GRAPH_SENDER` | Sender mailbox (or `-From`) |
| `REMINDER_FALLBACK_RECIPIENT` | Optional (or `-FallbackRecipient`): gets the reminders of people without a manager |

Keep the secrets in a secret store, not in scripts: [`Run-Reminder.example.ps1`](Run-Reminder.example.ps1)
reads them from a SecretManagement vault; in Azure Automation use encrypted variables.

## Run

```powershell
./Send-OverdueTrainingReminder.ps1 -From security-awareness@example.com -WhatIf          # dry run
./Send-OverdueTrainingReminder.ps1 -From security-awareness@example.com -FallbackRecipient it-security@example.com
./Send-OverdueTrainingReminder.ps1 -Department Finance -MinDaysOverdue 7 -Verbose
```

| Parameter | Default | Meaning |
|---|---|---|
| `-From` | `$env:GRAPH_SENDER` | Mailbox the reminders are sent from |
| `-FallbackRecipient` | `$env:REMINDER_FALLBACK_RECIPIENT` | Recipient for people without a manager; without it they are listed and skipped |
| `-Department` | all | Only this department |
| `-MinDaysOverdue` | 0 | Only assignments at least this many days overdue |
| `-Subject`, `-AppUrl` | | Mail subject and the link in the mail |
| `-DelayMilliseconds` | 1100 | Pause between members, to stay under 60 API requests a minute |
| `-WhatIf`, `-Confirm`, `-Verbose` | | Standard PowerShell switches |

A run takes about one second per active member (500 members: about 9 minutes).

## Sample output

```text
PS> ./Send-OverdueTrainingReminder.ps1 -From security-awareness@example.com -WhatIf
What if: Performing the operation "Send a reminder about 2 overdue assignment(s)" on target "mary.manager@example.com".

Recipient                People Assignments Names        Sent
---------                ------ ----------- -----        ----
(no manager)                  1           1 Joan Example False
mary.manager@example.com      1           2 Jane Example False
```

The e-mail to Mary Manager:

> Hello Mary Manager,
>
> The following security awareness training in your team is past its due date. Please remind the
> people concerned to finish it.
>
> | Person | Course | Due | Days overdue |
> |---|---|---|---|
> | Jane Example | Phishing Fundamentals | 2026-12-01 | 16 |
> | Jane Example | Password Hygiene | 2026-12-15 | 2 |

## Schedule

- **Task Scheduler:** weekly, `powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\Scripts\Run-Reminder.ps1`
  under a service account that owns the SecretManagement vault.
- **Azure Automation:** import the script as a PowerShell 7 runbook, keep the secrets in encrypted
  Automation variables and set `$env:...` from them at the top.

## Troubleshooting

| Message | Fix |
|---|---|
| `EmpowSec answered HTTP 401` | Key missing, wrong or revoked, or a Partner key (`rsk_`): use a Company key (`csk_`). |
| `EmpowSec answered HTTP 403 ... Missing required scope: users:read` | Give the key `users:read`. |
| `EmpowSec answered HTTP 429` | The script waits for `Retry-After` and repeats (3 times). Raise `-DelayMilliseconds` if it keeps happening. |
| `Microsoft Graph answered HTTP 403 ... ErrorAccessDenied` on sendMail | The access policy does not cover the sender, or has not applied yet. |
| `Microsoft Graph answered HTTP 403 ... Authorization_RequestDenied` | Admin consent for `User.Read.All` is missing. |
| Everyone lands under `(no manager)` | The EmpowSec e-mail addresses do not match `mail` or `userPrincipalName` in Entra ID, or managers are not set there. |

## Tests

No test framework needed; HTTP is faked, plus one test against a local loopback server:

```powershell
powershell -NoProfile -File tests/Send-OverdueTrainingReminder.Tests.ps1   # Windows PowerShell 5.1
pwsh -NoProfile -File tests/Send-OverdueTrainingReminder.Tests.ps1         # PowerShell 7
```
