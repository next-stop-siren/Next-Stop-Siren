"""Clean only generated caches in owned source roots; never follow links or environments."""

import os
from pathlib import Path
from shutil import rmtree

CACHE_NAMES = {"__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
EXCLUDED = {
    ".git",
    ".cache",
    ".venv",
    "venv",
    "env",
    "envs",
    ".tox",
    ".nox",
    "node_modules",
    "site-packages",
    "dist-packages",
    "vendor",
    "third_party",
    "__pypackages__",
}


def clean_source(root: Path) -> None:
    if root.is_symlink() or root.is_junction() or not root.is_dir() or (root / "pyvenv.cfg").exists():
        return
    for directory, names, _files in os.walk(root, followlinks=False):
        parent = Path(directory)
        retained = []
        for name in names:
            child = parent / name
            if child.is_symlink() or child.is_junction() or name in EXCLUDED or (child / "pyvenv.cfg").exists():
                continue
            if name in CACHE_NAMES:
                rmtree(child)
            else:
                retained.append(name)
        names[:] = retained


def clean(backend: Path) -> None:
    for relative in ("app", "tests", "scripts"):
        clean_source(backend / relative)
    clean_source(backend.parent / "scripts")
    for parent in (backend, backend.parent):
        for name in CACHE_NAMES - {"__pycache__"}:
            cache = parent / name
            if (
                not cache.is_symlink()
                and not cache.is_junction()
                and cache.is_dir()
                and not (cache / "pyvenv.cfg").exists()
            ):
                rmtree(cache)


if __name__ == "__main__":
    clean(Path(__file__).resolve().parents[1])
