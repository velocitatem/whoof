from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

import requests
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.repository import (
    active_model,
    explanations_for_prediction,
    get_sync_state,
    predictions_for_latest_batch,
    set_sync_state,
)
from app.db.session import get_db
from app.ingest.google_auth import load_google_credentials
from app.jobs.backfill import run_backfill
from app.jobs.daily_run import run_daily_pipeline
from app.jobs.retrain import run_retrain
from app.models import forecast_insights
from app.models.ml_pipeline import MODEL_NAME

router = APIRouter()
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
]
GOOGLE_OAUTH_STATE_KEY = "google.oauth_state"
WHOOP_OAUTH_STATE_KEY = "whoop.oauth_state"


class BackfillRequest(BaseModel):
    days: int = Field(default=120, ge=1, le=3650)
    forecast_days: int | None = Field(default=None, ge=1, le=30)


def _google_flow(*, state: str | None = None) -> Flow:
    client_json = os.getenv("GOOGLE_OAUTH_CLIENT_JSON")
    client_file = os.getenv("GOOGLE_OAUTH_CLIENT_FILE")
    if client_json:
        try:
            config = json.loads(client_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GOOGLE_OAUTH_CLIENT_JSON is not valid JSON") from exc
        flow = Flow.from_client_config(config, scopes=GOOGLE_SCOPES, state=state)
    elif client_file:
        path = Path(client_file)
        if not path.exists():
            raise RuntimeError(f"GOOGLE_OAUTH_CLIENT_FILE does not exist: {path}")
        flow = Flow.from_client_secrets_file(str(path), scopes=GOOGLE_SCOPES, state=state)
    else:
        raise RuntimeError(
            "Missing Google OAuth client config. Set GOOGLE_OAUTH_CLIENT_JSON or GOOGLE_OAUTH_CLIENT_FILE."
        )
    settings = get_settings()
    flow.redirect_uri = settings.google_oauth_redirect_uri
    parsed = urlparse(settings.google_oauth_redirect_uri)
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}:
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    return flow


def _default_return_to() -> str:
    settings = get_settings()
    return f"{settings.webapp_base_url.rstrip('/')}/dashboard"


def _safe_return_to(candidate: str | None) -> str:
    if not candidate:
        return _default_return_to()
    settings = get_settings()
    parsed = urlparse(candidate)
    allowed = urlparse(settings.webapp_base_url)
    if parsed.scheme in {"http", "https"} and parsed.netloc == allowed.netloc:
        return candidate
    return _default_return_to()


def _callback_redirect_url(*, status: str, message: str, return_to: str) -> str:
    suffix = f"google_status={quote(status)}&google_message={quote(message)}"
    separator = "&" if "?" in return_to else "?"
    return f"{return_to}{separator}{suffix}"


def _whoop_env_value(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value.strip()
    return None


def _whoop_redirect_uri(request: Request | None = None) -> str:
    if request is not None:
        base = str(request.base_url).rstrip("/")
        return f"{base}/auth/whoop/callback"
    return _whoop_env_value("WHOOP_OAUTH_REDIRECT_URI") or "http://localhost:9812/auth/whoop/callback"


def _whoop_authorize_url(*, state: str, redirect_uri: str) -> str:
    client_id = _whoop_env_value("WHOOP_CLIENT_ID", "CLIENT_ID")
    if not client_id:
        raise RuntimeError("Missing WHOOP client id")
    base_url = os.getenv(
        "WHOOP_AUTHORIZE_URL", "https://api.prod.whoop.com/oauth/oauth2/auth"
    )
    scope = os.getenv(
        "WHOOP_SCOPE",
        "offline read:recovery read:sleep read:workout read:cycles",
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
        }
    )
    return f"{base_url}?{query}"


def _whoop_callback_redirect_url(*, status: str, message: str, return_to: str) -> str:
    suffix = f"whoop_status={quote(status)}&whoop_message={quote(message)}"
    separator = "&" if "?" in return_to else "?"
    return f"{return_to}{separator}{suffix}"


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "healthy"}


@router.get("/auth/google/status")
def google_auth_status() -> dict[str, object]:
    settings = get_settings()
    credentials = load_google_credentials(settings, GOOGLE_SCOPES)
    return {
        "connected": bool(credentials),
        "authorized_user_file": settings.google_authorized_user_file,
        "scopes": list(credentials.scopes) if credentials and credentials.scopes else [],
    }


@router.get("/auth/whoop/status")
def whoop_auth_status(db: Session = Depends(get_db)) -> dict[str, object]:
    persisted = get_sync_state(db, "whoop.refresh_token")
    env_token = _whoop_env_value("WHOOP_REFRESH_TOKEN")
    connected = bool(persisted or env_token)
    source = "sync_state" if persisted else "env" if env_token else "none"
    return {"connected": connected, "source": source}


@router.get("/auth/google/connect")
def google_auth_connect(
    return_to: str | None = Query(default=None, description="Webapp URL after OAuth callback"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    safe_return_to = _safe_return_to(return_to)
    flow = _google_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        prompt="consent",
        include_granted_scopes="true",
    )
    code_verifier = getattr(flow, "code_verifier", None)
    set_sync_state(
        db,
        GOOGLE_OAUTH_STATE_KEY,
        json.dumps(
            {
                "state": state,
                "return_to": safe_return_to,
                "code_verifier": code_verifier,
            },
            sort_keys=True,
        ),
    )
    db.commit()
    return RedirectResponse(authorization_url, status_code=302)


@router.get("/auth/whoop/connect")
def whoop_auth_connect(
    request: Request,
    return_to: str | None = Query(default=None, description="Webapp URL after OAuth callback"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    safe_return_to = _safe_return_to(return_to)
    state = os.urandom(16).hex()
    redirect_uri = _whoop_redirect_uri(request)
    set_sync_state(
        db,
        WHOOP_OAUTH_STATE_KEY,
        json.dumps(
            {
                "state": state,
                "return_to": safe_return_to,
                "redirect_uri": redirect_uri,
            },
            sort_keys=True,
        ),
    )
    db.commit()
    try:
        authorization_url = _whoop_authorize_url(state=state, redirect_uri=redirect_uri)
    except Exception as exc:
        return RedirectResponse(
            _whoop_callback_redirect_url(
                status="error",
                message=f"WHOOP OAuth setup failed: {exc}",
                return_to=safe_return_to,
            ),
            status_code=302,
        )
    return RedirectResponse(authorization_url, status_code=302)


@router.get("/auth/google/callback")
def google_auth_callback(
    request: Request,
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    raw = get_sync_state(db, GOOGLE_OAUTH_STATE_KEY)
    payload = json.loads(raw) if raw else {}
    safe_return_to = _safe_return_to(payload.get("return_to"))
    expected_state = payload.get("state")
    redirect_uri = str(payload.get("redirect_uri") or _whoop_redirect_uri())
    code_verifier = payload.get("code_verifier")
    if error:
        return RedirectResponse(
            _callback_redirect_url(
                status="error", message=f"Google OAuth denied: {error}", return_to=safe_return_to
            ),
            status_code=302,
        )
    if not code or not state or state != expected_state:
        return RedirectResponse(
            _callback_redirect_url(
                status="error",
                message="Invalid OAuth state or missing authorization code.",
                return_to=safe_return_to,
            ),
            status_code=302,
        )

    try:
        flow = _google_flow(state=state)
        if code_verifier:
            flow.code_verifier = code_verifier
        flow.fetch_token(
            authorization_response=str(request.url),
            code_verifier=code_verifier,
        )
        credentials = flow.credentials
        output_path = Path(get_settings().google_authorized_user_file or "")
        if not output_path:
            raise RuntimeError("GOOGLE_AUTHORIZED_USER_FILE is required")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(credentials.to_json(), encoding="utf-8")
        set_sync_state(db, GOOGLE_OAUTH_STATE_KEY, "")
        db.commit()
    except Exception as exc:
        return RedirectResponse(
            _callback_redirect_url(
                status="error",
                message=f"Google OAuth failed: {exc}",
                return_to=safe_return_to,
            ),
            status_code=302,
        )

    return RedirectResponse(
        _callback_redirect_url(
            status="connected", message="Google account connected successfully.", return_to=safe_return_to
        ),
        status_code=302,
    )


@router.get("/auth/whoop/callback")
def whoop_auth_callback(
    state: str | None = Query(default=None),
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    raw = get_sync_state(db, WHOOP_OAUTH_STATE_KEY)
    payload = json.loads(raw) if raw else {}
    safe_return_to = _safe_return_to(payload.get("return_to"))
    expected_state = payload.get("state")

    if error:
        return RedirectResponse(
            _whoop_callback_redirect_url(
                status="error", message=f"WHOOP OAuth denied: {error}", return_to=safe_return_to
            ),
            status_code=302,
        )

    if not code or not state or state != expected_state:
        return RedirectResponse(
            _whoop_callback_redirect_url(
                status="error",
                message="Invalid WHOOP OAuth state or missing authorization code.",
                return_to=safe_return_to,
            ),
            status_code=302,
        )

    settings = get_settings()
    client_id = _whoop_env_value("WHOOP_CLIENT_ID", "CLIENT_ID")
    client_secret = _whoop_env_value("WHOOP_CLIENT_SECRET", "CLIENT_SECRET")
    if not client_id or not client_secret:
        return RedirectResponse(
            _whoop_callback_redirect_url(
                status="error",
                message="Missing WHOOP client credentials.",
                return_to=safe_return_to,
            ),
            status_code=302,
        )

    try:
        response = requests.post(
            settings.whoop_token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
            timeout=settings.whoop_request_timeout,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"WHOOP token exchange failed ({response.status_code}): {response.text}"
            )
        body = response.json()
        refresh_token = body.get("refresh_token")
        if not refresh_token:
            raise RuntimeError("WHOOP response missing refresh_token")
        set_sync_state(db, "whoop.refresh_token", refresh_token)
        set_sync_state(db, WHOOP_OAUTH_STATE_KEY, "")
        db.commit()
    except Exception as exc:
        return RedirectResponse(
            _whoop_callback_redirect_url(
                status="error",
                message=f"WHOOP OAuth failed: {exc}",
                return_to=safe_return_to,
            ),
            status_code=302,
        )

    return RedirectResponse(
        _whoop_callback_redirect_url(
            status="connected", message="WHOOP connected successfully.", return_to=safe_return_to
        ),
        status_code=302,
    )


@router.get("/ml/metrics")
def ml_metrics(db: Session = Depends(get_db)) -> dict[str, object]:
    row = active_model(db, MODEL_NAME)
    if row is None:
        return {
            "model_name": None,
            "model_version": None,
            "trained_at": None,
            "metrics": None,
            "last_trained_at": get_sync_state(db, "model.recovery.last_trained_at"),
        }
    metrics: dict[str, object] = {}
    if row.metrics_json:
        try:
            metrics = json.loads(row.metrics_json)
        except json.JSONDecodeError:
            metrics = {}
    return {
        "model_name": row.model_name,
        "model_version": row.model_version,
        "trained_at": row.trained_at.isoformat() if row.trained_at else None,
        "metrics": metrics,
        "last_trained_at": get_sync_state(db, "model.recovery.last_trained_at"),
    }


@router.get("/forecast")
def forecast(
    days: int = Query(default=14, ge=1, le=30),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    predictions = predictions_for_latest_batch(db, days)
    items = []
    for item in predictions:
        explanations = explanations_for_prediction(db, item.id)
        items.append(
            {
                "date": str(item.target_date),
                "horizon_days": item.horizon_days,
                "predicted_recovery": item.predicted_recovery,
                "valley_risk": item.valley_risk,
                "risk_level": item.risk_level,
                "trend_label": item.trend_label,
                "confidence_lower": item.confidence_lower,
                "confidence_upper": item.confidence_upper,
                "model_name": item.model_name,
                "model_version": item.model_version,
                "generated_at": item.generated_at.isoformat()
                if item.generated_at
                else None,
                "drivers": [
                    {
                        "rank": ex.rank,
                        "feature": ex.feature_name,
                        "contribution": ex.contribution,
                        "direction": ex.direction,
                        "rationale": ex.rationale,
                        "insight_text": ex.insight_text,
                    }
                    for ex in explanations
                ],
            }
        )
    return {
        "count": len(items),
        "model": MODEL_NAME,
        "items": items,
    }


@router.get("/insights")
def insights(
    days: int = Query(default=14, ge=1, le=30),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    settings = get_settings()
    return forecast_insights(session=db, settings=settings, days=days)


@router.post("/backfill")
def backfill(payload: BackfillRequest) -> dict[str, object]:
    return run_backfill(days=payload.days, forecast_days=payload.forecast_days)


@router.post("/retrain")
def retrain() -> dict[str, object]:
    return run_retrain()


@router.post("/run")
def run_pipeline(
    forecast_days: int | None = Query(default=None, ge=1, le=30),
    force_retrain: bool = Query(default=False),
) -> dict[str, object]:
    return run_daily_pipeline(forecast_days=forecast_days, force_retrain=force_retrain)
