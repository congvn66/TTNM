"""Start SourceLens on this computer: PostgreSQL, API, workers and web."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime/local"
COMPOSE = ROOT / "infra/compose/local.yml"
AI_KEYS = {
    "REPORT_QA_AI_MODE",
    "REPORT_QA_PLANNER_MODE",
    "REPORT_QA_ASSISTANT_MODE",
    "REPORT_QA_PLANNER_MODEL",
    "REPORT_QA_REASONING_EFFORT",
    "REPORT_QA_AI_RETRIES",
    "REPORT_QA_AI_TIMEOUT_SECONDS",
    "REPORT_QA_PROMPT_PROFILE",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_CHART_MODEL",
    "GEMINI_API_BASE_URL",
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "OPENROUTER_BASE_URL",
    "SAMBANOVA_API_KEY",
    "SAMBANOVA_MODEL",
    "SAMBANOVA_BASE_URL",
    "PDF_EXTRACTION_BACKEND",
    "CHART_READER_BACKEND",
    "PDF_NUMBER_LOCALE",
    "REPORT_QA_WARM_MODELS",
    "REPORT_QA_PDF_UNICODE_FALLBACK",
}
CONTROL_KEYS = {"LOCAL_DATABASE_PORT", "LOCAL_API_PORT", "LOCAL_WEB_PORT"}
PRINT_LOCK = threading.Lock()


class StartupError(RuntimeError):
    pass


def dotenv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    result = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if not match:
            continue
        value = match[2]
        if value[:1] in {"'", '"'} and value[-1:] == value[:1]:
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        result[match[1]] = value
    return result


def local_options(root: Path = ROOT) -> dict[str, str]:
    """Only AI options may come from the old .env; never inherit its database."""
    values = {k: v for k, v in dotenv(root / ".env").items() if k in AI_KEYS}
    for k, v in dotenv(root / ".env.local").items():
        if k in AI_KEYS | CONTROL_KEYS and (v or k not in values):
            values[k] = v
    values.update({k: v for k, v in os.environ.items() if k in AI_KEYS | CONTROL_KEYS})
    return values


def port_number(value: str) -> int:
    if not value.isdigit() or not 1024 <= int(value) <= 65535:
        raise StartupError("Local ports must be whole numbers between 1024 and 65535.")
    return int(value)


def environment(
    options: dict[str, str], password: str, *, offline: bool = False
) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            (
                "R2_",
                "VITE_",
                "SOURCELENS_",
                "REPORT_QA_",
                "GEMINI_",
                "OPENROUTER_",
                "SAMBANOVA_",
            )
        )
        and k
        not in {
            "DATABASE_URL",
            "PERSISTENCE_BACKEND",
            "STORAGE_BACKEND",
            "AUTH_REQUIRED",
            "ASYNC_ANSWER_JOBS",
        }
    }
    # Explicit empty values also stop the API's .env loader from importing old configuration.
    env.update({key: options.get(key, "") for key in AI_KEYS})
    mode = options.get("REPORT_QA_AI_MODE", "").strip()
    if mode not in {"gemini", "openrouter", "sambanova"}:
        mode = next(
            (
                p
                for p in ("gemini", "openrouter", "sambanova")
                if options.get(p.upper() + "_API_KEY")
            ),
            "deterministic",
        )
    if offline:
        mode = "deterministic"
        for key in AI_KEYS:
            if key.endswith("API_KEY"):
                env[key] = ""
    pdf = options.get("PDF_EXTRACTION_BACKEND") or "legacy"
    chart = options.get("CHART_READER_BACKEND") or (
        "gemini" if options.get("GEMINI_API_KEY") and not offline else "vector"
    )
    api = port_number(options.get("LOCAL_API_PORT", "8000"))
    web = port_number(options.get("LOCAL_WEB_PORT", "4173"))
    db = port_number(options.get("LOCAL_DATABASE_PORT", "5433"))
    if len({api, web, db}) != 3:
        raise StartupError("API, web and database must use different ports.")
    env.update(
        {
            "PERSISTENCE_BACKEND": "postgres",
            "STORAGE_BACKEND": "local",
            "DATABASE_URL": f"postgresql://sourcelens:{password}@127.0.0.1:{db}/sourcelens",
            "LOCAL_DATABASE_PASSWORD": password,
            "LOCAL_DATABASE_PORT": str(db),
            "AUTH_REQUIRED": "true",
            "AUTH_COOKIE_SECURE": "false",
            "AUTH_EXPOSE_RESET_TOKEN": "false",
            "AUTH_SESSION_DAYS": "30",
            "ASYNC_ANSWER_JOBS": "true",
            "DIRECT_UPLOAD_ENABLED": "false",
            "SOURCELENS_RUNTIME_ROOT": str(RUNTIME),
            "REPORT_QA_RUNTIME_DIR": str(RUNTIME),
            "PYTHONPATH": str(ROOT / "services/backend/src"),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "REPORT_QA_AI_MODE": mode,
            "REPORT_QA_PLANNER_MODE": mode if mode != "deterministic" else "none",
            "REPORT_QA_ASSISTANT_MODE": (
                "tools" if mode != "deterministic" else "legacy"
            ),
            "PDF_EXTRACTION_BACKEND": pdf,
            "CHART_READER_BACKEND": chart,
            "REPORT_QA_WARM_MODELS": options.get("REPORT_QA_WARM_MODELS") or "1",
            "REPORT_QA_AI_TIMEOUT_SECONDS": options.get("REPORT_QA_AI_TIMEOUT_SECONDS")
            or "45",
            "REPORT_QA_AI_RETRIES": options.get("REPORT_QA_AI_RETRIES") or "1",
            "REPORT_QA_REASONING_EFFORT": options.get("REPORT_QA_REASONING_EFFORT")
            or "low",
            "REPORT_QA_PROMPT_PROFILE": options.get("REPORT_QA_PROMPT_PROFILE")
            or "stable",
            "REPORT_QA_PDF_UNICODE_FALLBACK": options.get(
                "REPORT_QA_PDF_UNICODE_FALLBACK"
            )
            or "0",
            "GEMINI_MODEL": options.get("GEMINI_MODEL") or "gemini-3.5-flash-lite",
            "GEMINI_API_BASE_URL": options.get("GEMINI_API_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta",
            "OPENROUTER_BASE_URL": options.get("OPENROUTER_BASE_URL")
            or "https://openrouter.ai/api/v1",
            "SAMBANOVA_BASE_URL": options.get("SAMBANOVA_BASE_URL")
            or "https://api.sambanova.ai/v1",
            "WEB_ORIGINS": f"http://127.0.0.1:{web},http://localhost:{web}",
            "VITE_API_URL": "",
            "VITE_BACKEND_TARGET": f"http://127.0.0.1:{api}",
            "VITE_AUTH_REQUIRED": "true",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "DO_NOT_TRACK": "1",
        }
    )
    return env


def say(message: str) -> None:
    with PRINT_LOCK:
        print(message, flush=True)


def checked(command, *, env=None, cwd=ROOT, quiet=False, timeout=600):
    result = subprocess.run(
        command,
        env=env,
        cwd=cwd,
        text=True,
        encoding="utf8",
        errors="replace",
        capture_output=quiet,
        timeout=timeout,
    )
    if result.returncode:
        # Never include database URLs or credentials in launcher errors.
        if quiet:
            say((result.stderr or result.stdout or "")[-1400:])
        raise StartupError(
            f"Command failed: {Path(command[0]).name} (exit {result.returncode})."
        )
    return result


def compose(env, *args, quiet=False):
    return checked(
        [
            "docker",
            "compose",
            "-p",
            "sourcelens-local",
            "--env-file",
            str(ROOT / ".env.local"),
            "-f",
            str(COMPOSE),
            *args,
        ],
        env=env,
        quiet=quiet,
    )


def ensure_tools() -> None:
    if sys.version_info < (3, 12):
        raise StartupError("Install Python 3.12 or newer.")
    for command in ("node", "npm.cmd" if os.name == "nt" else "npm", "docker"):
        if not shutil.which(command):
            raise StartupError(f"Install {command} and reopen this terminal.")
    version = checked(["node", "--version"], quiet=True).stdout.strip().lstrip("v")
    if tuple(map(int, version.split(".")[:2])) < (22, 12):
        raise StartupError("Install Node.js 22.12 or newer.")
    probe = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        capture_output=True,
        timeout=15,
    )
    if probe.returncode:
        raise StartupError(
            "Start Docker Desktop and wait until the engine is running, then run this command again."
        )


def venv_python() -> Path:
    return ROOT / (
        ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    )


def install_dependencies(with_readers: bool) -> Path:
    python = venv_python()
    if not python.exists():
        say("[setup] Creating .venv")
        checked([sys.executable, "-m", "venv", str(ROOT / ".venv")])
    modules = [
        "fastapi",
        "uvicorn",
        "psycopg",
        "psycopg_pool",
        "sqlalchemy",
        "alembic",
        "argon2",
        "pymupdf",
        "pypdfium2",
        "docx",
        "openpyxl",
        "pdfplumber",
        "pytesseract",
    ]
    if with_readers:
        modules += ["docling", "torch", "transformers"]
    probe = (
        "import importlib.util,sys; sys.exit(0 if all(importlib.util.find_spec(n) for n in "
        + repr(modules)
        + ") else 1)"
    )
    ready = (
        subprocess.run([str(python), "-c", probe], capture_output=True).returncode == 0
    )
    digest = hashlib.sha256((ROOT / "pyproject.toml").read_bytes()).hexdigest()
    stamp = ROOT / ".venv/.sourcelens-local-deps"
    changed = stamp.exists() and stamp.read_text() != digest
    if not ready or changed:
        say("[setup] Installing Python dependencies")
        extras = "postgres,pdf-extraction" + (",docling-deplot" if with_readers else "")
        checked([str(python), "-m", "pip", "install", "-e", f".[{extras}]"])
    stamp.write_text(digest)
    web = ROOT / "apps/web"
    node_stamp = web / "node_modules/.sourcelens-local-lock"
    lock = hashlib.sha256((web / "package-lock.json").read_bytes()).hexdigest()
    if (
        not (web / "node_modules/vite/bin/vite.js").exists()
        or not node_stamp.exists()
        or node_stamp.read_text() != lock
    ):
        say("[setup] Installing web dependencies")
        checked(["npm.cmd" if os.name == "nt" else "npm", "ci"], cwd=web)
        node_stamp.write_text(lock)
    return python


def assert_free(port: int) -> None:
    with socket.socket() as connection:
        if connection.connect_ex(("127.0.0.1", port)) == 0:
            raise StartupError(
                f"Port {port} is already in use. Stop the previous app or set LOCAL_API_PORT / LOCAL_WEB_PORT in .env.local."
            )


class InstanceLock:
    def __enter__(self):
        RUNTIME.mkdir(parents=True, exist_ok=True)
        self.file = (RUNTIME / "app.lock").open("a+b")
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                if self.file.read(1) == b"":
                    self.file.write(b"0")
                    self.file.flush()
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise StartupError(
                "SourceLens is already running. Use 'python start.py stop' to stop it."
            ) from None
        return self

    def __exit__(self, *_):
        self.file.close()


class Stack:
    def __init__(self, env):
        self.env = env
        self.processes = []
        self.threads = []

    def start(self, name, command, cwd=ROOT):
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
        self.processes.append((name, process))

        def stream():
            log = RUNTIME / "logs" / f"{name}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf8") as output:
                for line in process.stdout:
                    output.write(line)
                    output.flush()
                    say(f"[{name}] {line.rstrip()}")

        thread = threading.Thread(target=stream, daemon=True)
        thread.start()
        self.threads.append(thread)
        return process

    def alive(self):
        for name, process in self.processes:
            if process.poll() is not None:
                raise StartupError(
                    f"{name} stopped (exit {process.returncode}). See runtime/local/logs/{name}.log."
                )

    def wait_for(self, check, label, timeout=90):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.alive()
            try:
                if check():
                    say(f"[ready] {label}")
                    return
            except Exception:
                pass
            time.sleep(0.5)
        raise StartupError(f"Timed out waiting for {label}. See runtime/local/logs.")

    def stop(self):
        for _, process in reversed(self.processes):
            if process.poll() is not None:
                continue
            try:
                if os.name == "nt":
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    os.killpg(process.pid, signal.SIGTERM)
            except (OSError, ValueError):
                pass
        deadline = time.monotonic() + 20
        for _, process in reversed(self.processes):
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True,
                    )
                else:
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
        for thread in self.threads:
            thread.join(timeout=2)


def http_ready(url, *, database=False):
    with urlopen(url, timeout=3) as response:
        return response.status == 200 and (
            not database
            or json.load(response).get("database", {}).get("status") == "ok"
        )


def worker_ready(python, env):
    code = "import os,psycopg; c=psycopg.connect(os.environ['DATABASE_URL']); kinds={k for row in c.execute(\"SELECT supported_kinds FROM worker_capabilities WHERE worker_id LIKE %s AND last_seen>now()-interval '45 seconds'\",(os.environ['SOURCELENS_WORKER_ID']+'-%',)) for k in row[0]}; c.close(); raise SystemExit(0 if {'answer_question','extract_document'}<=kinds else 1)"
    return (
        subprocess.run(
            [str(python), "-c", code], env=env, capture_output=True, timeout=8
        ).returncode
        == 0
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", nargs="?", choices=["start", "stop", "status"], default="start"
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Install dependencies and migrate the local database, then exit",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Print redacted local settings without starting services",
    )
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Disable external AI calls; keep local accounts and workers",
    )
    parser.add_argument(
        "--with-readers",
        action="store_true",
        help="Install Docling/DePlot and select Docling PDF extraction",
    )
    args = parser.parse_args(argv)
    stop_file = RUNTIME / "stop.request"
    if args.action == "stop":
        if not (RUNTIME / "app.json").exists():
            say("SourceLens is not running.")
            return 0
        stop_file.write_text(str(time.time()))
        say("Stopping SourceLens. Local data and PostgreSQL volume are kept.")
        return 0
    options = local_options()
    if args.with_readers:
        options["PDF_EXTRACTION_BACKEND"] = "docling"
        options["CHART_READER_BACKEND"] = "deplot"
    if args.check:
        env = environment(options, "REDACTED", offline=args.offline)
        say(
            json.dumps(
                {
                    k: env[k]
                    for k in [
                        "PERSISTENCE_BACKEND",
                        "STORAGE_BACKEND",
                        "AUTH_REQUIRED",
                        "ASYNC_ANSWER_JOBS",
                        "REPORT_QA_AI_MODE",
                        "PDF_EXTRACTION_BACKEND",
                        "CHART_READER_BACKEND",
                        "SOURCELENS_RUNTIME_ROOT",
                    ]
                },
                indent=2,
            )
        )
        return 0
    if args.action == "status":
        try:
            api = port_number(options.get("LOCAL_API_PORT", "8000"))
            ok = http_ready(f"http://127.0.0.1:{api}/health", database=True)
        except Exception:
            ok = False
        say(
            "SourceLens: running"
            if ok and (RUNTIME / "app.json").exists()
            else "SourceLens: stopped"
        )
        return 0 if ok else 1
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf8", errors="replace")
    ensure_tools()
    with InstanceLock():
        stop_file.unlink(missing_ok=True)
        (RUNTIME / "app.json").unlink(missing_ok=True)
        config = ROOT / ".env.local"
        if not config.exists():
            shutil.copyfile(ROOT / ".env.local.example", config)
        credentials = RUNTIME / "database.env"
        if not credentials.exists():
            credentials.write_text(
                "LOCAL_DATABASE_PASSWORD=" + secrets.token_hex(24) + "\n",
                encoding="utf8",
            )
            if os.name != "nt":
                credentials.chmod(0o600)
        password = dotenv(credentials).get("LOCAL_DATABASE_PASSWORD", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", password):
            raise StartupError(
                "Invalid local database credentials file. Restore runtime/local/database.env from your backup."
            )
        env = environment(options, password, offline=args.offline)
        api = port_number(options.get("LOCAL_API_PORT", "8000"))
        web = port_number(options.get("LOCAL_WEB_PORT", "4173"))
        assert_free(api)
        assert_free(web)
        python = install_dependencies(args.with_readers)
        say("[database] Starting local PostgreSQL")
        compose(env, "up", "-d", "--wait", "--wait-timeout", "90", "postgres")
        say("[database] Applying migrations")
        checked(
            [str(python), "-m", "alembic", "upgrade", "head"],
            env=env,
            cwd=ROOT / "services/backend",
        )
        if args.setup:
            say("[ready] Local setup complete. Run: python start.py")
            return 0
        env["SOURCELENS_WORKER_ID"] = f"local-{os.getpid()}"
        stack = Stack(env)
        try:
            stack.start(
                "api",
                [
                    str(python),
                    "-m",
                    "uvicorn",
                    "report_qa.api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api),
                ],
            )
            stack.start("worker", [str(python), "-m", "report_qa.worker.runner"])
            stack.start(
                "web",
                [
                    shutil.which("node"),
                    "node_modules/vite/bin/vite.js",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(web),
                ],
                cwd=ROOT / "apps/web",
            )
            stack.wait_for(
                lambda: http_ready(f"http://127.0.0.1:{api}/health", database=True),
                "API + database",
            )
            stack.wait_for(
                lambda: worker_ready(python, env), "answer + document workers"
            )
            url = f"http://127.0.0.1:{web}"
            stack.wait_for(lambda: http_ready(url), "web")
            (RUNTIME / "app.json").write_text(
                json.dumps(
                    {
                        "launcher": os.getpid(),
                        "url": url,
                        "services": {n: p.pid for n, p in stack.processes},
                        "started_at": time.time(),
                    }
                ),
                encoding="utf8",
            )
            say(
                f"\nSourceLens is ready: {url}\nAPI docs: http://127.0.0.1:{api}/docs\nData: runtime/local | PostgreSQL: Docker volume\nStop: Ctrl+C or python start.py stop\n"
            )
            if env["REPORT_QA_AI_MODE"] == "deterministic":
                say(
                    "[AI] Add GEMINI_API_KEY or OPENROUTER_API_KEY to .env.local, then restart to enable AI answers."
                )
            if not args.no_browser:
                webbrowser.open(url)
            while not stop_file.exists():
                stack.alive()
                time.sleep(0.4)
        except KeyboardInterrupt:
            pass
        finally:
            say("[shutdown] Stopping app processes")
            stack.stop()
            (RUNTIME / "app.json").unlink(missing_ok=True)
            stop_file.unlink(missing_ok=True)
            say("[shutdown] Done. Database and files are kept.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (StartupError, subprocess.TimeoutExpired) as exc:
        print(f"SourceLens: {exc}", file=sys.stderr)
        raise SystemExit(1)
