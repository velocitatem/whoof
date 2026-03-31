# Whoof Recovery Service

Lean proactive recovery forecasting service with two runtimes:

- `whoof-api`: always-on FastAPI app for forecast/risk/driver reads
- `whoof-runner`: scheduled pipeline for ingest + feature assembly + prediction

Both runtimes read/write one SQLite database on a persistent volume.

## Local Commands

From the repository root:

```bash
make run.backend
make run.pipeline
make run.retrain
make run.google.auth
make run.whoop.auth
```

Or with Nx:

```bash
bun x nx run backend-fastapi:dev
bun x nx run backend-fastapi:daily
bun x nx run backend-fastapi:retrain
bun x nx run backend-fastapi:backfill
bun x nx run backend-fastapi:google-auth
bun x nx run backend-fastapi:whoop-auth
```

## API Endpoints

- `GET /health`
- `GET /today`
- `GET /forecast?days=7`
- `GET /drivers?date=YYYY-MM-DD`
- `POST /backfill`
- `POST /retrain`
- `POST /run`

## Core Environment Variables

### Storage and service

- `RECOVERY_DATA_DIR` (default: `data/recovery`)
- `RECOVERY_DB_URL` (optional, overrides SQLite default)
- `RECOVERY_FORECAST_DAYS` (default: `7`)
- `RECOVERY_TIMEZONE` (default: `UTC`)
- `RECOVERY_RETRAIN_EVERY_DAYS` (default: `7`)

### WHOOP

- `WHOOP_CLIENT_ID` or `CLIENT_ID`
- `WHOOP_CLIENT_SECRET` or `CLIENT_SECRET`
- `WHOOP_REFRESH_TOKEN`
- `WHOOP_REDIRECT_URI` (optional)

If your refresh token becomes invalid, bootstrap a new one:

```bash
uv run python -m app.jobs.whoop_bootstrap
uv run python -m app.jobs.whoop_bootstrap --code "<authorization-code>"
```

The bootstrap stores the token in `sync_state` under `whoop.refresh_token`.

### Google Calendar + Gmail (metadata only)

- `GOOGLE_AUTHORIZED_USER_JSON` or `GOOGLE_AUTHORIZED_USER_FILE`
- `GOOGLE_CALENDAR_ID` (default: `primary`)
- `GOOGLE_CALENDAR_SYNC_LOOKBACK_DAYS` (default: `120`)
- `GMAIL_SYNC_LOOKBACK_DAYS` (default: `30`)
- `GOOGLE_OAUTH_CLIENT_JSON` or `GOOGLE_OAUTH_CLIENT_FILE` (required once for bootstrap)

Bootstrap credentials once:

```bash
uv run python -m app.jobs.google_bootstrap
```

This writes authorized-user credentials to `GOOGLE_AUTHORIZED_USER_FILE` (default: `data/recovery/google/authorized_user.json`).

## Dokploy Two-App Setup (API-first)

Use Dokploy REST API for repeatable setup and ID resolution.

### 1) Load API key from `.env`

```bash
set -a
. ./.env
set +a
: "${DOKPLOY_API:?missing DOKPLOY_API}"
DOKPLOY_BASE_URL="${DOKPLOY_BASE_URL:-https://dev.alves.world}"
DOKPLOY_API_BASE="${DOKPLOY_BASE_URL%/}/api"
```

### 2) Discovery (resolve IDs before mutations)

```bash
curl -sS "$DOKPLOY_API_BASE/project.all" \
  -H "accept: application/json" \
  -H "x-api-key: $DOKPLOY_API"
```

Then resolve:

- `projectId`
- `environmentId` via `environment.byProjectId?projectId=...`

### 3) Create two applications

- `whoof-api` (Dockerfile: `docker/whoof-api.Dockerfile`)
- `whoof-runner` (Dockerfile: `docker/whoof-runner.Dockerfile`)

Use `application.create`, then configure source/build strategy with the provider endpoint your Dokploy instance uses (`application.saveDockerProvider` or git provider endpoint).

### 4) Save app environments

Use `application.saveEnvironment` for each app with newline-delimited dotenv values.

Both apps must point to the same data mount path (for example `/data`) so they share `recovery.db`.

### 5) Domain policy

- Keep `dev.alves.world` for the Dokploy panel.
- Assign API app a sibling host such as `api.alves.world`.
- Validate with `domain.validateDomain` then attach via `domain.create`.

### 6) Deploy

- First rollout: `application.deploy`
- Later rollouts: `application.redeploy`

Check status with `deployment.all?applicationId=...`.

### 7) Scheduler

Set the `whoof-runner` schedule to run once daily (or every two days) and execute:

```bash
python -m app.jobs.daily_run
```
