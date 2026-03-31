from __future__ import annotations

import argparse
import json

from app.core.config import get_settings
from app.db.session import init_db, session_scope
from app.models import train_recovery_model


def _is_cold_start_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "no daily_features rows available for training" in message
        or "need at least 30 training rows for recovery model" in message
    )


def run_retrain() -> dict[str, object]:
    settings = get_settings()
    settings.ensure_dirs()
    init_db()

    with session_scope() as session:
        try:
            result = train_recovery_model(session, settings)
        except RuntimeError as exc:
            if not _is_cold_start_error(exc):
                raise
            result = {"status": "skipped", "reason": str(exc)}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrain recovery forecast model")
    parser.parse_args()
    result = run_retrain()
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
