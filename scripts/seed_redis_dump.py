from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from celery import Celery
from redis import Redis


def _jsonl_paths(root: Path, endpoint: str) -> list[Path]:
    endpoint_dir = root / endpoint
    if not endpoint_dir.exists():
        return []
    return sorted(endpoint_dir.glob("*.jsonl"))


def _load_records(paths: list[Path]) -> list[str]:
    records: list[str] = []
    for path in paths:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line:
                records.append(line)
    return records


def _seed_endpoint(redis_client: Redis, endpoint: str, records: list[str], namespace: str) -> int:
    key = f"{namespace}:raw:{endpoint}"
    count_key = f"{key}:count"
    redis_client.delete(key, count_key)
    if records:
        redis_client.rpush(key, *records)
    redis_client.set(count_key, len(records))
    return len(records)


def _enqueue_summary_task(celery_app: Celery, endpoint: str, count: int) -> str:
    payload = f"Seeded {endpoint} with {count} records from WHOOP dump"
    result = celery_app.send_task("worker.worker.simple_task", args=[payload])
    return result.id


def run() -> None:
    parser = argparse.ArgumentParser(description="Seed Redis from WHOOP raw dump files")
    parser.add_argument(
        "--dump-root",
        default=os.getenv("WHOOF_DUMP_ROOT", "data/whoop/raw"),
        help="Path to WHOOP raw dump root directory",
    )
    parser.add_argument(
        "--namespace",
        default=os.getenv("REDIS_NAMESPACE", "whoof"),
        help="Redis key namespace prefix",
    )
    parser.add_argument(
        "--redis-url",
        default=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        help="Redis URL",
    )
    parser.add_argument(
        "--no-enqueue",
        action="store_true",
        help="Do not enqueue summary Celery tasks after seeding",
    )
    args = parser.parse_args()

    root = Path(args.dump_root)
    if not root.exists():
        raise RuntimeError(f"Dump root does not exist: {root}")

    redis_client = Redis.from_url(args.redis_url, decode_responses=True)
    redis_client.ping()

    celery_app = Celery("seed", broker=args.redis_url, backend=args.redis_url)
    endpoints = ("recovery", "sleep", "workout")

    summary: dict[str, object] = {
        "dump_root": str(root),
        "redis_url": args.redis_url,
        "namespace": args.namespace,
        "seeded": {},
        "task_ids": {},
    }

    for endpoint in endpoints:
        records = _load_records(_jsonl_paths(root, endpoint))
        count = _seed_endpoint(redis_client, endpoint, records, args.namespace)
        summary["seeded"][endpoint] = count
        if not args.no_enqueue:
            task_id = _enqueue_summary_task(celery_app, endpoint, count)
            summary["task_ids"][endpoint] = task_id

    redis_client.set(f"{args.namespace}:raw:last_seed_summary", json.dumps(summary, sort_keys=True))
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    run()
