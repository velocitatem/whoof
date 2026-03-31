from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from alveslib.db.models import RawEmailMetadata

CRITICAL_TERMS = frozenset(
    {
        "urgent",
        "asap",
        "critical",
        "deadline",
        "overdue",
        "escalation",
        "escalate",
        "blocker",
    }
)


@dataclass(slots=True)
class GmailFeatures:
    critical_emails: int = 0
    average_sent: int = 0
    incoming_count: int = 0
    after_hours_count: int = 0
    thread_count: int = 0


class GmailFeatProvider:
    def build(self, session: Session, timezone_name: str) -> dict[date, GmailFeatures]:
        stmt = select(RawEmailMetadata).where(
            RawEmailMetadata.internal_date.is_not(None)
        )
        rows = list(session.scalars(stmt))
        return self.get_features(rows, timezone_name)

    def get_features(
        self,
        raw_data: list[RawEmailMetadata],
        timezone_name: str,
    ) -> dict[date, GmailFeatures]:
        grouped: dict[date, list[RawEmailMetadata]] = {}
        for row in raw_data:
            if row.internal_date is None:
                continue
            local_day = _to_local_day(row.internal_date, timezone_name)
            grouped.setdefault(local_day, []).append(row)

        features_by_day: dict[date, GmailFeatures] = {}
        for day, items in grouped.items():
            recipients = [
                max((item.to_count or 0) + (item.cc_count or 0), 0) for item in items
            ]
            critical = sum(
                1 for item in items if _contains_critical_subject(item.payload_json)
            )
            after_hours = sum(
                1
                for item in items
                if _is_after_hours(item.internal_date, timezone_name)
            )
            threads = len({item.thread_id for item in items if item.thread_id})

            avg_sent = (
                int(round(sum(recipients) / len(recipients))) if recipients else 0
            )
            features_by_day[day] = GmailFeatures(
                critical_emails=critical,
                average_sent=avg_sent,
                incoming_count=len(items),
                after_hours_count=after_hours,
                thread_count=threads,
            )

        return features_by_day


def _to_local_day(value: datetime, timezone_name: str) -> date:
    tz = _timezone(timezone_name)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(tz).date()


def _is_after_hours(value: datetime | None, timezone_name: str) -> bool:
    if value is None:
        return False
    tz = _timezone(timezone_name)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    local_hour = value.astimezone(tz).hour
    return local_hour >= 20 or local_hour < 7


def _contains_critical_subject(payload_json: str) -> bool:
    subject = _extract_subject(payload_json)
    if not subject:
        return False
    tokens = re.sub(r"[^a-zA-Z0-9\s]", " ", subject.lower()).split()
    if not tokens:
        return False
    return any(token in CRITICAL_TERMS for token in tokens)


def _extract_subject(payload_json: str) -> str:
    try:
        payload = json.loads(payload_json)
    except (TypeError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    headers = payload.get("payload", {}).get("headers", [])
    if not isinstance(headers, list):
        return ""
    for item in headers:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).lower()
        if name == "subject":
            return str(item.get("value", ""))
    return ""


def _timezone(timezone_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone_name)
    except Exception:
        return ZoneInfo("UTC")
