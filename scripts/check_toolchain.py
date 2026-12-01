"""Check declarative consumers that must retain literal pins (no installation/network)."""

import json
from pathlib import Path
import re
from toolchain import ROOT, versions


def check(root: Path = ROOT):
    pinned = versions(root)
    expected = {
        ".node-version": pinned["node"],
        ".python-version": pinned["python"],
    }
    for name, wanted in expected.items():
        if (root / name).read_text().strip() != wanted:
            raise ValueError(f"{name} differs from host-tools.manifest")
    for name in ("frontend/package.json", "frontend/package-lock.json"):
        data = json.loads((root / name).read_text())
        engines = data["engines"] if "engines" in data else data["packages"][""]["engines"]
        if engines != {"node": pinned["node"], "npm": pinned["npm"]}:
            raise ValueError(f"{name} engines differ from host-tools.manifest")
    pyproject = (root / "backend/pyproject.toml").read_text()
    if f'requires-python = "=={pinned["python"]}"' not in pyproject:
        raise ValueError("backend Python constraint differs from manifest")
    for name, needles in {
        "deploy/backend.Dockerfile": [f"uv:{pinned['uv']} AS uv", f"python:{pinned['python']}-slim"],
        "deploy/frontend.Dockerfile": [f"node:{pinned['node']}-bookworm", f"v{pinned['node']}", pinned["npm"]],
    }.items():
        if not all(n in (root / name).read_text() for n in needles):
            raise ValueError(f"{name} differs from host-tools.manifest")
    for name in (
        "local.sh",
        "local.ps1",
        "windows-check.ps1",
        "bootstrap.sh",
        "bootstrap.ps1",
        "scripts/local.py",
        "scripts/frontend.mjs",
        ".github/workflows/ci.yml",
    ):
        if name != ".github/workflows/ci.yml" and re.search(
            r"(?<![\d.])v?\d+\.\d+\.\d+(?![\d.])", (root / name).read_text()
        ):
            raise ValueError(f"Hard-coded tool version in {name}")
    workflow = (root / ".github/workflows/ci.yml").read_text()
    for tool, key in (("node", "node-version"), ("python", "python-version"), ("uv", "version")):
        if f"{key}: ${{{{ steps.toolchain.outputs.{tool} }}}}" not in workflow:
            raise ValueError(f"CI must consume manifest output for {tool}")
    if "python scripts/check_toolchain.py" not in workflow or "scripts/host-tools.manifest" not in workflow:
        raise ValueError("CI must read and validate the manifest")
    return pinned


if __name__ == "__main__":
    print("Toolchain consistency passed:", check())
