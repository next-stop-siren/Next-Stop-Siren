#!/usr/bin/env python3
"""Export bounded Linux host CPU, memory and filesystem measurements."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path

INTERVAL = 300
SAMPLES = 13


def read_counter(proc: Path) -> dict:
    boot = (proc / "sys/kernel/random/boot_id").read_text().strip()
    with (proc / "stat").open() as file:
        label, *raw = file.readline().split()
    # Linux guest and guest_nice already count in user and nice.
    ticks = [int(value) for value in raw[:8]]
    if not boot or label != "cpu" or len(ticks) != 8 or min(ticks) < 0:
        raise ValueError("invalid CPU counters")
    return {"boot": boot, "ticks": ticks, "monotonic": int(time.monotonic())}


def cpu_usage(previous: dict | None, current: dict | None, adjacent: bool) -> dict:
    if current is None:
        return {"status": "failed", "percent": None, "interval_seconds": None}
    gap = {"status": "gap", "percent": None, "interval_seconds": None}
    if previous is None or not adjacent or previous["boot"] != current["boot"]:
        return gap
    elapsed = current["monotonic"] - previous["monotonic"]
    delta = [right - left for left, right in zip(previous["ticks"], current["ticks"], strict=True)]
    total = sum(delta)
    if not 270 <= elapsed <= 330 or min(delta) < 0 or total <= 0:
        return gap
    busy = total - delta[3] - delta[4]  # Exclude idle and iowait.
    return {"status": "ok", "percent": round(100 * busy / total, 2), "interval_seconds": elapsed}


def memory_usage(proc: Path) -> tuple[int, int]:
    values = {}
    with (proc / "meminfo").open() as file:
        for line in file:
            key, _, raw = line.partition(":")
            if key in {"MemTotal", "MemAvailable"}:
                amount, unit = raw.split()
                if unit != "kB":
                    raise ValueError("invalid memory units")
                values[key] = int(amount) * 1024
    total = values["MemTotal"]
    return total - values["MemAvailable"], total


def disk_usage(mount: Path) -> tuple[int, int]:
    usage = os.statvfs(mount)
    size = usage.f_frsize or usage.f_bsize
    return (usage.f_blocks - usage.f_bfree) * size, usage.f_blocks * size


def measured_bytes(read, path: Path) -> dict:
    try:
        used, total = read(path)
        if 0 <= used <= total and total > 0:
            return {"status": "ok", "used_bytes": used, "total_bytes": total}
    except (OSError, ValueError, KeyError):
        pass
    return {"status": "failed", "used_bytes": None, "total_bytes": None}


def read_state(path: Path) -> dict:
    try:
        with path.open("rb") as file:
            raw = file.read(64 * 1024 + 1)
        if len(raw) > 64 * 1024:
            raise ValueError("state too large")
        state = json.loads(raw)
        samples = state["samples"]
        counter = state["counter"]
        if not isinstance(samples, list) or not all(
            isinstance(row["sampled_at"], int) and {"cpu", "memory", "disk"} <= row.keys() for row in samples
        ):
            raise ValueError("invalid sample history")
        if counter is not None and (
            not isinstance(counter["boot"], str)
            or not isinstance(counter["monotonic"], int)
            or not isinstance(counter["ticks"], list)
            or len(counter["ticks"]) != 8
            or not all(isinstance(tick, int) and tick >= 0 for tick in counter["ticks"])
        ):
            raise ValueError("invalid CPU baseline")
        return state
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {"counter": None, "samples": []}


def collect(state: dict, now: int, proc: Path, mount: Path) -> dict:
    bucket = now // INTERVAL
    previous = state["samples"]
    if previous and previous[-1]["sampled_at"] > now:
        # Discard the future history and baseline after a backward wall-clock step.
        state = {"counter": None, "samples": []}
        previous = []
    if previous and previous[-1]["sampled_at"] // INTERVAL == bucket:
        return state
    try:
        counter = read_counter(proc)
    except (OSError, ValueError):
        counter = None
    adjacent = bool(previous and previous[-1]["sampled_at"] // INTERVAL == bucket - 1)
    latest = {
        "sampled_at": now,
        "cpu": cpu_usage(state["counter"], counter, adjacent),
        "memory": measured_bytes(memory_usage, proc),
        "disk": measured_bytes(disk_usage, mount),
    }
    samples = [row for row in previous if row["sampled_at"] // INTERVAL >= bucket - SAMPLES + 1]
    return {"counter": counter, "samples": [*samples[-(SAMPLES - 1) :], latest]}


def atomic_json(path: Path, data: dict, mode: int) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".host-metrics-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            os.fchmod(file.fileno(), mode)
            json.dump(data, file, separators=(",", ":"), allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--mount", type=Path, default=Path("/"))
    args = parser.parse_args()
    try:
        state = collect(read_state(args.state), int(time.time()), Path("/proc"), args.mount)
        atomic_json(args.state, state, 0o600)
        atomic_json(args.output, {"schema_version": 1, "samples": state["samples"]}, 0o640)
    except (OSError, ValueError):
        parser.exit(1, "operator host metrics export failed; check file freshness\n")


if __name__ == "__main__":
    main()
