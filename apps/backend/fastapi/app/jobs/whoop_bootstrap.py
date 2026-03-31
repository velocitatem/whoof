from __future__ import annotations

import argparse
import json
import os
from urllib.parse import urlencode

import requests

from app.core.config import get_settings
from app.db.repository import set_sync_state
from app.db.session import init_db, session_scope


def run_whoop_bootstrap(*, code: str | None, show_token: bool) -> dict[str, object]:
    settings = get_settings()

    client_id = _env_value("WHOOP_CLIENT_ID", "CLIENT_ID")
    client_secret = _env_value("WHOOP_CLIENT_SECRET", "CLIENT_SECRET")
    redirect_uri = _env_value("WHOOP_REDIRECT_URI", "REDIRECT_URI")
    if not redirect_uri:
        redirect_uri = "http://localhost:9080/callback"

    if not client_id or not client_secret:
        raise RuntimeError("Missing WHOOP client credentials")

    auth_url = _authorize_url(client_id=client_id, redirect_uri=redirect_uri)
    if not code:
        return {
            "status": "awaiting_code",
            "authorize_url": auth_url,
            "next_step": "Run again with --code after approving access",
        }

    token_payload = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
    }
    response = requests.post(
        settings.whoop_token_url,
        data=token_payload,
        timeout=settings.whoop_request_timeout,
    )
    if response.status_code >= 400:
        raise RuntimeError(
            f"WHOOP authorization-code exchange failed ({response.status_code}): {response.text}"
        )

    body = response.json()
    refresh_token = body.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("WHOOP response did not include a refresh_token")

    init_db()
    with session_scope() as session:
        set_sync_state(session, "whoop.refresh_token", refresh_token)

    return {
        "status": "ok",
        "authorize_url": auth_url,
        "stored_sync_key": "whoop.refresh_token",
        "refresh_token": refresh_token if show_token else _mask_token(refresh_token),
    }


def _authorize_url(*, client_id: str, redirect_uri: str) -> str:
    base_url = os.getenv(
        "WHOOP_AUTHORIZE_URL", "https://api.prod.whoop.com/oauth/oauth2/auth"
    )
    scope = os.getenv(
        "WHOOP_SCOPE",
        "offline read:recovery read:sleep read:workout read:cycles",
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
        }
    )
    return f"{base_url}?{query}"


def _env_value(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value.strip()
    return None


def _mask_token(value: str) -> str:
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}...{value[-4:]}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap WHOOP refresh token")
    parser.add_argument(
        "--code",
        default=None,
        help="OAuth authorization code returned by WHOOP callback",
    )
    parser.add_argument(
        "--show-token",
        action="store_true",
        help="Print full refresh token in output",
    )
    args = parser.parse_args()

    result = run_whoop_bootstrap(code=args.code, show_token=args.show_token)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
