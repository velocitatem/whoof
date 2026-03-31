from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

from app.core.config import get_settings


DEFAULT_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
]


def bootstrap_google_oauth(*, no_browser: bool = False) -> dict[str, object]:
    settings = get_settings()
    settings.ensure_dirs()

    output_path = Path(settings.google_authorized_user_file or "")
    if not output_path:
        raise RuntimeError("GOOGLE_AUTHORIZED_USER_FILE is required")

    flow = _build_flow(DEFAULT_SCOPES)
    port = int(os.getenv("GOOGLE_OAUTH_PORT", "8765"))
    credentials = flow.run_local_server(
        host="localhost",
        port=port,
        open_browser=not no_browser,
        access_type="offline",
        prompt="consent",
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(credentials.to_json(), encoding="utf-8")

    return {
        "status": "ok",
        "output_path": str(output_path),
        "scopes": credentials.scopes,
        "has_refresh_token": bool(credentials.refresh_token),
    }


def _build_flow(scopes: list[str]) -> InstalledAppFlow:
    client_json = os.getenv("GOOGLE_OAUTH_CLIENT_JSON")
    client_file = os.getenv("GOOGLE_OAUTH_CLIENT_FILE")

    if client_json:
        try:
            config = json.loads(client_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GOOGLE_OAUTH_CLIENT_JSON is not valid JSON") from exc
        return InstalledAppFlow.from_client_config(config, scopes=scopes)

    if client_file:
        path = Path(client_file)
        if not path.exists():
            raise RuntimeError(f"GOOGLE_OAUTH_CLIENT_FILE does not exist: {path}")
        return InstalledAppFlow.from_client_secrets_file(str(path), scopes=scopes)

    raise RuntimeError(
        "Missing Google OAuth client config. Set GOOGLE_OAUTH_CLIENT_JSON or GOOGLE_OAUTH_CLIENT_FILE."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap Google OAuth credentials")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open browser automatically",
    )
    args = parser.parse_args()

    result = bootstrap_google_oauth(no_browser=args.no_browser)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
