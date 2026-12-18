"""Web endpoint for HR webhooks: POST /webhooks/generic, /webhooks/bamboohr, /webhooks/personio.

    flask --app hr_onboarding_app run --port 8080                         # local test
    waitress-serve --port=8080 --call hr_onboarding_app:create_app        # production (pip install waitress)

Put it behind HTTPS (a reverse proxy or your platform's TLS). A source is enabled only when its
secret is set (see .env.example).

Copyright (c) 2026 EmpowSec Corporation. MIT License.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

import httpx
from empowsec import CompanyClient, EmpowSecError
from flask import Flask, request
from hr_onboarding import (
    SOURCES,
    PayloadError,
    PersonioClient,
    PersonLookup,
    Settings,
    SignatureError,
    process,
)

log = logging.getLogger("hr_onboarding")


def create_app(
    settings: Optional[Settings] = None,
    client: Optional[CompanyClient] = None,
    personio_lookup: Optional[PersonLookup] = None,
) -> Flask:
    settings = settings or Settings.from_env()
    client = client or CompanyClient()  # EMPOWSEC_API_KEY or EMPOWSEC_CLIENT_ID / EMPOWSEC_CLIENT_SECRET
    if personio_lookup is None and os.environ.get("PERSONIO_CLIENT_ID") and os.environ.get("PERSONIO_CLIENT_SECRET"):
        personio_lookup = PersonioClient(
            os.environ["PERSONIO_CLIENT_ID"], os.environ["PERSONIO_CLIENT_SECRET"]
        ).get_person

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    if settings.dry_run:
        log.warning("DRY_RUN is on: changes are logged, nothing is written to EmpowSec")

    @app.get("/healthz")
    def health() -> dict[str, Any]:
        return {"ok": True, "dry_run": settings.dry_run, "sources": sorted(settings.secrets)}

    @app.post("/webhooks/<source>")
    def webhook(source: str) -> tuple[dict[str, Any], int]:
        if source not in SOURCES or source not in settings.secrets:
            return {"error": "not found"}, 404
        try:
            outcomes = process(
                source,
                request.get_data(),
                dict(request.headers),
                client,
                settings,
                personio_lookup=personio_lookup,
            )
        except SignatureError as error:
            log.warning("rejected a %s delivery: %s", source, error)
            return {"error": "invalid signature"}, 401
        except PayloadError as error:
            return {"error": str(error)}, 400
        except httpx.HTTPError as error:
            log.error("HR system lookup failed for a %s delivery: %s", source, type(error).__name__)
            return {"error": "HR system lookup failed, try again later"}, 503
        except EmpowSecError as error:
            # Rate limit, outage or credentials: answer 503 so the HR system delivers again later.
            log.error("EmpowSec API error for a %s delivery: %s", source, error)
            return {"error": "EmpowSec API error, try again later"}, 503
        for outcome in outcomes:
            log.info("%s %s %s: %s %s", source, outcome.action, outcome.email, outcome.status, outcome.detail)
        return {"dry_run": settings.dry_run, "results": [outcome.as_dict() for outcome in outcomes]}, 200

    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", "8080")))
