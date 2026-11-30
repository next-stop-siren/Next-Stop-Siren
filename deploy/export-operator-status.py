#!/usr/bin/env python3
"""Host-only fixed-unit journal export. Never probes, sends alerts or reads secrets."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import selectors
import subprocess
import tempfile
import time


def load_projection():
    installed = Path(__file__).with_name("nss_operator_status.py")
    source = (
        installed if installed.is_file() else Path(__file__).resolve().parents[1] / "backend/app/operator_status.py"
    )
    spec = importlib.util.spec_from_file_location("nss_operator_projection", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def journal_bytes() -> bytes:
    """Bound memory/time even when journalctl misbehaves. No caller-supplied unit."""
    args = [
        "/usr/bin/journalctl",
        "--unit=nss-ready-alert76.service",
        "--since=-7days",
        "--lines=2000",
        "--output=json",
        "--output-fields=MESSAGE,__REALTIME_TIMESTAMP",
        "--no-pager",
    ]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        assert process.stdout is not None
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                chunks = bytearray()
                deadline = time.monotonic() + 10
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise ValueError("journal timeout")
                    part = os.read(process.stdout.fileno(), 65536)
                    if not part:
                        break
                    chunks.extend(part)
                    if len(chunks) > 2_097_152:
                        raise ValueError("journal size limit")
                if process.wait(timeout=max(0.01, deadline - time.monotonic())) != 0:
                    raise ValueError("journal unavailable")
                return bytes(chunks)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def atomic_export(destination: Path, data: dict) -> None:
    """Bind the directory, so atomic replacement is visible inside the container."""
    descriptor, temporary = tempfile.mkstemp(prefix=".status-", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(data, output, separators=(",", ":"))
            output.write("\n")
            output.flush()
            os.fchmod(output.fileno(), 0o640)
            # The reviewed host service uses root:10001; retain that group on replacement.
            if os.geteuid() == 0:
                os.fchown(output.fileno(), 0, 10001)
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        directory = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    projection = load_projection()
    try:
        data = projection.project_journal(journal_bytes(), now=int(time.time()))
        projection.validate_feed(data, now=int(time.time()))
        atomic_export(options.output, data)
    except (OSError, ValueError, subprocess.SubprocessError):
        # Read/projection failures leave the previous export untouched. Never claim fresh success.
        parser.exit(1, "operator export failed; check export freshness\n")


if __name__ == "__main__":
    main()
