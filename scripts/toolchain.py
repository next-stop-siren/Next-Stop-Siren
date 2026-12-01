"""Read pinned versions from the bootstrap manifest, without third-party packages."""

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def versions(root=ROOT):
    result = {}
    with (root / "scripts/host-tools.manifest").open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="|"):
            tool, version = row["tool"], row["version"]
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
                raise ValueError(f"Invalid pinned version for {tool}")
            if tool in result and result[tool] != version:
                raise ValueError(f"Conflicting pinned versions for {tool}")
            result[tool] = version
    if set(result) != {"node", "npm", "python", "uv"}:
        raise ValueError("Manifest must pin node, bundled npm, python and uv")
    return result
