from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.repository import (
    explanations_for_prediction,
    latest_feature,
    predictions_for_latest_batch,
)


def generate_daily_summary(session: Session, settings: Settings) -> dict[str, object]:
    feature = latest_feature(session)
    predictions = predictions_for_latest_batch(session, settings.default_forecast_days)

    summary: dict[str, object] = {
        "latest_date": str(feature.date) if feature else None,
        "latest_recovery": feature.recovery_score if feature else None,
        "forecast": [
            {
                "date": str(item.target_date),
                "horizon_days": item.horizon_days,
                "predicted_recovery": round(item.predicted_recovery, 2),
                "valley_risk": round(item.valley_risk, 4),
                "risk_level": item.risk_level,
            }
            for item in predictions
        ],
    }

    risk_windows = _risk_windows(predictions)
    summary["risk_windows"] = risk_windows

    drivers: list[dict[str, object]] = []
    target_prediction = next(
        (item for item in predictions if item.risk_level == "high"), None
    )
    if target_prediction is None and predictions:
        target_prediction = predictions[0]

    if target_prediction is not None:
        drivers = [
            {
                "feature": explanation.feature_name,
                "direction": explanation.direction,
                "contribution": round(explanation.contribution, 4),
                "rationale": explanation.rationale,
            }
            for explanation in explanations_for_prediction(
                session, target_prediction.id
            )
        ]
    summary["drivers"] = drivers

    summary["recommendations"] = _recommendations(predictions, drivers)

    output_path = settings.reports_dir / "daily_summary.json"
    output_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    _write_html_report(output_path.with_suffix(".html"), summary)
    summary["output_path"] = str(output_path)
    return summary


def _risk_windows(predictions) -> list[dict[str, str]]:
    windows: list[dict[str, str]] = []
    active_start = None
    active_end = None
    active_level = None

    for prediction in predictions:
        if prediction.risk_level == "low":
            if active_start is not None:
                windows.append(
                    {
                        "start": str(active_start),
                        "end": str(active_end),
                        "level": active_level or "medium",
                    }
                )
                active_start = None
                active_end = None
                active_level = None
            continue

        if active_start is None:
            active_start = prediction.target_date
            active_end = prediction.target_date
            active_level = prediction.risk_level
            continue

        active_end = prediction.target_date
        if prediction.risk_level == "high":
            active_level = "high"

    if active_start is not None:
        windows.append(
            {
                "start": str(active_start),
                "end": str(active_end),
                "level": active_level or "medium",
            }
        )
    return windows


def _recommendations(predictions, drivers: list[dict[str, object]]) -> list[str]:
    if not predictions:
        return ["No forecast available yet. Run the daily pipeline first."]

    high_risk = [item for item in predictions if item.risk_level == "high"]
    medium_risk = [item for item in predictions if item.risk_level == "medium"]

    recommendations: list[str] = []
    if high_risk:
        recommendations.append(
            "Protect at least one 90-minute focus block in the next high-risk window."
        )
        recommendations.append(
            "Move optional meetings away from evenings during high-risk days."
        )
    elif medium_risk:
        recommendations.append(
            "Keep workload flexible for the next few days and avoid stacking hard tasks."
        )
    else:
        recommendations.append(
            "Forecast is stable. Use upcoming days for higher-cognitive workload."
        )

    if any(driver["feature"].startswith("calendar_") for driver in drivers):
        recommendations.append(
            "Calendar load is a driver. Reduce back-to-back meetings where possible."
        )
    if any(driver["feature"].startswith("email_") for driver in drivers):
        recommendations.append(
            "After-hours email appears relevant. Set an evening cutoff when possible."
        )

    return recommendations


def _write_html_report(path: Path, summary: dict[str, object]) -> None:
    forecast_rows = "\n".join(
        f"<tr><td>{item['date']}</td><td>{item['predicted_recovery']}</td><td>{item['valley_risk']}</td><td>{item['risk_level']}</td></tr>"
        for item in summary.get("forecast", [])
    )
    recommendations = "\n".join(
        f"<li>{item}</li>" for item in summary.get("recommendations", [])
    )

    html = f"""<!doctype html>
<html lang=\"en\">
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>Recovery Daily Summary</title>
  <style>
    body {{ font-family: Helvetica, Arial, sans-serif; margin: 24px; color: #1a1a1a; }}
    table {{ border-collapse: collapse; width: 100%; margin-top: 16px; }}
    th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
    th {{ background: #f5f5f5; }}
  </style>
</head>
<body>
  <h1>Recovery Daily Summary</h1>
  <p>Latest date: {summary.get("latest_date")}</p>
  <p>Latest recovery: {summary.get("latest_recovery")}</p>
  <h2>Forecast</h2>
  <table>
    <thead><tr><th>Date</th><th>Predicted recovery</th><th>Valley risk</th><th>Risk level</th></tr></thead>
    <tbody>
      {forecast_rows}
    </tbody>
  </table>
  <h2>Recommendations</h2>
  <ul>
    {recommendations}
  </ul>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")
