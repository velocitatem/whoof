from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol

import requests
from sqlalchemy.orm import Session

from alveslib.db.repository import get_sync_state, set_sync_state, upsert_loop_snapshots
from alveslib.providers.base import Provider
from alveslib.time import parse_datetime, to_iso_z, utc_now
from alveslib.types import FeatureColumn, IngestResult


class WhoopSettings(Protocol):
    whoop_token_url: str
    whoop_api_base: str
    whoop_endpoints: tuple[str, ...]
    whoop_since_param: str
    whoop_next_param: str
    whoop_limit_param: str
    whoop_page_limit: int
    whoop_lookback_hours: int
    whoop_request_timeout: int
    whoop_rate_limit_sleep: float


ENDPOINT_ALIASES = {
    "recovery": "v2/recovery",
    "sleep": "v2/activity/sleep",
    "workout": "v2/activity/workout",
    "cycle": "v2/cycle",
    "cycles": "v2/cycle",
    "profile": "v2/user/profile/basic",
    "body_measurement": "v2/user/measurement/body",
}


def run_whoop_ingest(session: Session, settings: WhoopSettings) -> list[IngestResult]:
    results: list[IngestResult] = []

    persisted_refresh = get_sync_state(session, "whoop.refresh_token")
    try:
        access_token, used_refresh, rotated_refresh = _refresh_access_token(
            settings,
            refresh_token_override=persisted_refresh,
        )
    except RuntimeError as exc:
        dump_results = _import_whoop_dump(session, settings)
        if dump_results:
            return [
                IngestResult(
                    source="whoop",
                    status="warning",
                    message=f"{exc} | Used local WHOOP dump fallback.",
                ),
                *dump_results,
            ]
        return [
            IngestResult(
                source="whoop",
                status="skipped",
                message=str(exc),
            )
        ]

    if used_refresh and used_refresh != persisted_refresh:
        set_sync_state(session, "whoop.refresh_token", used_refresh)

    if rotated_refresh and rotated_refresh != used_refresh:
        set_sync_state(session, "whoop.refresh_token", rotated_refresh)
        results.append(
            IngestResult(
                source="whoop",
                status="warning",
                message="WHOOP refresh token rotated and was persisted to sync_state.",
            )
        )

    for endpoint in settings.whoop_endpoints:
        state_key = f"whoop.{endpoint}.last_success_at"
        previous = get_sync_state(session, state_key)

        if previous:
            previous_time = parse_datetime(previous)
            if previous_time is not None:
                since = previous_time - timedelta(hours=settings.whoop_lookback_hours)
            else:
                since = utc_now() - timedelta(days=30)
        else:
            since = utc_now() - timedelta(days=30)

        try:
            fetched = _fetch_endpoint(
                access_token=access_token,
                endpoint=endpoint,
                since_iso=to_iso_z(since),
                settings=settings,
            )
        except RuntimeError as exc:
            results.append(
                IngestResult(
                    source=f"whoop:{endpoint}",
                    status="error",
                    message=str(exc),
                )
            )
            continue

        rows = [_normalize_loop_row(endpoint, payload) for payload in fetched]
        upserted = upsert_loop_snapshots(session, rows)

        set_sync_state(session, state_key, to_iso_z(utc_now()))
        set_sync_state(session, f"whoop.{endpoint}.last_row_count", str(len(rows)))

        results.append(
            IngestResult(
                source=f"whoop:{endpoint}",
                status="ok",
                fetched=len(rows),
                upserted=upserted,
            )
        )

    return results


def _import_whoop_dump(session: Session, settings: WhoopSettings) -> list[IngestResult]:
    dump_root = Path(os.getenv("WHOOP_DUMP_ROOT", "/data/whoop/raw"))
    if not dump_root.exists():
        return []

    results: list[IngestResult] = []
    for endpoint in settings.whoop_endpoints:
        endpoint_dir = dump_root / endpoint
        if not endpoint_dir.exists():
            continue

        payloads: list[dict[str, Any]] = []
        for dump_file in sorted(endpoint_dir.glob("*.jsonl")):
            for raw in dump_file.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict):
                    payloads.append(payload)

        if not payloads:
            continue

        rows = [_normalize_loop_row(endpoint, payload) for payload in payloads]
        upserted = upsert_loop_snapshots(session, rows)
        set_sync_state(session, f"whoop.{endpoint}.last_success_at", to_iso_z(utc_now()))
        set_sync_state(session, f"whoop.{endpoint}.last_row_count", str(len(rows)))
        results.append(
            IngestResult(
                source=f"whoop:{endpoint}:dump",
                status="ok",
                fetched=len(rows),
                upserted=upserted,
                message=f"Imported from {dump_root}",
            )
        )
    return results


def _env_value(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value.strip()
    return None


def _looks_like_placeholder(value: str | None) -> bool:
    if not value:
        return True
    normalized = value.strip().lower()
    return normalized in {"...", "changeme", "replace_me"} or normalized.startswith(
        "your_"
    )


def _refresh_access_token(
    settings: WhoopSettings,
    *,
    refresh_token_override: str | None = None,
) -> tuple[str, str, str | None]:
    client_id = _env_value("WHOOP_CLIENT_ID", "CLIENT_ID")
    client_secret = _env_value("WHOOP_CLIENT_SECRET", "CLIENT_SECRET")
    refresh_token = refresh_token_override or _env_value("WHOOP_REFRESH_TOKEN")
    redirect_uri = _env_value("WHOOP_REDIRECT_URI", "REDIRECT_URI")
    if not redirect_uri:
        redirect_uri = "http://localhost:9080/callback"

    missing = [
        name
        for name, value in (
            ("CLIENT_ID", client_id),
            ("CLIENT_SECRET", client_secret),
            ("WHOOP_REFRESH_TOKEN", refresh_token),
        )
        if _looks_like_placeholder(value)
    ]
    if missing:
        raise RuntimeError(f"Missing WHOOP credentials: {', '.join(missing)}")

    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
    }

    response = requests.post(
        settings.whoop_token_url,
        data=payload,
        timeout=settings.whoop_request_timeout,
    )
    if response.status_code >= 400:
        raise RuntimeError(
            f"WHOOP token refresh failed ({response.status_code}): {response.text}"
        )

    body = response.json()
    return body["access_token"], refresh_token or "", body.get("refresh_token")


def _resolve_endpoint_path(endpoint: str) -> str:
    endpoint = endpoint.strip().lstrip("/")
    if endpoint.startswith("v1/") or endpoint.startswith("v2/"):
        return endpoint
    return ENDPOINT_ALIASES.get(endpoint, endpoint)


def _request_with_retry(
    *,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None,
    timeout: int,
) -> requests.Response:
    backoff = 5
    for attempt in range(6):
        response = requests.get(url, headers=headers, params=params, timeout=timeout)
        if response.status_code not in (429, 500, 502, 503, 504):
            return response

        if attempt == 5:
            return response

        retry_after = response.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            sleep_for = max(int(retry_after), 1)
        else:
            sleep_for = backoff
            backoff = min(backoff * 2, 60)
        time.sleep(sleep_for)

    raise RuntimeError("WHOOP retry loop exited unexpectedly")


def _extract_records(body: Any, endpoint: str) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return [row for row in body if isinstance(row, dict)]

    if not isinstance(body, dict):
        return []

    keys = ["records", "items", "data", endpoint, endpoint.rstrip("s")]
    for key in keys:
        value = body.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]

    if all(not isinstance(value, (dict, list)) for value in body.values()):
        return [body]

    return []


def _extract_next_token(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    for key in ("nextToken", "next_token", "next", "cursor", "nextCursor"):
        value = body.get(key)
        if value:
            return str(value)
    paging = body.get("paging")
    if isinstance(paging, dict):
        for key in ("next", "nextToken", "cursor"):
            value = paging.get(key)
            if value:
                return str(value)
    return None


def _fetch_endpoint(
    *,
    access_token: str,
    endpoint: str,
    since_iso: str,
    settings: WhoopSettings,
) -> list[dict[str, Any]]:
    endpoint_path = _resolve_endpoint_path(endpoint)
    url = f"{settings.whoop_api_base.rstrip('/')}/{endpoint_path}"
    headers = {"Authorization": f"Bearer {access_token}"}

    params: dict[str, Any] | None = {
        settings.whoop_limit_param: settings.whoop_page_limit,
        settings.whoop_since_param: since_iso,
    }

    all_records: list[dict[str, Any]] = []
    while True:
        response = _request_with_retry(
            url=url,
            headers=headers,
            params=params,
            timeout=settings.whoop_request_timeout,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"WHOOP fetch failed for {endpoint} ({response.status_code}): {response.text}"
            )

        body = response.json()
        all_records.extend(_extract_records(body, endpoint=endpoint))

        next_url = response.links.get("next", {}).get("url") if response.links else None
        next_token = _extract_next_token(body)

        if next_url:
            url = next_url
            params = None
        elif next_token:
            params = {
                settings.whoop_limit_param: settings.whoop_page_limit,
                settings.whoop_next_param: next_token,
            }
        else:
            break

        time.sleep(settings.whoop_rate_limit_sleep)

    return all_records


def _normalize_loop_row(endpoint: str, payload: dict[str, Any]) -> dict[str, object]:
    source_id = _source_id_for_payload(endpoint, payload)
    observed_at = _observed_at(payload)
    payload_json = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return {
        "endpoint": endpoint,
        "source_id": source_id,
        "observed_at": observed_at,
        "payload_json": payload_json,
        "ingested_at": utc_now(),
    }


def _source_id_for_payload(endpoint: str, payload: dict[str, Any]) -> str:
    candidates: list[str | int | None]
    if endpoint == "recovery":
        candidates = [payload.get("cycle_id"), payload.get("sleep_id")]
    elif endpoint == "sleep":
        candidates = [payload.get("id"), payload.get("cycle_id")]
    elif endpoint == "workout":
        candidates = [payload.get("id"), payload.get("v1_id")]
    else:
        candidates = [payload.get("id"), payload.get("cycle_id")]

    for candidate in candidates:
        if candidate is not None and str(candidate).strip():
            return str(candidate)

    digest = hashlib.sha1(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return digest


def _observed_at(payload: dict[str, Any]):
    for key in ("created_at", "updated_at", "start", "end"):
        value = payload.get(key)
        parsed = parse_datetime(value if isinstance(value, str) else None)
        if parsed is not None:
            return parsed
    return utc_now()


class WhoopProvider(Provider):
    name = "whoop"

    def authenticate(self, settings: Any) -> bool:
        return not _looks_like_placeholder(_env_value("WHOOP_REFRESH_TOKEN"))

    def fetch(
        self, session: Session, settings: Any, since: date | None = None
    ) -> list[IngestResult]:
        return run_whoop_ingest(session, settings)

    def featurize(
        self, session: Session, date_range: tuple[date, date], settings: Any
    ) -> dict[date, dict[str, float]]:
        return {}

    def feature_columns(self) -> list[FeatureColumn]:
        return [
            FeatureColumn("recovery_score", "float", "WHOOP recovery score"),
            FeatureColumn("hrv_rmssd", "float", "HRV RMSSD"),
            FeatureColumn("resting_hr", "float", "Resting heart rate"),
            FeatureColumn("workout_strain_sum", "float", "Daily strain sum"),
            FeatureColumn("load_3d_avg", "float", "3-day load proxy"),
            FeatureColumn("recovery_7d_slope", "float", "7-day recovery slope"),
        ]
