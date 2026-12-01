"""Local DB safety and lifecycle. Resources and external command effects are explicit."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import time
from typing import Callable, Any

from local_db_guard import UnsafeTestDatabase, read_settings, validate_test_database
from local_errors import Failure


@dataclass
class DatabaseTools:
    root: Path
    backend: Path
    env_file: Path
    services: tuple[str, ...]
    tools: dict[str, str]
    run: Callable[..., Any]
    tool: Callable[..., list[str]]
    compose: Callable[..., Any]
    preflight: Callable[..., Any]
    command_env: Callable[[], dict[str, str]]

    def checked_test_url(self):
        try:
            return validate_test_database(os.environ.get("TEST_DATABASE_URL"), read_settings(self.env_file))
        except UnsafeTestDatabase as exc:
            raise Failure(str(exc), 2) from exc

    def ensure_local_docker(self):
        """Reject TCP/SSH daemons, including a remote selected active context."""

        def local_endpoint(value):
            return value.startswith("unix:///") or value.startswith("npipe:////")

        selected = os.environ.get("DOCKER_HOST", "")
        if selected and (not local_endpoint(selected)):
            raise Failure("Database tests require a local Docker endpoint", 2)
        try:
            endpoint = json.loads(
                self.run(
                    self.tool("docker", "context", "inspect", "--format", "{{json .Endpoints.docker.Host}}"),
                    capture=True,
                    timeout=15,
                )
            )
        except (Failure, ValueError) as exc:
            raise Failure("Cannot verify the local Docker context", 2) from exc
        if not isinstance(endpoint, str) or not local_endpoint(endpoint):
            raise Failure("Database tests require a local Docker context", 2)

    def ensure_test_compose_target(self):
        """Check all routing inputs and the exact resolved Compose target before mutation."""
        if any((key.startswith("COMPOSE_") for key in os.environ)):
            raise Failure("Database tests reject Compose environment overrides", 2)
        try:
            settings = read_settings(self.env_file)
        except UnsafeTestDatabase as exc:
            raise Failure(str(exc), 2) from exc
        if any((key.removeprefix("export ").strip().upper().startswith("COMPOSE_") for key in settings)):
            raise Failure("Database tests reject Compose settings in .env", 2)
        self.ensure_local_docker()
        try:
            config = json.loads(self.compose("config", "--format", "json", capture=True, test=True))
            service = config["services"]["db-test"]
            port = service["ports"]
            mount = service["volumes"]
            volume = config["volumes"]["db-test-data"]
            expected_port = {"host_ip": "127.0.0.1", "target": 5432, "published": "55433"}
            expected_mount = {"type": "volume", "source": "db-test-data", "target": "/var/lib/postgresql/data"}
            if (
                config["name"] != "b7-1"
                or set(config["services"]) != set(self.services)
                or len(port) != 1
                or any((port[0].get(k) != v for k, v in expected_port.items()))
                or (len(mount) != 1)
                or any((mount[0].get(k) != v for k, v in expected_mount.items()))
                or (volume["name"] != "b7-1_db-test-data")
            ):
                raise ValueError("unexpected Compose target")
        except (Failure, KeyError, TypeError, ValueError) as exc:
            raise Failure("Database test Compose target does not match the dedicated local service", 2) from exc

    def test_db_state(self):
        try:
            raw = self.compose("ps", "--all", "--format", "json", "db-test", capture=True, test=True)
            records = [json.loads(line) for line in raw.splitlines() if line.strip()]
            running = [
                record.get("ID")
                for record in records
                if record.get("Service") == "db-test" and record.get("State") == "running"
            ]
            if len(running) > 1 or any((not item for item in running)):
                raise ValueError("ambiguous container")
            return running[0] if running else None
        except (Failure, AttributeError, TypeError, ValueError) as exc:
            raise Failure("Cannot identify the dedicated database test container", 2) from exc

    def inspect_test_container(self, container_id):
        """Verify the actual container before any SQL connection is attempted."""
        try:
            raw = self.run(
                self.tool("docker", "inspect", "--type", "container", container_id), capture=True, timeout=15
            )
            (details,) = json.loads(raw)
            labels = details["Config"]["Labels"]
            mounts = details["Mounts"]
            ports = details["NetworkSettings"]["Ports"]
            bindings = details["HostConfig"]["PortBindings"]
            expected_port = [{"HostIp": "127.0.0.1", "HostPort": "55433"}]
            if (
                len(container_id) < 12
                or not details["Id"].startswith(container_id)
                or (not details["State"]["Running"])
                or (labels["com.docker.compose.project"] != "b7-1")
                or (labels["com.docker.compose.service"] != "db-test")
                or (labels["com.docker.compose.project.working_dir"] != str(self.root))
                or (labels["com.docker.compose.project.config_files"] != str(self.root / "compose.yaml"))
                or (len(mounts) != 1)
                or (mounts[0]["Type"] != "volume")
                or (mounts[0]["Name"] != "b7-1_db-test-data")
                or (mounts[0]["Destination"] != "/var/lib/postgresql/data")
                or (ports != {"5432/tcp": expected_port})
                or (bindings != {"5432/tcp": expected_port})
            ):
                raise ValueError("unexpected container identity or binding")
            return details["Id"]
        except (Failure, IndexError, KeyError, TypeError, ValueError) as exc:
            raise Failure("Cannot verify dedicated database test container ownership", 2) from exc

    def wait_test_database(self, container_id):
        """Use the inspected container, even if Compose service membership changes."""
        try:
            for _ in range(30):
                state = json.loads(
                    self.run(
                        self.tool(
                            "docker", "inspect", "--type", "container", "--format", "{{json .State}}", container_id
                        ),
                        capture=True,
                        timeout=15,
                    )
                )
                if not state["Running"]:
                    raise Failure("Inspected database test container stopped", 4)
                if state.get("Health", {}).get("Status") == "healthy":
                    break
                time.sleep(2)
            else:
                raise Failure("db-test did not become healthy within 60 seconds", 4)
            result = self.run(
                self.tool(
                    "docker",
                    "exec",
                    "-i",
                    container_id,
                    "sh",
                    "-c",
                    'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT 1"',
                ),
                capture=True,
                timeout=15,
            )
            if result != "1":
                raise Failure("db-test: SELECT 1 returned an unexpected result", 4)
        except (Failure, KeyError, TypeError, ValueError) as exc:
            raise Failure("Cannot verify the inspected database test container", 4) from exc
        print("db-test: SELECT 1 passed")

    def verify_host_database(self, url, container_id):
        """Find the live host connection inside this container's pg_stat_activity."""
        try:
            script = """import os, secrets, subprocess, psycopg
marker = "b71-" + secrets.token_hex(16)
with psycopg.connect(os.environ["TEST_DATABASE_URL"], connect_timeout=3,
                     application_name=marker) as connection:
    pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
    query = ("SELECT count(*) FROM pg_stat_activity WHERE pid = " + str(pid)
             + " AND application_name = '" + marker + "'")
    command = [os.environ["B71_PROBE_DOCKER"], "exec", "-i",
               os.environ["B71_PROBE_CONTAINER"], "sh", "-c",
               'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "$1"',
               "sh", query]
    result = subprocess.run(command, text=True, capture_output=True, timeout=10)
    print("1" if result.returncode == 0 and result.stdout.strip() == "1" else "0")
"""
            env = self.command_env()
            env["TEST_DATABASE_URL"] = url
            env["B71_PROBE_DOCKER"] = self.tools["docker"]
            env["B71_PROBE_CONTAINER"] = container_id
            result = self.run(
                self.tool("uv", "run", "--no-sync", "python", "-c", script),
                cwd=self.backend,
                capture=True,
                timeout=20,
                env=env,
            )
            if result != "1":
                raise ValueError("host connection was not found in db-test")
        except (Failure, ValueError) as exc:
            raise Failure("Cannot verify that the database test host port belongs to db-test", 2) from exc

    def started_test_container(self):
        """Resolve a successful Compose up without guessing a replacement's owner."""
        try:
            try:
                candidate = self.test_db_state()
            except Failure:
                candidate = None
            if not candidate:
                raw = self.compose("ps", "-q", "db-test", capture=True, test=True)
                candidates = raw.splitlines()
                if len(candidates) != 1:
                    raise ValueError("ambiguous started container")
                candidate = candidates[0]
            return self.inspect_test_container(candidate)
        except (Failure, ValueError) as exc:
            raise Failure(
                "Cannot identify started db-test; it may remain running and requires manual inspection", 2
            ) from exc

    def stop_test_container(self, container_id):
        try:
            self.run(self.tool("docker", "stop", container_id), capture=True, timeout=30)
        except Failure as exc:
            raise Failure("Could not stop the container started by this command; inspect db-test manually", 2) from exc

    def with_test_database(self, action):
        url = self.checked_test_url()
        self.ensure_test_compose_target()
        self.preflight(docker=True, backend=True)
        initial_id = self.test_db_state()
        started_id = None
        try:
            if not initial_id:
                self.compose("up", "-d", "db-test", timeout=300, test=True)
                started_id = self.started_test_container()
            container_id = started_id or self.inspect_test_container(initial_id)
            self.wait_test_database(container_id)
            self.verify_host_database(url, container_id)
            current = self.test_db_state()
            if not current or not container_id.startswith(current):
                raise Failure("Database test service changed during ownership verification", 2)
            action(url)
        finally:
            if started_id:
                self.stop_test_container(started_id)

    def ensure_dev_container(self):
        """Refuse another checkout's development container before schema creation."""
        self.ensure_local_docker()
        try:
            raw = self.compose("ps", "--all", "--format", "json", "db-dev", capture=True, test=True)
            records = [json.loads(line) for line in raw.splitlines() if line.strip()]
            ids = [
                record.get("ID")
                for record in records
                if record.get("Service") == "db-dev" and record.get("State") == "running"
            ]
            if len(ids) != 1 or not ids[0]:
                raise ValueError("development service unavailable")
            (details,) = json.loads(
                self.run(self.tool("docker", "inspect", "--type", "container", ids[0]), capture=True, timeout=15)
            )
            labels = details["Config"]["Labels"]
            expected_port = [{"HostIp": "127.0.0.1", "HostPort": "55432"}]
            (mount,) = details["Mounts"]
            if (
                not details["State"]["Running"]
                or labels["com.docker.compose.project"] != "b7-1"
                or labels["com.docker.compose.service"] != "db-dev"
                or (labels["com.docker.compose.project.working_dir"] != str(self.root))
                or (labels["com.docker.compose.project.config_files"] != str(self.root / "compose.yaml"))
                or (mount["Type"] != "volume")
                or (mount["Name"] != "b7-1_db-dev-data")
                or (mount["Destination"] != "/var/lib/postgresql/data")
                or (details["NetworkSettings"]["Ports"] != {"5432/tcp": expected_port})
                or (details["HostConfig"]["PortBindings"] != {"5432/tcp": expected_port})
            ):
                raise ValueError("unexpected development container")
        except (Failure, IndexError, KeyError, TypeError, ValueError) as exc:
            raise Failure("Cannot verify this checkout owns the dedicated development container", 2) from exc
