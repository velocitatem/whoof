from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from alveslib.features import assemble_daily_features
from alveslib.providers.calendar import CalendarProvider, run_calendar_ingest
from alveslib.providers.gmail import GmailProvider, run_gmail_ingest
from alveslib.providers.whoop import WhoopProvider, run_whoop_ingest
from alveslib.types import IngestResult


class FeatureRegistry:
    def __init__(self) -> None:
        self.providers = [
            WhoopProvider(),
            CalendarProvider(),
            GmailProvider(),
        ]

    def run_all_fetch(self, session: Session, settings: Any) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        for p in self.providers:
            res = p.fetch(session, settings)
            if isinstance(res, IngestResult):
                out.append(res.to_dict())
            else:
                out.extend([r.to_dict() for r in res])
        return out

    def assemble_features(self, session: Session, settings: Any) -> int:
        return assemble_daily_features(session, settings)


def default_registry() -> FeatureRegistry:
    return FeatureRegistry()


def run_legacy_ingest(session: Session, settings: Any) -> dict[str, object]:
    whoop = [item.to_dict() for item in run_whoop_ingest(session, settings)]
    calendar = run_calendar_ingest(session, settings).to_dict()
    gmail = run_gmail_ingest(session, settings).to_dict()
    return {"whoop": whoop, "calendar": calendar, "gmail": gmail}
