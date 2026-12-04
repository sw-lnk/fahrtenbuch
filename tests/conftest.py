"""Test fixtures. All names and data are fictitious."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AsyncExitStack, contextmanager

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from nicegui import Client, core
from nicegui.testing.general import nicegui_reset_globals
from nicegui.testing.user import User

from fahrtenbuch import auth, db, repo, service
from fahrtenbuch.main import SESSION_COOKIE, create_app
from fahrtenbuch.settings import Settings

PASSWORD = "geheim-12345"
NOW = "2026-01-01T00:00"


@contextmanager
def build_app(settings: Settings) -> Iterator[FastAPI]:
    """create_app() in a fresh NiceGUI state (NiceGUI keeps pages and routes globally)."""
    with nicegui_reset_globals():
        # The reset leaves a pseudo "script" client behind, which ui.run_with() rejects.
        if core.script_client is not None:
            core.script_client.__exit__(None, None, None)
        core.script_mode = False
        core.script_client = None
        try:
            yield create_app(settings)
        finally:
            Client.instances.clear()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, cookie_secure=False)


@pytest.fixture
def app(settings, monkeypatch):
    monkeypatch.setenv("NICEGUI_USER_SIMULATION", "true")
    with build_app(settings) as application:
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
        yield application


@pytest.fixture
def conn(settings, app):
    c = db.connect(settings.db_path)
    yield c
    c.close()


def session_token(conn, username: str) -> str:
    user = repo.get_user_by_username(conn, username)
    return auth.create_session(conn, user["id"], 1)


@pytest.fixture
def users(conn):
    """users("fahrer") -> user dict for calling service functions, as the web layer loads it."""
    return lambda username: service.load_user(conn, session_token(conn, username))


@pytest.fixture
def http(app, conn):
    """http("fahrer") -> TestClient with a valid session cookie; http() -> anonymous."""

    def make(username: str | None = None) -> TestClient:
        client = TestClient(app)
        if username:
            client.cookies.set(SESSION_COOKIE, session_token(conn, username))
        return client

    return make


@pytest.fixture
async def ui_user(app, conn):
    """await ui_user("fahrer") -> simulated browser (NiceGUI User) logged in as that user."""
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(app.router.lifespan_context(app))

        async def make(username: str | None = None) -> User:
            client = await stack.enter_async_context(
                httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url="http://test")
            )
            if username:
                client.cookies.set(SESSION_COOKIE, session_token(conn, username))
            return User(client)

        yield make
