from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from alveslib.db.models import RawCalendarEvent


@dataclass(slots=True)
class CalendarFeatures:
    meeting_count: int = 0
    calendar_minutes: int = 0
    late_meetings: int = 0
    early_meetings: int = 0
    back_to_back_count: int = 0
    longest_focus_block_minutes: int = 12 * 60


@dataclass(slots=True)
class _EventWindow:
    start_local: datetime
    end_local: datetime


class CalendarFeatProvider:
    def build(
        self, session: Session, timezone_name: str
    ) -> dict[date, CalendarFeatures]:
        stmt = select(RawCalendarEvent).where(RawCalendarEvent.start_at.is_not(None))
        rows = [item for item in session.scalars(stmt) if item.status != "cancelled"]
        return self.get_features(rows, timezone_name)

    def get_features(
        self,
        raw_data: list[RawCalendarEvent],
        timezone_name: str,
    ) -> dict[date, CalendarFeatures]:
        events_by_day: dict[date, list[_EventWindow]] = {}

        for event in raw_data:
            if event.start_at is None:
                continue
            start_at = _to_local(event.start_at, timezone_name)
            end_source = (
                event.end_at if event.end_at and event.end_at > event.start_at else None
            )
            end_at = _to_local(
                end_source or (event.start_at + timedelta(minutes=30)),
                timezone_name,
            )
            day = start_at.date()
            events_by_day.setdefault(day, []).append(
                _EventWindow(start_local=start_at, end_local=end_at)
            )

        features_by_day: dict[date, CalendarFeatures] = {}
        for day, windows in events_by_day.items():
            ordered = sorted(windows, key=lambda item: item.start_local)
            calendar_minutes = sum(
                max(int((w.end_local - w.start_local).total_seconds() // 60), 0)
                for w in ordered
            )
            late = sum(1 for w in ordered if w.start_local.hour >= 18)
            early = sum(1 for w in ordered if w.start_local.hour < 9)
            back_to_back = _count_back_to_back(ordered)
            focus_block = _longest_focus_block(day, ordered, timezone_name)

            features_by_day[day] = CalendarFeatures(
                meeting_count=len(ordered),
                calendar_minutes=calendar_minutes,
                late_meetings=late,
                early_meetings=early,
                back_to_back_count=back_to_back,
                longest_focus_block_minutes=focus_block,
            )

        return features_by_day


def _to_local(value: datetime, timezone_name: str) -> datetime:
    tz = _timezone(timezone_name)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(tz)


def _count_back_to_back(windows: list[_EventWindow]) -> int:
    if len(windows) < 2:
        return 0
    count = 0
    threshold = timedelta(minutes=15)
    for idx in range(len(windows) - 1):
        gap = windows[idx + 1].start_local - windows[idx].end_local
        if timedelta(0) <= gap <= threshold:
            count += 1
    return count


def _longest_focus_block(
    day: date,
    windows: list[_EventWindow],
    timezone_name: str,
) -> int:
    tz = _timezone(timezone_name)
    window_start = datetime.combine(day, dt_time(hour=8), tzinfo=tz)
    window_end = datetime.combine(day, dt_time(hour=20), tzinfo=tz)

    intervals: list[tuple[datetime, datetime]] = []
    for event in windows:
        if event.end_local <= window_start or event.start_local >= window_end:
            continue
        intervals.append(
            (max(event.start_local, window_start), min(event.end_local, window_end))
        )

    if not intervals:
        return 12 * 60

    intervals.sort(key=lambda item: item[0])
    merged: list[tuple[datetime, datetime]] = [intervals[0]]
    for start_at, end_at in intervals[1:]:
        last_start, last_end = merged[-1]
        if start_at <= last_end:
            merged[-1] = (last_start, max(last_end, end_at))
        else:
            merged.append((start_at, end_at))

    free_blocks: list[int] = []
    cursor = window_start
    for start_at, end_at in merged:
        free_blocks.append(max(int((start_at - cursor).total_seconds() // 60), 0))
        cursor = max(cursor, end_at)
    free_blocks.append(max(int((window_end - cursor).total_seconds() // 60), 0))
    return max(free_blocks) if free_blocks else 0


def _timezone(timezone_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone_name)
    except Exception:
        return ZoneInfo("UTC")
