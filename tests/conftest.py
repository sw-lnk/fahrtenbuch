"""Test fixtures. All names and data are fictitious."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fahrtenbuch import auth, db, repo
from fahrtenbuch.main import create_app
from fahrtenbuch.settings import Settings

PASSWORD = "geheim-12345"
NOW = "2026-01-01T00:00"


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, cookie_secure=False)


@pytest.fixture
def app(settings):
    application = create_app(settings)
    conn = db.connect(settings.db_path)
    pw = auth.hash_password(PASSWORD)
    north = repo.create_unit(conn, "Einheit Nord", NOW)  # id 1
    south = repo.create_unit(conn, "Einheit Süd", NOW)  # id 2
    repo.create_user(conn, "admin", "Anna Admin", pw, True, NOW)  # id 1, no unit
    driver = repo.create_user(conn, "fahrer", "Max Muster", pw, False, NOW)  # id 2
    other = repo.create_user(conn, "sued", "Sven Süd", pw, False, NOW)  # id 3
    both = repo.create_user(conn, "beide", "Berta Beide", pw, False, NOW)  # id 4
    repo.set_user_units(conn, driver, [north])
    repo.set_user_units(conn, other, [south])
    repo.set_user_units(conn, both, [north, south])
    leader = repo.create_user(conn, "fuehrer", "Frieda Führer", pw, False, NOW)  # id 5
    repo.set_user_units(conn, leader, [south], leader_unit_ids=[north])
    repo.create_vehicle(conn, "HLF 20", "XX-FW 1", 10000, NOW, north)  # id 1
    repo.create_vehicle(conn, "TLF 3000", "XX-FW 2", 5000, NOW, south)  # id 2
    repo.create_vehicle(conn, "MTF", "XX-FW 3", 100, NOW, None)  # id 3, no unit
    conn.close()
    return application


@pytest.fixture
def conn(settings, app):
    c = db.connect(settings.db_path)
    yield c
    c.close()


def login(client: TestClient, username: str) -> TestClient:
    r = client.post(
        "/login",
        data={"username": username, "password": PASSWORD, "next": "/"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    return client


@pytest.fixture
def driver(app):
    return login(TestClient(app), "fahrer")


@pytest.fixture
def south_user(app):
    return login(TestClient(app), "sued")


@pytest.fixture
def both_user(app):
    return login(TestClient(app), "beide")


@pytest.fixture
def leader(app):
    """Leads Einheit Nord, plain member of Einheit Süd."""
    return login(TestClient(app), "fuehrer")


@pytest.fixture
def admin(app):
    return login(TestClient(app), "admin")
