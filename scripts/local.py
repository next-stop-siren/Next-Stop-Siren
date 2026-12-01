"""Bounded, repository-scoped local development commands (Python stdlib only)."""

import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from local_errors import Failure as Failure
from local_db_guard import read_settings as read_settings
import local_database
import local_process
from local_process import WindowsJob as WindowsJob
from toolchain import versions
from signup_test_mailbox import signup_mailbox

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
BACKEND = ROOT / "backend"

ENV = ROOT / ".env"
SERVICES = ("db-dev", "db-test")
PINNED = versions()
VERSIONS = {**PINNED, "node": "v" + PINNED["node"]}
DB_TEST_TIMEOUT_SECONDS = 600
TOOLS = {name: os.environ.get(f"B71_{name.upper()}", name) for name in ("node", "npm", "uv", "docker")}


def run(command, *, cwd=ROOT, capture=False, timeout=120, env=None):
    try:
        result = subprocess.run(
            command, cwd=cwd, text=True, capture_output=capture, timeout=timeout, check=False, env=env
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure(f"Cannot run {command[0]}: {exc}", 2) from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip() if capture else ""
        raise Failure(f"{command[0]} failed ({result.returncode}){': ' + detail if detail else ''}", 3)
    return result.stdout.strip() if capture else ""


def tool(name, *args):
    executable = TOOLS[name]
    if os.name == "nt":
        executable = shutil.which(executable) or executable
    return [executable, *args]


def compose(*args, env=None, capture=False, timeout=120, test=False):
    options = ("--project-directory", str(ROOT), "--env-file", str(ENV), "-f", str(ROOT / "compose.yaml"), "-p", "b7-1")
    try:
        if not test and args and args[0] in {"up", "stop"}:
            ensure_compose_ownership(options, env)
        return run(tool("docker", "compose", *options, *args), env=env, capture=capture, timeout=timeout)
    except Failure as exc:
        raise Failure(
            f"docker compose {args[0]} failed (exit {exc.code}): {exc}; check Docker and project service status",
            exc.code,
        ) from exc


def ensure_compose_ownership(options, env=None):
    """Refuse to recreate or stop same-project containers owned by another checkout."""
    raw = run(tool("docker", "compose", *options, "ps", "--all", "-q"), capture=True, env=env)
    for container in raw.splitlines():
        try:
            (details,) = json.loads(
                run(tool("docker", "inspect", "--type", "container", container), capture=True, env=env)
            )
            labels = details["Config"]["Labels"]
            if (
                labels["com.docker.compose.project"] != "b7-1"
                or labels["com.docker.compose.project.working_dir"] != str(ROOT)
                or labels["com.docker.compose.project.config_files"] != str(ROOT / "compose.yaml")
                or labels["com.docker.compose.service"] not in SERVICES
            ):
                raise ValueError("another checkout owns the target")
        except (KeyError, TypeError, ValueError) as exc:
            raise Failure(
                "Compose b7-1 target is owned by another checkout or is ambiguous; "
                "inspect existing containers and volumes manually before transition. "
                "No service was changed.",
                2,
            ) from exc


def preflight(*, docker=False, frontend=False, backend=False):
    if sys.version_info[:3] != tuple(map(int, PINNED["python"].split("."))):
        raise Failure(f"Python {PINNED['python']} required; found {sys.version.split()[0]}", 2)
    if frontend:
        for name in ("node", "npm"):
            try:
                actual = run(tool(name, "--version"), capture=True, env=command_env())
            except Failure as exc:
                raise Failure(f"{name} is unavailable: {exc}", 2) from exc
            if actual != VERSIONS[name]:
                raise Failure(f"{name} {VERSIONS[name]} required; found {actual}", 2)
    if backend:
        try:
            actual = run(tool("uv", "--version"), capture=True).split()
        except Failure as exc:
            raise Failure(f"uv is unavailable: {exc}", 2) from exc
        if len(actual) < 2 or actual[1] != VERSIONS["uv"]:
            raise Failure(f"uv {VERSIONS['uv']} required; found {' '.join(actual)}", 2)
    if docker:
        try:
            run(tool("docker", "compose", "version"), capture=True)
            run(tool("docker", "info", "--format", "{{.ServerVersion}}"), capture=True, timeout=15)
        except Failure as exc:
            raise Failure(f"Docker Compose and a running daemon are required: {exc}", 2) from exc


def command_env():
    result = os.environ.copy()
    # npm is a script on some platforms; ensure an overridden Node is found by it.
    node = Path(TOOLS["node"])
    if node.is_absolute():
        result["PATH"] = str(node.parent) + os.pathsep + result.get("PATH", "")
    return result


def setup():
    preflight(docker=True, frontend=True, backend=True)
    setup_dependencies()
    compose("up", "-d", *SERVICES, timeout=300)
    wait_databases()
    api_probe()
    checks()


def setup_dependencies():
    """Install locked local dependencies without changing service state."""
    if not ENV.exists():
        try:
            descriptor = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write((ROOT / ".env.example").read_bytes())
            print("Created .env from .env.example")
    run(tool("npm", "ci"), cwd=FRONTEND, timeout=600, env=command_env())
    run(tool("uv", "sync", "--locked", "--no-managed-python", "--python", sys.executable), cwd=BACKEND, timeout=600)
    browser_env = command_env()
    browser_env["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / ".cache" / "playwright")
    run(tool("npm", "exec", "--", "playwright", "install", "chromium"), cwd=FRONTEND, timeout=600, env=browser_env)


def wait_databases(services=SERVICES, *, test=False):
    for service in services:
        for attempt in range(30):
            try:
                status = json.loads(compose("ps", "--format", "json", service, capture=True, test=test))
                records = status if isinstance(status, list) else [status]
                if any(
                    record.get("Health") == "healthy" and record.get("Service", service) == service
                    for record in records
                ):
                    break
            except (Failure, ValueError, AttributeError):
                pass
            time.sleep(2)
        else:
            raise Failure(f"{service} did not become healthy within 60 seconds", 4)
        # psql returns a nonzero status on SQL/connection errors. Output has no credentials.
        result = compose(
            "exec",
            "-T",
            service,
            "sh",
            "-c",
            'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT 1"',
            capture=True,
            test=test,
        )
        if result != "1":
            raise Failure(f"{service}: SELECT 1 returned an unexpected result", 4)
        print(f"{service}: SELECT 1 passed")


def setup_readiness(status, body):
    """The `setup` message for a /api/ready answer, or None to keep waiting.

    `setup` runs before the auth keys and `db-init`, so a 503 whose only failures are
    auth, schema or worker still proves the API reached the database.
    """
    if status == 200 and body == b'{"status":"ready"}':
        return "API readiness passed"
    if status != 503:
        return None
    try:
        checks = json.loads(body)["checks"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(checks, dict) or checks.get("database") != "ok":
        return None
    pending = ", ".join(f"{name}={value}" for name, value in checks.items() if value != "ok")
    return f"API database connection passed; not ready until auth keys and db-init are done ({pending})"


def api_probe():
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    child = spawn(
        tool(
            "uv",
            "run",
            "--no-sync",
            "--env-file",
            str(ENV),
            "python",
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ),
        cwd=BACKEND,
    )
    try:
        for _ in range(30):
            if child.poll() is not None:
                raise Failure("API exited before readiness", 4)
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/ready", timeout=2) as response:
                    message = setup_readiness(response.status, response.read())
            except HTTPError as error:
                message = setup_readiness(error.code, error.read())
            except (URLError, TimeoutError):
                message = None
            if message is not None:
                print(message)
                return
            time.sleep(1)
        raise Failure("API readiness failed within 30 seconds", 4)
    finally:
        stop_child(child)


def checks():
    preflight(frontend=True, backend=True)
    run(tool("npm", "run", "typecheck"), cwd=FRONTEND, timeout=120, env=command_env())
    run(tool("uv", "run", "--no-sync", "pytest", "-m", "not db", "-q"), cwd=BACKEND, timeout=120)
    compose("config", capture=True)


def quality():
    preflight(frontend=True, backend=True)
    for task in ("format:check", "lint", "typecheck"):
        run(tool("npm", "run", task), cwd=FRONTEND, timeout=120, env=command_env())
    for args in (
        ("ruff", "format", "--check", "app", "tests", "scripts"),
        ("ruff", "check", "app", "tests", "scripts"),
        ("mypy", "app"),
    ):
        run(tool("uv", "run", "--no-sync", *args), cwd=BACKEND, timeout=120)


def build():
    preflight(frontend=True)
    run(tool("npm", "run", "build"), cwd=FRONTEND, timeout=180, env=command_env())


def spawn(command, cwd, *, env=None):
    return local_process.spawn(command, cwd, env=env, command_env=command_env, job_factory=WindowsJob)


def stop_child(child):
    return local_process.stop_child(child)


def run_owned(command, *, cwd=ROOT, timeout=120, env=None):
    return local_process.run_owned(command, cwd=cwd, timeout=timeout, env=env, spawn_child=spawn, stop=stop_child)


def dev():
    preflight(docker=True, frontend=True, backend=True)
    if not ENV.exists() or not (BACKEND / ".venv").exists() or not (FRONTEND / "node_modules").exists():
        raise Failure("Run setup first", 2)
    compose("up", "-d", *SERVICES, timeout=300)
    wait_databases()
    children = []
    try:
        children.append(
            spawn(
                tool(
                    "uv",
                    "run",
                    "--no-sync",
                    "--env-file",
                    str(ENV),
                    "python",
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                    "--reload",
                ),
                BACKEND,
            )
        )
        children.append(spawn(tool("npm", "run", "dev"), FRONTEND))
        print("API: http://127.0.0.1:8000/docs | UI: http://127.0.0.1:5173", flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(0.25)
        raise Failure("A development process exited", 4)
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            stop_child(child)


def stop():
    preflight(docker=True)
    compose("stop", *SERVICES)


def test_unit():
    preflight(frontend=True, backend=True)
    run(tool("uv", "run", "--no-sync", "pytest", "-m", "not db", "-q"), cwd=BACKEND, timeout=120)
    run(tool("npm", "run", "test:unit"), cwd=FRONTEND, timeout=120, env=command_env())


def _database():
    return local_database.DatabaseTools(ROOT, BACKEND, ENV, SERVICES, TOOLS, run, tool, compose, preflight, command_env)


def checked_test_url():
    return _database().checked_test_url()


def ensure_local_docker():
    return _database().ensure_local_docker()


def ensure_test_compose_target():
    return _database().ensure_test_compose_target()


def test_db_state():
    return _database().test_db_state()


def inspect_test_container(container_id):
    return _database().inspect_test_container(container_id)


def wait_test_database(container_id):
    return _database().wait_test_database(container_id)


def verify_host_database(url, container_id):
    return _database().verify_host_database(url, container_id)


def started_test_container():
    return _database().started_test_container()


def stop_test_container(container_id):
    return _database().stop_test_container(container_id)


def with_test_database(action):
    return _database().with_test_database(action)


def test_db():
    def check(url):
        env = command_env()
        env["TEST_DATABASE_URL"] = url
        run_owned(
            tool("uv", "run", "--no-sync", "pytest", "-m", "db", "-q"),
            cwd=BACKEND,
            timeout=DB_TEST_TIMEOUT_SECONDS,
            env=env,
        )

    with_test_database(check)


def db_init():
    """Initialize registered application tables in the configured local development DB."""
    preflight(backend=True)
    settings = read_settings(ENV)
    url = settings.get("DATABASE_URL")
    if not url or url != os.environ.get("DATABASE_URL", url):
        raise Failure("DATABASE_URL must match this checkout's .env", 2)
    from urllib.parse import unquote, urlsplit

    try:
        parsed = urlsplit(url)
        target = (
            unquote(parsed.username or ""),
            unquote(parsed.password or ""),
            unquote(parsed.path.removeprefix("/")),
        )
        expected = (settings["DEV_DB_USER"], settings["DEV_DB_PASSWORD"], settings["DEV_DB_NAME"])
        if (
            parsed.scheme not in {"postgres", "postgresql", "postgresql+psycopg"}
            or parsed.hostname != "127.0.0.1"
            or parsed.port != 55432
            or target != expected
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("unexpected development target")
    except (KeyError, ValueError) as exc:
        raise Failure("DATABASE_URL must match the dedicated local development service", 2) from exc
    ensure_dev_container()
    code = (
        "import os; from app.db_init import initialize_schema; "
        "count = initialize_schema(os.environ['DATABASE_URL']); "
        "print(f'Registered application tables: {count}; missing tables created, existing tables preserved')"
    )
    run(tool("uv", "run", "--no-sync", "python", "-c", code), cwd=BACKEND, env={**command_env(), "DATABASE_URL": url})


def initialize_test_schema(url):
    """Create the missing application tables in the verified test DB; existing tables and rows are kept."""
    code = (
        "import os; from app.db_init import initialize_schema; "
        "count = initialize_schema(os.environ['TEST_DATABASE_URL']); "
        "print(f'Registered application tables: {count}; missing tables created, existing tables preserved')"
    )
    run(
        tool("uv", "run", "--no-sync", "python", "-c", code),
        cwd=BACKEND,
        env={**command_env(), "TEST_DATABASE_URL": url},
    )


def db_init_test():
    with_test_database(initialize_test_schema)


def ensure_dev_container():
    return _database().ensure_dev_container()


def require_free_ports():
    for port in (8000, 5173):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise Failure(
                    f"Local port {port} is occupied or unavailable; test servers were not started", 2
                ) from exc


def wait_http(url, expected):
    for _ in range(30):
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == expected:
                    return
        except (URLError, HTTPError, TimeoutError):
            pass
        time.sleep(0.5)
    raise Failure("Owned test server did not become ready", 4)


def e2e_auth_env():
    """Throwaway local-auth settings for the API that test-e2e owns; the keys in .env are never read or needed."""

    def key():
        return base64.b64encode(secrets.token_bytes(32)).decode("ascii")

    return {
        "CHAT_PROVIDER": "mock",
        "AUTH_ENV": "development",
        "AUTH_ACCESS_KEY": key(),
        "AUTH_REFRESH_KEY": key(),
        "AUTH_REFRESH_DIGEST_KEY": key(),
        "AUTH_CSRF_KEY": key(),
        "AUTH_ACCESS_KID": "e2e-access",
        "AUTH_REFRESH_KID": "e2e-refresh",
        "AUTH_JWT_ISSUER": "next-stop-siren-e2e",
        "AUTH_JWT_AUDIENCE": "next-stop-siren-e2e-api",
        "AUTH_API_ORIGIN": "http://127.0.0.1:8000",
        "AUTH_ALLOWED_ORIGINS": "http://127.0.0.1:5173,http://127.0.0.1:8000",
        "AUTH_COOKIE_SECURE": "false",
    }


def test_e2e():
    preflight(frontend=True, backend=True)

    def check(url):
        require_free_ports()
        # Browser tests sign up and chat for real, so the test DB needs the application tables.
        initialize_test_schema(url)
        # The browser tests sign up and log in, so the API needs local-auth settings even where .env has none (CI).
        api_env = {
            **command_env(),
            **e2e_auth_env(),
            **mail_settings,
            "AUTH_REGISTER_LIMIT": "1000",
            "DATABASE_URL": url,
        }
        browser_env = {**command_env(), "E2E_SIGNUP_MAILBOX": mailbox}
        browser_env["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / ".cache" / "playwright")
        children = []
        try:
            children.append(
                spawn(
                    tool(
                        "uv",
                        "run",
                        "--no-sync",
                        "python",
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8000",
                    ),
                    BACKEND,
                    env=api_env,
                )
            )
            wait_http("http://127.0.0.1:8000/api/ready", 200)
            children.append(
                spawn(tool("npm", "run", "dev", "--", "--port", "5173", "--strictPort"), FRONTEND, env=browser_env)
            )
            wait_http("http://127.0.0.1:5173/", 200)
            run(tool("npm", "run", "test:e2e"), cwd=FRONTEND, timeout=180, env=browser_env)
        finally:
            for child in reversed(children):
                stop_child(child)

    with signup_mailbox() as (mail_settings, mailbox):
        with_test_database(check)


def test_all():
    test_unit()
    test_db()
    test_e2e()


def clean():
    preflight(frontend=True, backend=True)
    run(tool("npm", "run", "clean"), cwd=FRONTEND, env=command_env())
    run([sys.executable, "scripts/clean_cache.py"], cwd=BACKEND)


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


def main():
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, interrupted)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "setup",
            "dev",
            "check",
            "quality",
            "build",
            "stop",
            "clean",
            "test",
            "test-unit",
            "test-db",
            "test-e2e",
            "db-init",
            "db-init-test",
        ),
    )
    args = parser.parse_args()
    try:
        {
            "setup": setup,
            "dev": dev,
            "check": checks,
            "quality": quality,
            "build": build,
            "stop": stop,
            "clean": clean,
            "test": test_all,
            "test-unit": test_unit,
            "test-db": test_db,
            "test-e2e": test_e2e,
            "db-init": db_init,
            "db-init-test": db_init_test,
        }[args.command]()
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
