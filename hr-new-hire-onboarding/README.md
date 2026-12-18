# HR new hire onboarding and offboarding

A small web endpoint that receives webhooks from your HR system and keeps EmpowSec in step: new hires
become EmpowSec users (with an invitation e-mail), changes update department, job title and office,
rehires are reactivated, leavers are deactivated (or removed). Signatures are checked, and every
delivery can be repeated safely: the person is looked up by e-mail address first, so a retried
webhook changes nothing twice.

| | |
|---|---|
| Language | Python 3.9+, Flask |
| API | Company API: `GET /api/v1/company/users?search=`, `POST /api/v1/company/users`, `PUT /api/v1/company/users/{id}`, `DELETE /api/v1/company/users/{id}` |
| Scopes | `users:read`, `users:write`; `users:delete` only with `OFFBOARD_MODE=remove` |
| Changes data | Yes. `DRY_RUN=true` logs and returns what it would do and changes nothing |
| Sources | Generic signed JSON, BambooHR, Personio |

## Endpoints

| Endpoint | Signature | Body |
|---|---|---|
| `POST /webhooks/generic` | `X-Timestamp` (Unix seconds) and `X-Signature-256: sha256=<hex HMAC-SHA256 of "<timestamp>.<raw body>">`, at most 5 minutes old | [`payloads/generic-hired.json`](payloads/generic-hired.json), [`payloads/generic-terminated.json`](payloads/generic-terminated.json) |
| `POST /webhooks/bamboohr` | BambooHR: `X-BambooHR-Signature` = hex HMAC-SHA256 of the raw body followed by `X-BambooHR-Timestamp`, keyed with the webhook's private key | [`payloads/bamboohr.json`](payloads/bamboohr.json) |
| `POST /webhooks/personio` | Personio v2: `X-Personio-Webhook-Signature` (comma-separated during secret rotation) = hex HMAC-SHA256 of `"<X-Personio-Webhook-Timestamp>.<raw body>"` | [`payloads/personio-person-created.json`](payloads/personio-person-created.json) |
| `GET /healthz` | none | Shows whether dry run is on and which sources are enabled |

A source is enabled only when its secret is set. Wrong or old signatures get `401`, unknown sources
`404`, bodies that are not understood `400`. When the EmpowSec API or Personio cannot be reached, the
answer is `503` so the HR system delivers again later.

**What each event does**

| Event | Generic | BambooHR (`fields.status`) | Personio | EmpowSec |
|---|---|---|---|---|
| Hire / change | `employee.hired`, `employee.updated` | `Active` | `person.created`, `person.updated` with `status` `ACTIVE` | Create the user (`send_invite`), or update department / job title / office, or reactivate |
| Leave | `employee.terminated` | `Inactive` | `person.updated` with `status` `INACTIVE` | Deactivate (default) or remove (`OFFBOARD_MODE=remove`) |
| Delete | - | - | `person.deleted` | Skipped: the event carries no e-mail address |

Each answer lists what happened per person:

```json
{"dry_run": false, "results": [{"action": "join", "email": "jane.example@example.com", "status": "created", "detail": "", "reference": "E-1001"}]}
```

`status` is one of `created`, `invited` (the address already has an EmpowSec account; the person
joins when they accept), `updated`, `reactivated`, `deactivated`, `removed`, `unchanged`,
`not_found`, `skipped`, `refused` (with the API's code in `detail`, for example `ADMIN_PROTECTED`:
an API key cannot change a Company Admin, or `SEAT_LIMIT_REACHED`), or `would_*` in a dry run.

## Setup

1. **EmpowSec key.** Company settings > API: an API key with `users:read` and `users:write` (and
   `users:delete` if leavers should be removed rather than deactivated).
2. **Install:**

   ```bash
   python -m venv .venv && . .venv/bin/activate
   pip install -r requirements.txt waitress
   ```

3. **Configure** (see [`.env.example`](.env.example)). Start with `DRY_RUN=true`.

   | Variable | Meaning |
   |---|---|
   | `EMPOWSEC_API_KEY` (or `EMPOWSEC_CLIENT_ID` + `EMPOWSEC_CLIENT_SECRET`) | Company API credential |
   | `DRY_RUN` | `true`: change nothing, log and return the plan |
   | `OFFBOARD_MODE` | `deactivate` (default, keeps training history) or `remove` |
   | `SEND_INVITE` | `true` (default): new accounts get an e-mail to set their password |
   | `GENERIC_WEBHOOK_SECRET` | Enables `/webhooks/generic` |
   | `BAMBOOHR_WEBHOOK_KEY` | Enables `/webhooks/bamboohr`: the private key BambooHR returned when the webhook was created |
   | `PERSONIO_WEBHOOK_SECRET`, `PERSONIO_CLIENT_ID`, `PERSONIO_CLIENT_SECRET` | Enables `/webhooks/personio`; the API client needs `personio:persons:read` |

4. **Run** behind HTTPS (a reverse proxy, a load balancer or your platform's TLS):

   ```bash
   waitress-serve --port=8080 --call hr_onboarding_app:create_app
   ```

5. **Point the HR system at it.**
   - *BambooHR:* create a webhook for the fields `workEmail`, `firstName`, `lastName`, `department`,
     `jobTitle`, `location` and `status`, posting them under these names, to
     `https://<your host>/webhooks/bamboohr`.
   - *Personio:* create a v2 webhook for `person.created` and `person.updated` to
     `https://<your host>/webhooks/personio`. Personio sends only the person's id; the recipe reads
     name, e-mail address and status from the Personio API.
   - *Anything else* (an iPaaS, a script, another HR system): send the generic JSON and sign it.
     In Python: `hr_onboarding.sign_generic(body, secret)` returns the two headers.

Check the field names and signature details against your HR system's current webhook documentation;
vendors change them from time to time.

## Try it locally

```bash
export DRY_RUN=true GENERIC_WEBHOOK_SECRET=local-test-secret EMPOWSEC_API_KEY=csk_...
flask --app hr_onboarding_app run --port 8080 &
python - <<'EOF'
import json, os, urllib.request
from hr_onboarding import sign_generic
body = open("payloads/generic-hired.json", "rb").read()
headers = {"Content-Type": "application/json", **sign_generic(body, os.environ["GENERIC_WEBHOOK_SECRET"])}
request = urllib.request.Request("http://127.0.0.1:8080/webhooks/generic", body, headers)
print(json.load(urllib.request.urlopen(request)))
EOF
```

With `DRY_RUN=true` the answer shows `would_create` (or `unchanged` if Jane already exists).

## Good to know

- An API key cannot create, change or remove a **Company Admin**: such events come back `refused`
  with `ADMIN_PROTECTED`. Change admins in the app.
- **Seats:** a hire past your seat limit comes back `refused` with `SEAT_LIMIT_REACHED`.
- Names and e-mail addresses are only changed on create: for people who also belong to other
  organizations, the API does not let a company change them.
- The endpoint makes 1 to 2 API requests per person; the limit is 60 a minute per key. For a large
  first import use the bulk endpoint (`POST /api/v1/company/users/bulk`, see the
  [Zapier/Make recipe](../zapier-make-webhook-recipes)) or a directory sync instead.
- Logs contain e-mail addresses and outcomes, never secrets or signatures.

## Files

| File | What it is |
|---|---|
| `hr_onboarding.py` | Signature checks, payload parsing and the idempotent user changes |
| `hr_onboarding_app.py` | The Flask endpoint |
| `payloads/` | Example webhook bodies |
| `test_hr_onboarding.py` | Offline tests (`pytest`) |
| `requirements.txt`, `.env.example` | Install and configuration |
