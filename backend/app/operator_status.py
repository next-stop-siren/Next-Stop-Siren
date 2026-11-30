"""Bounded, public-field-only projection of the EC2 readiness monitor journal.

This module deliberately uses only the standard library so the host exporter can
install it without installing the application or reading monitor private state.
"""

import json
import os
import re
import stat
import time
from typing import Any

RETENTION_SECONDS = 7 * 86400
MAX_EVENTS = 100
MAX_BYTES = 131072
STALE_SECONDS = 600
RESULT = re.compile(r"(?:HTTP_[1-5][0-9]{2}|TIMEOUT|NETWORK_OR_TLS_ERROR)\Z")
FIELDS = {
    "schema_version",
    "generated_at",
    "observed_at",
    "probe_result",
    "consecutive_failures",
    "active_incident",
    "window_started_at",
    "events",
}


def timestamp(value: Any) -> bool:
    return type(value) is int and value > 0


def project_journal(raw: bytes, *, now: int) -> dict[str, Any]:
    """Read actual journalctl JSON MESSAGE envelopes; ignore all non-prod summaries.

    Transition times are observation times, not exact incident onset or delivery
    receipts. The first observation is a baseline, even if already in incident.
    """
    if len(raw) > 2_097_152:
        raise ValueError("journal too large")
    observations: dict[int, tuple[str, int, bool]] = {}
    lines = raw.splitlines()
    if len(lines) > 2000:
        raise ValueError("too many journal records")
    for line in lines:
        if len(line) > 16384:
            continue
        try:
            row = json.loads(line)
            value = json.loads(row["MESSAGE"])
            at = value["last"]["at"]
            result = value["last"]["result"]
            streak = value["consecutive_failures"]
            active = value["active_incident"]
            if (
                value.get("scope") != "prod"
                or not timestamp(at)
                or not now - RETENTION_SECONDS <= at <= now + 60
                or not isinstance(result, str)
                or RESULT.fullmatch(result) is None
                or type(streak) is not int
                or not 0 <= streak <= 3
                or type(active) is not bool
            ):
                continue
            observations[at] = (result, streak, active)
        except (ValueError, TypeError, KeyError, RecursionError):
            continue
    events: list[dict[str, Any]] = []
    previous = None
    for at, (_, _, active) in sorted(observations.items()):
        if previous is not None and active != previous:
            events.append({"at": at, "kind": "incident" if active else "recovery"})
        previous = active
    last = max(observations) if observations else None
    result, streak, active = observations[last] if last is not None else (None, None, None)
    return {
        "schema_version": 1,
        "generated_at": now,
        "observed_at": last,
        "probe_result": result,
        "consecutive_failures": streak,
        "active_incident": active,
        "window_started_at": min(observations) if observations else None,
        "events": events[-MAX_EVENTS:],
    }


def validate_feed(value: Any, *, now: int) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or set(value) != FIELDS
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
    ):
        raise ValueError("invalid schema")
    generated = value["generated_at"]
    if not timestamp(generated) or generated > now + 60:
        raise ValueError("invalid generation time")
    events = value["events"]
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise ValueError("invalid events")
    observed = value["observed_at"]
    if observed is None:
        if (
            any(
                value[key] is not None
                for key in ("probe_result", "consecutive_failures", "active_incident", "window_started_at")
            )
            or events
        ):
            raise ValueError("invalid empty feed")
        return value
    start = value["window_started_at"]
    if (
        not timestamp(start)
        or not timestamp(observed)
        or not generated - RETENTION_SECONDS <= start <= observed <= generated + 60
    ):
        raise ValueError("invalid observation time")
    result, streak = value["probe_result"], value["consecutive_failures"]
    if (
        not isinstance(result, str)
        or RESULT.fullmatch(result) is None
        or type(streak) is not int
        or not 0 <= streak <= 3
        or type(value["active_incident"]) is not bool
    ):
        raise ValueError("invalid observation")
    previous = 0
    for event in events:
        if not isinstance(event, dict) or set(event) != {"at", "kind"} or event["kind"] not in ("incident", "recovery"):
            raise ValueError("invalid event")
        at = event["at"]
        if not timestamp(at) or not start <= at <= observed or at <= previous:
            raise ValueError("invalid event time")
        previous = at
    return value


def read_feed(path: str | None, *, now: int | None = None) -> dict[str, Any]:
    """Never return raw file bytes, filesystem errors or unrecognized fields."""
    now = int(time.time()) if now is None else now
    if not path:
        return {"status": "missing", "data": None}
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
                raise ValueError("unsafe file")
            raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("large file")
        value = validate_feed(json.loads(raw), now=now)
    except FileNotFoundError:
        return {"status": "missing", "data": None}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return {"status": "invalid", "data": None}
    status = "empty" if value["observed_at"] is None else "fresh"
    if now - value["generated_at"] > STALE_SECONDS or (
        value["observed_at"] is not None and now - value["observed_at"] > STALE_SECONDS
    ):
        status = "stale"
    return {"status": status, "data": value}


def operator_allowed(user_id: int, configured: str | None) -> bool:
    """Fail closed for an absent, oversized or partially malformed ID allowlist."""
    if not configured or len(configured) > 2200:
        return False
    members = configured.split(",")
    if len(members) > 100 or any(re.fullmatch(r"[1-9][0-9]{0,18}", member) is None for member in members):
        return False
    ids = {int(member) for member in members}
    return all(member <= 9223372036854775807 for member in ids) and user_id in ids
