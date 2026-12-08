"""Read the atomically published, bounded host-only metrics projection."""

import json
import os
import stat
import time
from typing import Any

from pydantic import ValidationError

from app.schemas.operator import HostFeed, HostMetrics

MAX_BYTES = 16384
MAX_SAMPLES = 13
BUCKET_SECONDS = 300
STALE_SECONDS = 600


def _bytes_metric(value: Any) -> bool:
    if not isinstance(value, dict) or set(value) != {"status", "used_bytes", "total_bytes"}:
        return False
    used, total = value["used_bytes"], value["total_bytes"]
    if value["status"] == "ok":
        return type(used) is int and type(total) is int and 0 <= used <= total < 2**63 and total > 0
    return value["status"] == "failed" and used is None and total is None


def _cpu(value: Any) -> bool:
    if not isinstance(value, dict) or set(value) != {"status", "percent", "interval_seconds"}:
        return False
    percent, interval = value["percent"], value["interval_seconds"]
    if value["status"] == "ok":
        return type(percent) in (int, float) and 0 <= percent <= 100 and type(interval) is int and 1 <= interval <= 600
    return value["status"] in ("gap", "failed") and percent is None and interval is None


def _validate(value: Any, now: int) -> HostMetrics:
    if (
        not isinstance(value, dict)
        or set(value) != {"schema_version", "samples"}
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or not isinstance(value["samples"], list)
        or len(value["samples"]) > MAX_SAMPLES
    ):
        raise ValueError("invalid host metrics schema")
    previous_bin = 0
    for sample in value["samples"]:
        if not isinstance(sample, dict) or set(sample) != {"sampled_at", "cpu", "memory", "disk"}:
            raise ValueError("invalid host sample")
        at = sample["sampled_at"]
        if (
            type(at) is not int
            or not 0 < at <= now + 60
            or at // BUCKET_SECONDS <= previous_bin
            or not _cpu(sample["cpu"])
            or not _bytes_metric(sample["memory"])
            or not _bytes_metric(sample["disk"])
        ):
            raise ValueError("invalid host measurement")
        previous_bin = at // BUCKET_SECONDS
    return HostMetrics.model_validate(value)


def read_host_metrics(path: str | None, *, now: int | None = None) -> HostFeed:
    if not path:
        return HostFeed(status="missing")
    checked_at = int(time.time()) if now is None else now
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_size > MAX_BYTES
                or info.st_mode & 0o022
                or info.st_uid not in (0, os.geteuid())
            ):
                raise ValueError("unsafe host metrics file")
            raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("large host metrics file")
        data = _validate(json.loads(raw), checked_at)
    except FileNotFoundError:
        return HostFeed(status="missing")
    except (OSError, ValueError, TypeError, RecursionError, ValidationError):
        return HostFeed(status="invalid")
    if not data.samples or checked_at - data.samples[-1].sampled_at > STALE_SECONDS:
        return HostFeed(status="stale", data=data)
    return HostFeed(status="fresh", data=data)
