# Security policy

## Reporting a vulnerability

Please report security issues privately to **support@empowsec.com** with "Security" in the subject.
Do not open a public issue, discussion or pull request for a security problem.

Include what you found, where (recipe and file), how to reproduce it and what an attacker could do
with it. We confirm receipt within three business days and keep you informed until the issue is
resolved. Please give us reasonable time to release a fix before you disclose the issue.

This covers the code in this repository. For issues in the EmpowSec service itself, use the same
address.

## How the recipes handle secrets

- API keys, OAuth client secrets, webhook URLs and signing secrets come from environment variables
  or a secret store (`.env.example` lists them; `.env` files are ignored by git). Never commit them.
- Secrets are never printed or logged. Error messages name the HTTP status and the API's error code,
  not the request URL of a webhook (Teams and Slack webhook URLs carry their own credentials).
- Requests use HTTPS with certificate verification, time limits, and no redirects. Plain HTTP is
  accepted only for `localhost` / `127.0.0.1` in tests.
- The HR webhook endpoint verifies an HMAC-SHA256 signature over the raw body and rejects requests
  older than five minutes; a source without a configured secret is disabled.
- Spreadsheet exports neutralise cells that would start a formula.
- Give each recipe its own API key with only the scopes in its README, and rotate keys when people
  with access leave.

## Supported versions

Only the latest version of the `main` branch receives fixes.
