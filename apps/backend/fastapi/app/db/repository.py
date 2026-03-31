from __future__ import annotations

from alveslib.db.repository import (
    active_model,
    create_model_registry_row,
    daily_features_series,
    deactivate_models,
    explanations_for_prediction,
    get_sync_state,
    latest_feature,
    latest_prediction_batch_at,
    prediction_for_date,
    predictions_for_latest_batch,
    replace_prediction_batch,
    set_sync_state,
    upsert_calendar_events,
    upsert_daily_features,
    upsert_email_metadata,
    upsert_loop_snapshots,
)

__all__ = [
    "active_model",
    "create_model_registry_row",
    "daily_features_series",
    "deactivate_models",
    "explanations_for_prediction",
    "get_sync_state",
    "latest_feature",
    "latest_prediction_batch_at",
    "prediction_for_date",
    "predictions_for_latest_batch",
    "replace_prediction_batch",
    "set_sync_state",
    "upsert_calendar_events",
    "upsert_daily_features",
    "upsert_email_metadata",
    "upsert_loop_snapshots",
]
