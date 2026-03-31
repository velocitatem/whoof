from __future__ import annotations

from datetime import date
from typing import Protocol, TypeVar

from sqlalchemy.orm import Session

FeatureType = TypeVar("FeatureType")


class FeatureProvider(Protocol[FeatureType]):
    def build(
        self, session: Session, timezone_name: str
    ) -> dict[date, FeatureType]: ...
