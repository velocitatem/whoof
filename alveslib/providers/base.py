from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from alveslib.types import FeatureColumn, IngestResult

if TYPE_CHECKING:
    pass


class Provider(ABC):
    name: str

    @abstractmethod
    def authenticate(self, settings: Any) -> bool:
        raise NotImplementedError

    @abstractmethod
    def fetch(
        self, session: Session, settings: Any, since: date | None = None
    ) -> list[IngestResult] | IngestResult:
        raise NotImplementedError

    @abstractmethod
    def featurize(
        self, session: Session, date_range: tuple[date, date], settings: Any
    ) -> dict[date, dict[str, float]]:
        raise NotImplementedError

    @abstractmethod
    def feature_columns(self) -> list[FeatureColumn]:
        raise NotImplementedError
