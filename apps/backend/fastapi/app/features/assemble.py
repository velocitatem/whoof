from __future__ import annotations

from sqlalchemy.orm import Session

from alveslib.features import assemble_daily_features as _assemble

from app.core.config import Settings


def assemble_daily_features(session: Session, settings: Settings) -> int:
    return _assemble(session, settings)
