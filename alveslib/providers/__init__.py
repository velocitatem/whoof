from __future__ import annotations

from alveslib.providers.base import Provider
from alveslib.providers.calendar import CalendarProvider, run_calendar_ingest
from alveslib.providers.gmail import GmailProvider, run_gmail_ingest
from alveslib.providers.google_auth import load_google_credentials
from alveslib.providers.registry import FeatureRegistry, default_registry, run_legacy_ingest
from alveslib.providers.whoop import WhoopProvider, run_whoop_ingest

__all__ = [
    "Provider",
    "WhoopProvider",
    "GmailProvider",
    "CalendarProvider",
    "run_whoop_ingest",
    "run_gmail_ingest",
    "run_calendar_ingest",
    "load_google_credentials",
    "FeatureRegistry",
    "default_registry",
    "run_legacy_ingest",
]
