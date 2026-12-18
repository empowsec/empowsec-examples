# Zapier and Make: call the EmpowSec API without code

Ready-made requests for the **Webhooks by Zapier** action (*Custom Request*) and the **Make HTTP**
module (*Make a request*): add new hires from any HR tool, form or spreadsheet, deactivate leavers,
and pull training and risk figures into a digest or a sheet.

| | |
|---|---|
| API | Company API |
| Scopes | `users:read`, `users:write` (people); `reports:read` (reports). Give the key only what your Zaps or scenarios use |
| Changes data | Requests 2 to 4 do |

Every file in [`requests/`](requests) holds one request: method, URL, query, headers and JSON body,
checked against the [OpenAPI description](https://app.empowsec.com/docs/api/openapi.yaml) by the
tests of this repository.

| File | Request | Scope |
|---|---|---|
| `1-find-user-by-email.json` | `GET /api/v1/company/users?search=...` | `users:read` |
| `2-create-user.json` | `POST /api/v1/company/users` | `users:write` |
| `3-deactivate-user.json` | `PUT /api/v1/company/users/{id}` with `{"is_active": false}` | `users:write` |
| `4-bulk-create-users.json` | `POST /api/v1/company/users/bulk` (up to 100 people) | `users:write` |
| `5-training-report.json` | `GET /api/v1/company/reports/training` | `reports:read` |
| `6-risk-scores.json` | `GET /api/v1/company/reports/risk-scores` | `reports:read` |

## The API key

Create a Company API key in EmpowSec (company settings > API) with only the scopes your automation
needs. Zapier and Make keep it in the step or connection configuration, so:

- use a key for this automation only, and name it after it ("Zapier HR onboarding");
- never paste it into a field that is shown in task history or sent on (for example a message text);
- rotate it when someone with access to the Zap or scenario leaves.

## Zapier: Webhooks by Zapier, Custom Request

Webhooks by Zapier is available on Zapier's paid plans.

| Field | Value |
|---|---|
| Method | from the file (`GET`, `POST`, `PUT`) |
| URL | from the file; for GET requests add the query, for example `https://app.empowsec.com/api/v1/company/users?search=` + the e-mail field of the trigger |
| Data | the `body` of the file, with the trigger fields mapped in (`name`, `email`, `department`, ...) |
| Unflatten | No |
| Headers | `Authorization` = `Bearer csk_...`, `Accept` = `application/json`, `Content-Type` = `application/json` |

**New hire, without duplicates:**

1. Trigger: your HR tool, form or sheet ("new employee", "new row").
2. Webhooks by Zapier, Custom Request: `1-find-user-by-email.json` with the e-mail field.
3. Filter (or Paths): continue only if the result has no `data` row whose `email` equals the
   trigger's e-mail address (`search` is a partial match).
4. Webhooks by Zapier, Custom Request: `2-create-user.json` with the trigger fields mapped in.

**Leaver:** step 2 as above, then `3-deactivate-user.json` with the `id` of the matching row in the
URL. Deactivating keeps the person's training history; `DELETE /api/v1/company/users/{id}` (scope
`users:delete`) removes them.

## Make: HTTP, Make a request

| Field | Value |
|---|---|
| URL | from the file |
| Method | from the file |
| Headers | `Authorization` = `Bearer csk_...`, `Accept` = `application/json` |
| Query string | the `query` of the file, as name/value pairs |
| Body type | Raw, content type JSON (application/json) |
| Request content | the `body` of the file, with fields of earlier modules mapped in |
| Parse response | Yes |

If your Make plan offers API key authentication for the HTTP module, store the key there
(header `Authorization`, value `Bearer csk_...`) instead of typing it into the headers.

**New hire, without duplicates:** HTTP (`1-find-user-by-email.json`) > Router: route A with the
filter "no `data[]` row whose `email` equals the address" > HTTP (`2-create-user.json`). Lists
answer at most 100 rows a page (`meta.last_page` tells whether there are more).

## Answers and errors

| Status | Meaning | What to do |
|---|---|---|
| 200 / 201 | Done. The answer has `data` (and `message`) | Map `data.id` for later steps |
| 401 | Key missing, wrong or revoked | Check the `Authorization` header (`Bearer ` + key) |
| 403 | Missing scope (`error.message` names it) or API access not in the plan | Add the scope to the key |
| 422 `INVITATION_SENT` | The address already has an EmpowSec account; it was invited | Nothing: the person joins once they accept |
| 422 `SEAT_LIMIT_REACHED` | No seats left | Free or buy seats |
| 422 `VALIDATION_ERROR` | A field is invalid; `errors` names it | Fix the mapping |
| 429 | More than 60 requests a minute for this key | Zapier: turn on autoreplay. Make: add a Break error handler with retries |

All error codes: <https://www.empowsec.com/docs/errors>. API documentation:
<https://app.empowsec.com/docs>.

For larger volumes, error handling and signed webhooks from HR systems, see the
[HR onboarding recipe](../hr-new-hire-onboarding).
