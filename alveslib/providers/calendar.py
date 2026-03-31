from __future__ import annotations

import json
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Any, Protocol

from sqlalchemy.orm import Session

from alveslib.db.repository import get_sync_state, set_sync_state, upsert_calendar_events
from alveslib.providers.base import Provider
from alveslib.providers.google_auth import load_google_credentials
from alveslib.time import parse_datetime, to_iso_z, utc_now
from alveslib.types import FeatureColumn, IngestResult

CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]


class CalendarSettings(Protocol):
    calendar_id: str
    calendar_sync_lookback_days: int


def run_calendar_ingest(session: Session, settings: CalendarSettings) -> IngestResult:
    try:
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
    except ImportError:
        return IngestResult(
            source="calendar",
            status="skipped",
            message="Google API client not installed",
        )

    credentials = load_google_credentials(settings, CALENDAR_SCOPES)
    if credentials is None:
        return IngestResult(
            source="calendar",
            status="skipped",
            message="Missing GOOGLE_AUTHORIZED_USER_JSON or GOOGLE_AUTHORIZED_USER_FILE",
        )

    service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
    sync_token = get_sync_state(session, "calendar.sync_token")
    fetched_rows: list[dict[str, Any]] = []

    try:
        fetched_rows, next_sync_token = _fetch_calendar_events(
            service=service,
            settings=settings,
            sync_token=sync_token,
        )
    except HttpError as exc:
        status = getattr(getattr(exc, "resp", None), "status", None)
        if status == 410 and sync_token:
            set_sync_state(session, "calendar.sync_token", "")
            fetched_rows, next_sync_token = _fetch_calendar_events(
                service=service,
                settings=settings,
                sync_token=None,
            )
        else:
            return IngestResult(
                source="calendar",
                status="error",
                message=f"Calendar sync failed: {exc}",
            )

    upserted = upsert_calendar_events(session, fetched_rows)
    set_sync_state(session, "calendar.last_success_at", to_iso_z(utc_now()))
    if next_sync_token:
        set_sync_state(session, "calendar.sync_token", next_sync_token)

    return IngestResult(
        source="calendar",
        status="ok",
        fetched=len(fetched_rows),
        upserted=upserted,
    )


def _fetch_calendar_events(
    *,
    service,
    settings: CalendarSettings,
    sync_token: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    rows: list[dict[str, Any]] = []
    page_token: str | None = None
    next_sync_token: str | None = None

    while True:
        params: dict[str, Any] = {
            "calendarId": settings.calendar_id,
            "showDeleted": True,
            "singleEvents": True,
            "maxResults": 2500,
            "pageToken": page_token,
        }
        if sync_token:
            params["syncToken"] = sync_token
        else:
            lookback_start = datetime.combine(
                (
                    utc_now() - timedelta(days=settings.calendar_sync_lookback_days)
                ).date(),
                dt_time.min,
                tzinfo=timezone.utc,
            )
            params["timeMin"] = to_iso_z(lookback_start)

        response = service.events().list(**params).execute()
        for event in response.get("items", []):
            rows.append(_normalize_event(settings.calendar_id, event))

        page_token = response.get("nextPageToken")
        if page_token is None:
            next_sync_token = response.get("nextSyncToken")
            break

    return rows, next_sync_token


def _normalize_event(calendar_id: str, event: dict[str, Any]) -> dict[str, Any]:
    start_at = _extract_event_datetime(event.get("start"))
    end_at = _extract_event_datetime(event.get("end"))
    updated_at = parse_datetime(event.get("updated"))

    return {
        "calendar_id": calendar_id,
        "event_id": str(event.get("id", "")),
        "status": str(event.get("status", "confirmed")),
        "summary": event.get("summary"),
        "start_at": start_at,
        "end_at": end_at,
        "updated_at_provider": updated_at,
        "payload_json": json.dumps(event, sort_keys=True, separators=(",", ":")),
        "ingested_at": utc_now(),
    }


def _extract_event_datetime(value: Any) -> datetime | None:
    if not isinstance(value, dict):
        return None
    date_time = value.get("dateTime")
    if isinstance(date_time, str):
        parsed = parse_datetime(date_time)
        if parsed is not None:
            return parsed
    date_only = value.get("date")
    if isinstance(date_only, str):
        try:
            parsed_date = datetime.fromisoformat(date_only)
        except ValueError:
            return None
        return parsed_date.replace(tzinfo=timezone.utc)
    return None


class CalendarProvider(Provider):
    name = "calendar"

    def authenticate(self, settings: Any) -> bool:
        return load_google_credentials(settings, CALENDAR_SCOPES) is not None

    def fetch(
        self, session: Session, settings: Any, since: date | None = None
    ) -> list[IngestResult]:
        return [run_calendar_ingest(session, settings)]

    def featurize(
        self, session: Session, date_range: tuple[date, date], settings: Any
    ) -> dict[date, dict[str, float]]:
        return {}

    def feature_columns(self) -> list[FeatureColumn]:
        return [
            FeatureColumn("calendar_event_count", "int", "Event count"),
            FeatureColumn("calendar_minutes", "int", "Scheduled minutes"),
            FeatureColumn("calendar_back_to_back_count", "int", "Back-to-back blocks"),
        ]
