from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from app.core.config import Settings


def load_google_credentials(
    settings: Settings, scopes: list[str]
) -> Credentials | None:
    info = _load_authorized_user_info(settings)
    if not info:
        return None

    credentials = Credentials.from_authorized_user_info(info, scopes=scopes)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        _persist_credentials_if_file(settings, credentials)
    return credentials


def _load_authorized_user_info(settings: Settings) -> dict[str, Any] | None:
    if settings.google_authorized_user_json:
        try:
            return json.loads(settings.google_authorized_user_json)
        except json.JSONDecodeError:
            return None

    if settings.google_authorized_user_file:
        path = Path(settings.google_authorized_user_file)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None

    return None


def _persist_credentials_if_file(settings: Settings, credentials: Credentials) -> None:
    if not settings.google_authorized_user_file:
        return
    path = Path(settings.google_authorized_user_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(credentials.to_json(), encoding="utf-8")
