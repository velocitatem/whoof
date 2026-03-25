from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class IngestResult:
    source: str
    status: str
    fetched: int = 0
    upserted: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
