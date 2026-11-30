"""Tests for operation behind a reverse proxy: health check, limits, headers, backup."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from fahrtenbuch import cli
from fahrtenbuch.main import create_app
from fahrtenbuch.settings import Settings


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


def test_hsts_only_with_secure_cookie(tmp_path, app):
    assert "strict-transport-security" not in TestClient(app).get("/login").headers
    secure_app = create_app(Settings(data_dir=tmp_path / "s", cookie_secure=True))
    r = TestClient(secure_app, base_url="https://testserver").get("/login")
    assert r.headers["strict-transport-security"] == "max-age=31536000"


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("FB_HOST", "0.0.0.0")
    monkeypatch.setenv("FB_PORT", "8080")
    monkeypatch.setenv("FB_FORWARDED_ALLOW_IPS", "100.92.0.7")
    s = Settings.from_env()
    assert (s.host, s.port, s.forwarded_allow_ips) == ("0.0.0.0", 8080, "100.92.0.7")


def test_settings_default_trusts_only_localhost(monkeypatch):
    monkeypatch.delenv("FB_FORWARDED_ALLOW_IPS", raising=False)
    monkeypatch.delenv("FB_HOST", raising=False)
    s = Settings.from_env()
    assert s.forwarded_allow_ips == "127.0.0.1"
    assert s.host == "127.0.0.1"


def test_backup_command(settings, app, monkeypatch, tmp_path):
    monkeypatch.setenv("FB_DATA_DIR", str(settings.data_dir))
    target = tmp_path / "backup.sqlite3"
    assert cli.main(["backup", str(target)]) == 0
    conn = sqlite3.connect(target)
    assert conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] == 3
    conn.close()
    # never overwrite an existing backup
    assert cli.main(["backup", str(target)]) == 1
