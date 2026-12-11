"""
Self-contained runner for EyeLock StudyGuard Selenium E2E tests.

Starts an isolated FastAPI Uvicorn server (backed by temporary SQLite DB) and
the Next.js production build server, runs pytest + selenium + pytest-html,
writes HTML / JUnit XML / JSON reports into reports/selenium/, and cleans up.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
WEBSITE_DIR = ROOT_DIR / "website"
REPORT_DIR = ROOT_DIR / "reports" / "selenium"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_http_ok(url: str, timeout_s: float = 45.0) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if 200 <= resp.status < 400:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Service did not become ready at {url}: {last_err}")


def main() -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = tempfile.mkdtemp(prefix="eyelock_selenium_")
    db_file = Path(tmp_dir) / "e2e_test.sqlite3"
    api_port = free_port()
    web_port = free_port()

    api_proc = None
    web_proc = None
    try:
        # Prepare isolated backend env (SQLite, no production DB or secrets touched)
        backend_env = os.environ.copy()
        backend_env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
        backend_env["JWT_SECRET_KEY"] = "e2e-selenium-jwt-secret-key-at-least-32-chars"
        backend_env["ENABLE_BACKGROUND_SCHEDULER"] = "false"
        backend_env["CORS_ORIGINS"] = "*"
        backend_env["PUBLIC_BACKEND_URL"] = f"http://127.0.0.1:{api_port}"
        backend_env["OLLAMA_BASE_URL"] = "http://127.0.0.1:11439"  # fast fallback quiz bank

        # Initialize SQLite tables cleanly via SQLAlchemy Base.metadata.create_all
        py_exe = sys.executable
        init_cmd = [
            py_exe,
            "-c",
            "from app.core.database import Base, engine; import app.models; Base.metadata.create_all(bind=engine)",
        ]
        subprocess.run(init_cmd, cwd=str(BACKEND_DIR), env=backend_env, check=True)

        api_proc = subprocess.Popen(
            [
                py_exe,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(api_port),
            ],
            cwd=str(BACKEND_DIR),
            env=backend_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        wait_http_ok(f"http://127.0.0.1:{api_port}/health", timeout_s=30.0)

        # Build and start Next.js pointing at ephemeral E2E FastAPI server
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        web_env = os.environ.copy()
        web_env["NEXT_PUBLIC_API_URL"] = f"http://127.0.0.1:{api_port}/api/v1"

        # Temporarily move website/.env.local if present so build picks up ephemeral NEXT_PUBLIC_API_URL cleanly
        env_local = WEBSITE_DIR / ".env.local"
        env_local_backup = Path(tmp_dir) / ".env.local.bak"
        moved_env_local = False
        if env_local.exists():
            shutil.move(str(env_local), str(env_local_backup))
            moved_env_local = True

        try:
            subprocess.run([npm_cmd, "run", "build"], cwd=str(WEBSITE_DIR), env=web_env, check=True)
        finally:
            if moved_env_local and env_local_backup.exists():
                shutil.move(str(env_local_backup), str(env_local))

        npx_cmd = "npx.cmd" if os.name == "nt" else "npx"
        web_proc = subprocess.Popen(
            [npx_cmd, "next", "start", "-H", "127.0.0.1", "-p", str(web_port)],
            cwd=str(WEBSITE_DIR),
            env=web_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        wait_http_ok(f"http://127.0.0.1:{web_port}/", timeout_s=45.0)

        # Run Selenium pytest suite and write HTML + JUnit XML reports
        test_env = os.environ.copy()
        test_env["EYELOCK_WEB_URL"] = f"http://127.0.0.1:{web_port}"
        test_env["EYELOCK_API_URL"] = f"http://127.0.0.1:{api_port}/api/v1"
        html_report = REPORT_DIR / "selenium_report.html"
        xml_report = REPORT_DIR / "selenium_junit.xml"

        res = subprocess.run(
            [
                py_exe,
                "-m",
                "pytest",
                str(ROOT_DIR / "tests" / "e2e" / "selenium" / "test_web_app.py"),
                "-v",
                f"--html={html_report}",
                "--self-contained-html",
                f"--junitxml={xml_report}",
            ],
            cwd=str(ROOT_DIR),
            env=test_env,
        )

        summary = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": "passed" if res.returncode == 0 else "failed",
            "exit_code": res.returncode,
            "html_report": str(html_report.relative_to(ROOT_DIR)),
            "junit_xml": str(xml_report.relative_to(ROOT_DIR)),
            "browser": "Google Chrome (Headless)",
        }
        (REPORT_DIR / "selenium_summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        return res.returncode
    finally:
        for proc in (web_proc, api_proc):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
