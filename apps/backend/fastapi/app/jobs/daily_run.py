from __future__ import annotations

import argparse
import json

from alveslib.providers.registry import default_registry

from app.core.config import get_settings
from app.db.session import init_db, session_scope
from app.models import generate_prediction_batch, should_retrain, train_recovery_model


def _is_cold_start_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return (
        "no daily_features rows available for training" in message
        or "need at least 30 training rows for recovery model" in message
        or "no daily_features rows available for forecasting" in message
        or "no recovery scores available for forecasting" in message
        or "could not activate recovery model" in message
    )


def run_daily_pipeline(
    *,
    forecast_days: int | None = None,
    force_retrain: bool = False,
) -> dict[str, object]:
    settings = get_settings()
    settings.ensure_dirs()
    init_db()

    with session_scope() as session:
        registry = default_registry()
        ingest = registry.run_all_fetch(session, settings)
        upserted_daily = registry.assemble_features(session, settings)

        model_result: dict[str, object] | None = None
        if force_retrain or should_retrain(session, settings):
            try:
                model_result = train_recovery_model(session, settings)
            except RuntimeError as exc:
                if not _is_cold_start_error(exc):
                    raise
                model_result = {
                    "status": "skipped",
                    "reason": str(exc),
                }

        try:
            prediction_result = generate_prediction_batch(
                session,
                settings,
                days=forecast_days or settings.default_forecast_days,
            )
        except RuntimeError as exc:
            if not _is_cold_start_error(exc):
                raise
            prediction_result = {
                "status": "skipped",
                "reason": str(exc),
                "count": 0,
            }

    return {
        "ingest": ingest,
        "daily_features_upserted": upserted_daily,
        "model": model_result or {"status": "reused_active_model"},
        "predictions": prediction_result,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run daily recovery pipeline")
    parser.add_argument(
        "--forecast-days",
        type=int,
        default=None,
        help="Forecast horizon in days",
    )
    parser.add_argument(
        "--force-retrain",
        action="store_true",
        help="Retrain model even if retrain interval has not elapsed",
    )
    args = parser.parse_args()

    result = run_daily_pipeline(
        forecast_days=args.forecast_days,
        force_retrain=args.force_retrain,
    )
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
