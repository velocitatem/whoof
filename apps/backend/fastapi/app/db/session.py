from __future__ import annotations

from collections.abc import Generator

from sqlalchemy.orm import Session

from alveslib.db.session import (
    configure_engine,
    get_db as _get_db,
    init_db as _init_db,
    session_scope as session_scope,
)
from app.core.config import get_settings

_settings = get_settings()
_settings.ensure_dirs()
configure_engine(_settings.db_url)


def init_db() -> None:
    _settings.ensure_dirs()
    _init_db()


def get_db() -> Generator[Session, None, None]:
    yield from _get_db()
