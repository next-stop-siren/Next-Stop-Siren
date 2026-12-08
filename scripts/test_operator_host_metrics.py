import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "export-operator-host-metrics.py"
SPEC = importlib.util.spec_from_file_location("operator_host_export", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
EXPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXPORT)


class OperatorHostMetricsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.proc = self.path / "proc"
        (self.proc / "sys/kernel/random").mkdir(parents=True)
        self.boot = self.proc / "sys/kernel/random/boot_id"
        self.boot.write_text("fixture-boot", encoding="utf-8")
        (self.proc / "meminfo").write_text("MemTotal: 8192 kB\nMemAvailable: 4096 kB\n", encoding="utf-8")

    def sample(self, state, wall, monotonic, ticks):
        if ticks is not None:
            (self.proc / "stat").write_text(f"cpu {ticks}\ncpu0 9 9 9 9\n", encoding="utf-8")
        with mock.patch.object(EXPORT.time, "monotonic", return_value=monotonic):
            return EXPORT.collect(state, wall, self.proc, self.path)

    def test_use_five_minute_counter_delta_not_absolute_load(self):
        state = self.sample({"counter": None, "samples": []}, 600, 300, "100 0 50 850 0 0 0 0 20 0")
        self.assertEqual(state["samples"][-1]["cpu"]["status"], "gap")
        next_state = self.sample(state, 901, 601, "118 0 60 918 4 0 0 0 25 0")
        latest = next_state["samples"][-1]
        self.assertEqual(latest["cpu"], {"status": "ok", "percent": 28, "interval_seconds": 301})
        self.assertEqual(latest["memory"], {"status": "ok", "used_bytes": 4194304, "total_bytes": 8388608})
        self.assertEqual(latest["disk"]["status"], "ok")
        self.assertIs(next_state, self.sample(next_state, 920, 620, "125 0 62 990 4 0 0 0"))
        self.assertEqual(json.dumps(next_state["samples"]).count("fixture-boot"), 0)

    def test_missing_intervals_reboot_bad_counters_and_independent_failures(self):
        state = self.sample({"counter": None, "samples": []}, 600, 300, "100 0 0 100 0 0 0 0")
        state = self.sample(state, 1200, 900, "120 0 0 150 0 0 0 0")
        self.assertEqual(state["samples"][-1]["cpu"]["status"], "gap")
        self.assertEqual([sample["sampled_at"] for sample in state["samples"]], [600, 1200])
        self.boot.write_text("new-boot", encoding="utf-8")
        state = self.sample(state, 1500, 100, "20 0 0 50 0 0 0 0")
        self.assertEqual(state["samples"][-1]["cpu"]["status"], "gap")
        (self.proc / "meminfo").unlink()
        state = self.sample(state, 1800, 400, "broken")
        self.assertEqual(state["samples"][-1]["cpu"]["status"], "failed")
        self.assertEqual(state["samples"][-1]["memory"]["status"], "failed")
        self.assertEqual(state["samples"][-1]["disk"]["status"], "ok")
        state = self.sample(state, 2100, 700, "34 0 0 87 0 0 0 0")
        self.assertEqual(state["samples"][-1]["cpu"]["status"], "gap")
        rewound = self.sample(state, 900, 750, "35 0 0 90 0 0 0 0")
        self.assertEqual([sample["sampled_at"] for sample in rewound["samples"]], [900])

    def test_retention_and_root_private_state_modes(self):
        state = {"counter": None, "samples": []}
        for index in range(1, 20):
            state = self.sample(state, index * 300, index * 300, "1 0 2 3 0 0 0 0")
        self.assertEqual(len(state["samples"]), 13)
        self.assertEqual(state["samples"][0]["sampled_at"], 7 * 300)
        state_path = self.path / "state.json"
        output = self.path / "host-metrics.json"
        EXPORT.atomic_json(state_path, state, 0o600)
        EXPORT.atomic_json(output, {"schema_version": 1, "samples": state["samples"]}, 0o640)
        self.assertEqual(EXPORT.read_state(state_path), state)
        self.assertEqual(stat.S_IMODE(os.stat(state_path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(output).st_mode), 0o640)
        self.assertNotIn("counter", json.loads(output.read_text(encoding="utf-8")))
        state_path.write_text("{}", encoding="utf-8")
        self.assertEqual(EXPORT.read_state(state_path), {"counter": None, "samples": []})


if __name__ == "__main__":
    unittest.main()
