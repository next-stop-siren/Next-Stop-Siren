"""Host feed projection limits and safe degradation."""

import json

from app.host_metrics import read_host_metrics

NOW = 1_800_000_000


def sample(at, *, cpu=None):
    return {
        "sampled_at": at,
        "cpu": cpu or {"status": "ok", "percent": 17.5, "interval_seconds": 300},
        "memory": {"status": "ok", "used_bytes": 23, "total_bytes": 30},
        "disk": {"status": "failed", "used_bytes": None, "total_bytes": None},
    }


def test_host_feed_projects_independent_gauges_and_preserves_gaps(tmp_path):
    file = tmp_path / "host.json"
    assert read_host_metrics(str(file), now=NOW).status == "missing"
    data = {
        "schema_version": 1,
        "samples": [
            sample(NOW - 600),
            sample(NOW, cpu={"status": "gap", "percent": None, "interval_seconds": None}),
        ],
    }
    file.write_text(json.dumps(data))
    assert read_host_metrics(str(file), now=NOW).model_dump() == {"status": "fresh", "data": data}
    assert read_host_metrics(str(file), now=NOW + 601).model_dump() == {"status": "stale", "data": data}


def test_host_feed_rejects_unbounded_or_unapproved_data(tmp_path):
    file = tmp_path / "host.json"
    invalid_cases = [
        [sample(NOW - 300), sample(NOW - 299)],
        [sample(NOW + 61)],
        [sample(NOW - index * 300) for index in range(14)],
        [sample(NOW, cpu={"status": "ok", "percent": float("nan"), "interval_seconds": 300})],
        [{**sample(NOW), "raw": "sensitive"}],
    ]
    for samples in invalid_cases:
        file.write_text(json.dumps({"schema_version": 1, "samples": samples}))
        assert read_host_metrics(str(file), now=NOW).model_dump() == {"status": "invalid", "data": None}
    file.write_text(json.dumps({"schema_version": 1, "samples": [sample(NOW)]}))
    file.chmod(0o666)
    assert read_host_metrics(str(file), now=NOW).status == "invalid"
    file.chmod(0o640)
    link = tmp_path / "symlink.json"
    link.symlink_to(file)
    assert read_host_metrics(str(link), now=NOW).status == "invalid"
