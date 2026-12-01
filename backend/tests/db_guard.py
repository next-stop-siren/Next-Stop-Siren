"""Compatibility imports for tests; implementation belongs to the local tools."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from local_db_guard import UnsafeTestDatabase, guarded_url, read_settings, validate_test_database  # noqa: E402,F401


def guarded_live_url() -> str:
    """Keep the public test API and all live ownership checks without a runtime import cycle."""
    import local

    url = local.checked_test_url()
    local.ensure_test_compose_target()
    container_id = local.test_db_state()
    if not container_id:
        raise UnsafeTestDatabase("Dedicated local db-test container is not running")
    container_id = local.inspect_test_container(container_id)
    local.verify_host_database(url, container_id)
    return url
