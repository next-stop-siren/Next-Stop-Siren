"""Regression boundaries for tool ownership, cache cleanup and manifest consumers."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from check_toolchain import check
from toolchain import ROOT, versions

spec = importlib.util.spec_from_file_location("owned_cache_cleaner", ROOT / "backend/scripts/clean_cache.py")
cleaner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleaner)


class ToolBoundariesTest(unittest.TestCase):
    def link(self, path, target):
        try:
            path.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlink fixture unavailable on this host: {exc.__class__.__name__}")

    def test_cli_help_does_not_need_backend_tests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(ROOT / "scripts", root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            result = subprocess.run(
                [sys.executable, "-B", str(root / "scripts/local.py"), "--help"], capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("db-init-test", result.stdout)
            self.assertFalse((root / "backend/tests").exists())

    def test_nested_cache_cleanup_preserves_links_environments_and_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            backend = root / "backend"
            for cache in (
                "app/api/__pycache__",
                "app/services/deep/__pycache__",
                "tests/helpers/__pycache__",
                "scripts/__pycache__",
                ".mypy_cache",
                "app/.mypy_cache",
            ):
                (backend / cache).mkdir(parents=True)
                (backend / cache / "generated").write_text("cache")
            (root / "scripts/sub/__pycache__").mkdir(parents=True)
            source = backend / "app/api/keep.py"
            source.write_text("keep")
            outside = root / "outside"
            (outside / "__pycache__").mkdir(parents=True)
            (outside / "__pycache__/keep").write_text("external")
            self.link(backend / "app/link", outside)
            self.link(backend / "tests/__pycache__", outside / "__pycache__")
            for env in ("app/.venv", "tests/node_modules", "app/custom-environment", "app/vendor"):
                path = backend / env
                (path / "__pycache__").mkdir(parents=True)
                if env.endswith("custom-environment"):
                    (path / "pyvenv.cfg").write_text("home = synthetic")
            cleaner.clean(backend)
            self.assertEqual(source.read_text(), "keep")
            self.assertTrue((outside / "__pycache__/keep").exists())
            self.assertTrue((backend / "app/link").is_symlink())
            self.assertTrue((backend / "tests/__pycache__").is_symlink())
            for env in ("app/.venv", "tests/node_modules", "app/custom-environment", "app/vendor"):
                self.assertTrue((backend / env / "__pycache__").is_dir())
            self.assertFalse((backend / "app/api/__pycache__").exists())
            self.assertFalse((backend / "app/services/deep/__pycache__").exists())
            self.assertFalse((backend / "tests/helpers/__pycache__").exists())
            self.assertFalse((backend / "scripts/__pycache__").exists())
            self.assertFalse((backend / ".mypy_cache").exists())
            self.assertFalse((root / "scripts/sub/__pycache__").exists())

    def test_symlink_source_root_is_not_cleaned(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            outside = root / "external"
            (outside / "__pycache__").mkdir(parents=True)
            backend = root / "backend"
            backend.mkdir()
            self.link(backend / "app", outside)
            cleaner.clean(backend)
            self.assertTrue((outside / "__pycache__").is_dir())

    def test_manifest_and_declarative_consumers_agree_and_drift_is_rejected(self):
        check()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in (
                "scripts/host-tools.manifest",
                ".node-version",
                ".python-version",
                "frontend/package.json",
                "frontend/package-lock.json",
                "backend/pyproject.toml",
                "deploy/backend.Dockerfile",
                "deploy/frontend.Dockerfile",
                "local.sh",
                "local.ps1",
                "windows-check.ps1",
                "bootstrap.sh",
                "bootstrap.ps1",
                "scripts/local.py",
                "scripts/frontend.mjs",
                ".github/workflows/ci.yml",
            ):
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
            package = root / "frontend/package.json"
            data = json.loads(package.read_text())
            data["engines"]["npm"] = "0.0.1"
            package.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "engines"):
                check(root)

    def test_shell_paths_follow_manifest_and_conflicts_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            manifest = root / "scripts/host-tools.manifest"
            manifest.write_text("platform|tool|version|sha256|url\nall|python|9.8.7||\n")
            script = '. "$1"; b71_tool_path "$2" python darwin-arm64'
            result = subprocess.run(
                ["sh", "-c", script, "sh", str(ROOT / "scripts/toolchain.sh"), str(root)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.endswith("python-9.8.7-darwin-arm64/python/bin/python9.8"))
            with manifest.open("a") as stream:
                stream.write("other|python|1.2.3||\n")
            result = subprocess.run(
                ["sh", "-c", script, "sh", str(ROOT / "scripts/toolchain.sh"), str(root)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)

    def test_manifest_rejects_platform_version_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            path = root / "scripts/host-tools.manifest"
            path.write_text(
                (ROOT / "scripts/host-tools.manifest")
                .read_text()
                .replace("darwin-arm64|node|" + versions()["node"] + "|", "darwin-arm64|node|0.0.1|")
            )
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                versions(root)


if __name__ == "__main__":
    unittest.main()
