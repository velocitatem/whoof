from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Literal

TrendLabel = Literal["rising", "falling", "peak", "valley", "stable"]


@dataclass
class IngestResult:
    source: str
    status: str
    fetched: int = 0
    upserted: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class FeatureColumn:
    name: str
    dtype: str
    description: str


@dataclass
class DailyFeatureRow:
    date: date
    values: dict[str, float | int | None]


@dataclass
class DriverAttribution:
    feature_name: str
    contribution: float
    direction: Literal["up", "down"]
    rationale: str | None = None
    insight_text: str | None = None


@dataclass
class ForecastPoint:
    target_date: date
    horizon_days: int
    predicted_recovery: float
    valley_risk: float
    risk_level: str
    trend_label: TrendLabel
    confidence_lower: float | None = None
    confidence_upper: float | None = None
    model_name: str = ""
    model_version: str = ""
    generated_at: datetime | None = None
    drivers: list[DriverAttribution] = field(default_factory=list)


@dataclass
class TrendSegment:
    start_date: date
    end_date: date
    kind: Literal["peak", "valley"]
    severity: float
    top_drivers: list[DriverAttribution] = field(default_factory=list)


@dataclass
class PeakValley:
    target_date: date
    kind: Literal["peak", "valley"]
    score: float
    severity: float


@dataclass
class ActionableInsight:
    headline: str
    body: str
    kind: Literal["peak", "valley", "transition"]
    relevant_date: date
    recommendation: str
