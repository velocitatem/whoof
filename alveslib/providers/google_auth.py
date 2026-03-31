from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials


def load_google_credentials(settings: Any, scopes: list[str]) -> Credentials | None:
    info = _load_authorized_user_info(settings)
    if not info:
        return None

    credentials = Credentials.from_authorized_user_info(info, scopes=scopes)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        _persist_credentials_if_file(settings, credentials)
    return credentials


def _load_authorized_user_info(settings: Any) -> dict[str, Any] | None:
    if getattr(settings, "google_authorized_user_json", None):
        try:
            return json.loads(settings.google_authorized_user_json)
        except json.JSONDecodeError:
            return None

    path_str = getattr(settings, "google_authorized_user_file", None)
    if path_str:
        path = Path(path_str)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None

    return None


def _persist_credentials_if_file(settings: Any, credentials: Credentials) -> None:
    path_str = getattr(settings, "google_authorized_user_file", None)
    if not path_str:
        return
    path = Path(path_str)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(credentials.to_json(), encoding="utf-8")
