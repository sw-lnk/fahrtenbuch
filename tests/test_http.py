"""Plain HTTP endpoints: login, logout and CSV export."""

from __future__ import annotations

from fahrtenbuch import service

from .conftest import PASSWORD
from .test_service import NOW, START


def test_login_sets_cookie_and_redirects(http):
    r = http().post(
        "/login",
        data={"username": "fahrer", "password": PASSWORD, "next": "/v/1"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/v/1"
    cookie = r.headers["set-cookie"].lower()
    assert "fb_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie


def test_wrong_password_and_throttle(http):
    c = http()
    for _ in range(5):
        r = c.post(
            "/login", data={"username": "fahrer", "password": "falsch"}, follow_redirects=False
        )
        assert r.status_code == 303 and "error=invalid" in r.headers["location"]
    r = c.post("/login", data={"username": "fahrer", "password": PASSWORD}, follow_redirects=False)
    assert "error=blocked" in r.headers["location"]
    assert "set-cookie" not in r.headers


def test_open_redirect_blocked(http):
    r = http().post(
        "/login",
        data={"username": "fahrer", "password": PASSWORD, "next": "//evil.example"},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/"


def test_logout_ends_session(http, conn):
    c = http("fahrer")
    token = c.cookies.get("fb_session")
    r = c.post("/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert service.load_user(conn, token) is None


def test_csv_export(http, conn, users):
    service.start_trip(conn, users("fahrer"), 1, START, now=NOW)
    r = http("fuehrer").get("/trips/export.csv")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Fahrzeug;Kennzeichen;Einheit;Beginn")
    assert "Einheit Nord" in text
    assert "30.11.2026 10:00" in text and "Wache Nord" in text
    assert "Wache Nord" not in http("fuehrer").get("/trips/export.csv?date_from=2026-12-01").text


def test_csv_export_permissions(http, conn, users):
    service.start_trip(conn, users("fahrer"), 1, {**START, "destination": "Nord-Ziel"}, now=NOW)
    service.start_trip(
        conn, users("sued"), 2, {**START, "start_km": "5000", "destination": "Süd-Ziel"}, now=NOW
    )
    for name in ("fahrer", "sued", "beide"):
        assert http(name).get("/trips/export.csv").status_code == 403
    text = http("fuehrer").get("/trips/export.csv").content.decode("utf-8-sig")
    assert "Nord-Ziel" in text and "Süd-Ziel" not in text
    text = http("admin").get("/trips/export.csv").content.decode("utf-8-sig")
    assert "Nord-Ziel" in text and "Süd-Ziel" in text
    r = http().get("/trips/export.csv", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
