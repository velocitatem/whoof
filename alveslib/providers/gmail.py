from __future__ import annotations

import json
from datetime import date, datetime, timezone
from email.utils import getaddresses
from typing import Any, Protocol

from sqlalchemy.orm import Session

from alveslib.db.repository import get_sync_state, set_sync_state, upsert_email_metadata
from alveslib.providers.base import Provider
from alveslib.providers.google_auth import load_google_credentials
from alveslib.time import to_iso_z, utc_now
from alveslib.types import FeatureColumn, IngestResult

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


class GmailSettings(Protocol):
    gmail_sync_lookback_days: int


def run_gmail_ingest(session: Session, settings: GmailSettings) -> IngestResult:
    try:
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
    except ImportError:
        return IngestResult(
            source="gmail",
            status="skipped",
            message="Google API client not installed",
        )

    credentials = load_google_credentials(settings, GMAIL_SCOPES)
    if credentials is None:
        return IngestResult(
            source="gmail",
            status="skipped",
            message="Missing GOOGLE_AUTHORIZED_USER_JSON or GOOGLE_AUTHORIZED_USER_FILE",
        )

    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    start_history_id = get_sync_state(session, "gmail.history_id")

    message_ids: set[str] = set()
    latest_history_id: str | None = None

    try:
        if start_history_id:
            message_ids, latest_history_id = _fetch_message_ids_from_history(
                service,
                start_history_id,
            )
        else:
            message_ids = _fetch_message_ids_full(
                service, settings.gmail_sync_lookback_days
            )
            latest_history_id = _current_history_id(service)
    except HttpError as exc:
        status = getattr(getattr(exc, "resp", None), "status", None)
        if status == 404:
            message_ids = _fetch_message_ids_full(
                service, settings.gmail_sync_lookback_days
            )
            latest_history_id = _current_history_id(service)
        else:
            return IngestResult(
                source="gmail",
                status="error",
                message=f"Gmail sync failed: {exc}",
            )

    rows: list[dict[str, Any]] = []
    for message_id in sorted(message_ids):
        try:
            row = _fetch_message_metadata(service, message_id)
        except Exception:
            continue
        if row is not None:
            rows.append(row)

    upserted = upsert_email_metadata(session, rows)
    set_sync_state(session, "gmail.last_success_at", to_iso_z(utc_now()))
    if latest_history_id:
        set_sync_state(session, "gmail.history_id", latest_history_id)

    return IngestResult(
        source="gmail",
        status="ok",
        fetched=len(rows),
        upserted=upserted,
    )


def _fetch_message_ids_full(service, lookback_days: int) -> set[str]:
    query = f"newer_than:{max(lookback_days, 1)}d"
    ids: set[str] = set()
    page_token: str | None = None

    while True:
        response = (
            service.users()
            .messages()
            .list(userId="me", q=query, maxResults=500, pageToken=page_token)
            .execute()
        )
        for item in response.get("messages", []):
            message_id = item.get("id")
            if message_id:
                ids.add(str(message_id))

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return ids


def _fetch_message_ids_from_history(
    service, start_history_id: str
) -> tuple[set[str], str | None]:
    ids: set[str] = set()
    page_token: str | None = None
    latest_history_id: str | None = None

    while True:
        response = (
            service.users()
            .history()
            .list(
                userId="me",
                startHistoryId=start_history_id,
                historyTypes=["messageAdded"],
                maxResults=500,
                pageToken=page_token,
            )
            .execute()
        )
        latest_history_id = response.get("historyId", latest_history_id)

        for history_item in response.get("history", []):
            for message_added in history_item.get("messagesAdded", []):
                message = message_added.get("message", {})
                message_id = message.get("id")
                if message_id:
                    ids.add(str(message_id))

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return ids, latest_history_id


def _current_history_id(service) -> str | None:
    response = service.users().getProfile(userId="me").execute()
    history_id = response.get("historyId")
    return str(history_id) if history_id else None


def _fetch_message_metadata(service, message_id: str) -> dict[str, Any] | None:
    response = (
        service.users()
        .messages()
        .get(
            userId="me",
            id=message_id,
            format="metadata",
            metadataHeaders=["From", "To", "Cc", "Date", "Subject"],
        )
        .execute()
    )

    payload = response.get("payload", {})
    headers_list = payload.get("headers", [])
    headers: dict[str, str] = {}
    for item in headers_list:
        name = item.get("name")
        value = item.get("value")
        if name and value:
            headers[name.lower()] = value

    from_value = headers.get("from", "")
    to_value = headers.get("to", "")
    cc_value = headers.get("cc", "")

    from_addresses = getaddresses([from_value])
    to_addresses = getaddresses([to_value])
    cc_addresses = getaddresses([cc_value])

    internal_date = _parse_internal_date(response.get("internalDate"))

    return {
        "message_id": str(response.get("id", message_id)),
        "thread_id": response.get("threadId"),
        "history_id": str(response.get("historyId"))
        if response.get("historyId")
        else None,
        "internal_date": internal_date,
        "from_address": from_addresses[0][1] if from_addresses else None,
        "to_count": len([addr for _, addr in to_addresses if addr]),
        "cc_count": len([addr for _, addr in cc_addresses if addr]),
        "label_ids": ",".join(sorted(response.get("labelIds", []))),
        "payload_json": json.dumps(response, sort_keys=True, separators=(",", ":")),
        "ingested_at": utc_now(),
    }


def _parse_internal_date(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        timestamp_ms = int(str(value))
    except ValueError:
        return None
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)


class GmailProvider(Provider):
    name = "gmail"

    def authenticate(self, settings: Any) -> bool:
        return load_google_credentials(settings, GMAIL_SCOPES) is not None

    def fetch(
        self, session: Session, settings: Any, since: date | None = None
    ) -> list[IngestResult]:
        return [run_gmail_ingest(session, settings)]

    def featurize(
        self, session: Session, date_range: tuple[date, date], settings: Any
    ) -> dict[date, dict[str, float]]:
        return {}

    def feature_columns(self) -> list[FeatureColumn]:
        return [
            FeatureColumn("email_incoming_count", "int", "Incoming email count"),
            FeatureColumn("email_tfidf_stress", "float", "Stress-weighted email TF-IDF"),
            FeatureColumn("email_tfidf_social", "float", "Social-weighted email TF-IDF"),
        ]
