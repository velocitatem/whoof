from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests


DOTENV_PATH = os.getenv("WHOOP_DOTENV_PATH", ".env")


def load_dotenv_file(path: str = ".env") -> None:
    env_path = Path(path)
    if not env_path.exists():
        return

    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        if line.startswith("export "):
            line = line[len("export ") :].strip()

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()

        if not key or not key.replace("_", "").isalnum():
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()

        os.environ[key] = value


load_dotenv_file(DOTENV_PATH)


TOKEN_URL = os.getenv(
    "WHOOP_TOKEN_URL", "https://api.prod.whoop.com/oauth/oauth2/token"
)
API_BASE = os.getenv("WHOOP_API_BASE", "https://api.prod.whoop.com/developer")

ENDPOINTS = [
    endpoint.strip()
    for endpoint in os.getenv("WHOOP_ENDPOINTS", "recovery,sleep,workout").split(",")
    if endpoint.strip()
]

SINCE_PARAM = os.getenv("WHOOP_SINCE_PARAM", "start")
NEXT_PARAM = os.getenv("WHOOP_NEXT_PARAM", "nextToken")
LIMIT_PARAM = os.getenv("WHOOP_LIMIT_PARAM", "limit")

PAGE_LIMIT = int(os.getenv("WHOOP_PAGE_LIMIT", "25"))
LOOKBACK_HOURS = int(os.getenv("WHOOP_LOOKBACK_HOURS", "48"))
REQUEST_TIMEOUT = int(os.getenv("WHOOP_REQUEST_TIMEOUT", "30"))
RATE_LIMIT_SLEEP = float(os.getenv("WHOOP_RATE_LIMIT_SLEEP", "0.7"))

STATE_PATH = Path(os.getenv("WHOOP_STATE_PATH", "data/whoop/state.json"))
OUTPUT_DIR = Path(os.getenv("WHOOP_OUTPUT_DIR", "data/whoop/raw"))

ENDPOINT_ALIASES = {
    "recovery": "v2/recovery",
    "sleep": "v2/activity/sleep",
    "workout": "v2/activity/workout",
    "cycle": "v2/cycle",
    "cycles": "v2/cycle",
    "profile": "v2/user/profile/basic",
    "body_measurement": "v2/user/measurement/body",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    return (
        dt.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def read_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def write_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def env_value(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value.strip()
    return None


def looks_like_placeholder(value: str | None) -> bool:
    if not value:
        return True
    normalized = value.strip().lower()
    return normalized in {"...", "changeme", "replace_me"} or normalized.startswith(
        "your_"
    )


def update_dotenv_value(key: str, value: str, path: str = DOTENV_PATH) -> None:
    env_path = Path(path)
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    out: list[str] = []
    updated = False
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            out.append(line)
            continue

        head = stripped
        if head.startswith("export "):
            head = head[len("export ") :].strip()

        existing_key = head.split("=", 1)[0].strip()
        if existing_key == key:
            out.append(f"{key}={value}")
            updated = True
        else:
            out.append(line)

    if not updated:
        out.append(f"{key}={value}")

    env_path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def resolve_endpoint_path(endpoint: str) -> str:
    endpoint = endpoint.strip().lstrip("/")
    if endpoint.startswith("v1/") or endpoint.startswith("v2/"):
        return endpoint
    return ENDPOINT_ALIASES.get(endpoint, endpoint)


def refresh_access_token() -> tuple[str, str | None, str]:
    client_id = env_value("WHOOP_CLIENT_ID", "CLIENT_ID")
    client_secret = env_value("WHOOP_CLIENT_SECRET", "CLIENT_SECRET")
    refresh_token = env_value("WHOOP_REFRESH_TOKEN")
    redirect_uri = (
        env_value("WHOOP_REDIRECT_URI", "REDIRECT_URI")
        or "http://localhost:9080/callback"
    )

    missing = [
        name
        for name, value in (
            ("CLIENT_ID", client_id),
            ("CLIENT_SECRET", client_secret),
            ("WHOOP_REFRESH_TOKEN", refresh_token),
        )
        if looks_like_placeholder(value)
    ]

    if missing:
        raise RuntimeError(
            f"Missing required environment variables: {', '.join(missing)}"
        )

    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
    }

    response = requests.post(TOKEN_URL, data=payload, timeout=REQUEST_TIMEOUT)
    if response.status_code >= 400:
        raise RuntimeError(
            f"Token refresh failed ({response.status_code}): {response.text}"
        )

    body = response.json()
    return body["access_token"], body.get("refresh_token"), refresh_token


def extract_records(body: Any, endpoint: str) -> list[dict[str, Any]]:
    if isinstance(body, list):
        return [row for row in body if isinstance(row, dict)]

    if not isinstance(body, dict):
        return []

    keys = [
        "records",
        "items",
        "data",
        endpoint,
        endpoint.rstrip("s"),
    ]
    for key in keys:
        value = body.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]

    if all(not isinstance(value, (list, dict)) for value in body.values()):
        return [body]

    return []


def extract_next_token(body: Any) -> str | None:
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


def request_with_retry(
    url: str, headers: dict[str, str], params: dict[str, Any] | None
) -> requests.Response:
    backoff = 5
    for attempt in range(6):
        response = requests.get(
            url, headers=headers, params=params, timeout=REQUEST_TIMEOUT
        )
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

    raise RuntimeError("Unexpected retry loop exit")


def fetch_endpoint(
    access_token: str, endpoint: str, since_iso: str
) -> list[dict[str, Any]]:
    endpoint_path = resolve_endpoint_path(endpoint)
    url = f"{API_BASE.rstrip('/')}/{endpoint_path}"
    headers = {"Authorization": f"Bearer {access_token}"}

    params: dict[str, Any] | None = {
        LIMIT_PARAM: PAGE_LIMIT,
        SINCE_PARAM: since_iso,
    }

    all_records: list[dict[str, Any]] = []

    while True:
        response = request_with_retry(url, headers=headers, params=params)
        if response.status_code >= 400:
            raise RuntimeError(
                f"Fetch failed for {endpoint} ({response.status_code}): {response.text}"
            )

        body = response.json()
        all_records.extend(extract_records(body, endpoint=endpoint))

        next_url = response.links.get("next", {}).get("url") if response.links else None
        next_token = extract_next_token(body)

        if next_url:
            url = next_url
            params = None
        elif next_token:
            params = {LIMIT_PARAM: PAGE_LIMIT, NEXT_PARAM: next_token}
        else:
            break

        time.sleep(RATE_LIMIT_SLEEP)

    return all_records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in records:
            handle.write(json.dumps(row, separators=(",", ":")) + "\n")


def run() -> None:
    state = read_state()
    run_started = utc_now()
    run_day = run_started.strftime("%Y-%m-%d")

    access_token, rotated_refresh, used_refresh = refresh_access_token()
    if rotated_refresh and rotated_refresh != used_refresh:
        update_dotenv_value("WHOOP_REFRESH_TOKEN", rotated_refresh)
        print("Token refresh succeeded.")
        print("Updated WHOOP_REFRESH_TOKEN in .env from rotated token.")

    for endpoint in ENDPOINTS:
        previous = state.get(endpoint, {})
        previous_time = previous.get("last_success_at")

        if previous_time:
            since = parse_iso(previous_time) - timedelta(hours=LOOKBACK_HOURS)
        else:
            since = run_started - timedelta(days=30)

        records = fetch_endpoint(
            access_token, endpoint=endpoint, since_iso=to_iso(since)
        )

        out_path = OUTPUT_DIR / endpoint / f"dt={run_day}.jsonl"
        write_jsonl(out_path, records)

        state[endpoint] = {
            "last_success_at": to_iso(utc_now()),
            "last_row_count": len(records),
            "output_path": str(out_path),
        }

        print(f"{endpoint}: wrote {len(records)} records -> {out_path}")

    write_state(state)
    print(f"State updated -> {STATE_PATH}")


if __name__ == "__main__":
    run()
