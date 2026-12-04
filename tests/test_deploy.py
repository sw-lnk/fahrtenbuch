"""Tests for operation behind a reverse proxy: health check, limits, headers, backup."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fahrtenbuch import cli
from fahrtenbuch.settings import Settings

from .conftest import build_app

DEPLOY = Path(__file__).parent.parent / "deploy"


def test_healthz_without_login(app):
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200
    assert r.text == "ok"


def test_oversized_body_rejected(app):
    r = TestClient(app).post(
        "/login",
        content=b"x" * 1_000_001,
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 413


def test_security_headers(app):
    headers = TestClient(app).get("/healthz").headers
    assert headers["x-frame-options"] == "DENY"
    assert headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in headers


def test_hsts_only_with_secure_cookie(tmp_path, monkeypatch):
    monkeypatch.setenv("NICEGUI_USER_SIMULATION", "true")
    with build_app(Settings(data_dir=tmp_path, cookie_secure=True)) as secure_app:
        r = TestClient(secure_app, base_url="https://testserver").get("/healthz")
    assert r.headers["strict-transport-security"] == "max-age=31536000"


def _unit() -> dict[str, list[str]]:
    """Directives of deploy/fahrtenbuch.service (continuation lines joined)."""
    text = (DEPLOY / "fahrtenbuch.service").read_text().replace("\\\n", " ")
    directives: dict[str, list[str]] = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith(("#", "[")):
            key, value = line.split("=", 1)
            directives.setdefault(key, []).append(" ".join(value.split()))
    return directives


def test_systemd_runs_uvicorn_behind_proxy():
    unit = _unit()
    (cmd,) = unit["ExecStart"]
    assert cmd.startswith("/var/cache/fahrtenbuch/venv/bin/python -m uvicorn --factory ")
    assert "fahrtenbuch.main:create_app" in cmd
    assert "--proxy-headers --forwarded-allow-ips ${FB_FORWARDED_ALLOW_IPS} " in cmd
    assert "--workers 1" in cmd  # throttle and NiceGUI state live in memory
    assert unit["EnvironmentFile"] == ["/opt/fahrtenbuch/.env"]
    # safe defaults when .env lacks a value: only localhost may set X-Forwarded-For
    defaults = unit["Environment"][0]
    assert "FB_FORWARDED_ALLOW_IPS=127.0.0.1" in defaults and "FB_HOST=127.0.0.1" in defaults
    # shell variables must be escaped, otherwise systemd substitutes them (empty)
    (pre,) = unit["ExecStartPre"]
    assert "--require-hashes" in pre and "$venv" not in pre.replace("$$venv", "")


def test_systemd_unit_is_hardened():
    unit = {k: v[-1] for k, v in _unit().items()}
    for key, value in {
        "DynamicUser": "yes",
        "StateDirectory": "fahrtenbuch",
        "NoNewPrivileges": "yes",
        "ProtectSystem": "strict",
        "ProtectHome": "yes",
        "CapabilityBoundingSet": "",
        "UMask": "0077",
        "SystemCallFilter": "@system-service",
    }.items():
        assert unit[key] == value, key


def test_env_example_is_safe():
    env = dict(
        line.split("=", 1)
        for line in (DEPLOY / "env.example").read_text().splitlines()
        if line and not line.startswith("#")
    )
    assert env["FB_FORWARDED_ALLOW_IPS"] == "127.0.0.1"
    assert env["FB_COOKIE_SECURE"] == "1"
    assert set(env) >= {"FB_BASE_URL", "FB_HOST", "FB_PORT", "FB_INITIAL_ADMIN"}


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")
def test_requirements_match_lockfile():
    """deploy/requirements.txt must be regenerated after dependency changes (see ANLEITUNG.md)."""
    current = subprocess.run(
        ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-header"],
        cwd=DEPLOY.parent,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    committed = (DEPLOY / "requirements.txt").read_text()
    body = committed.split("\n", 2)[2] if committed.startswith("#") else committed
    assert body == current, (
        "uv export --frozen --no-dev --no-emit-project -o deploy/requirements.txt"
    )


def test_deploy_folder_contents():
    assert sorted(p.name for p in DEPLOY.iterdir()) == [
        "ANLEITUNG.md",
        "env.example",
        "fahrtenbuch.service",
        "requirements.txt",
    ]


def test_backup_command(settings, app, monkeypatch, tmp_path):
    monkeypatch.setenv("FB_DATA_DIR", str(settings.data_dir))
    target = tmp_path / "backup.sqlite3"
    assert cli.main(["backup", str(target)]) == 0
    conn = sqlite3.connect(target)
    assert conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] == 3
    conn.close()
    # never overwrite an existing backup
    assert cli.main(["backup", str(target)]) == 1


def test_create_app_logs_initial_admin(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("NICEGUI_USER_SIMULATION", "true")
    settings = Settings(data_dir=tmp_path, cookie_secure=False, initial_admin="chef")
    with caplog.at_level("WARNING", logger="uvicorn.error"), build_app(settings):
        pass
    assert "Erstes Admin-Konto 'chef' angelegt. Passwort: " in caplog.text
