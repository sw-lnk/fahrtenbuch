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


def test_throttle_per_ip_across_usernames(http):
    """One IP may not try a password against arbitrarily many accounts (spraying)."""
    c = http()
    for i in range(20):
        r = c.post(
            "/login",
            data={"username": f"gibt-es-nicht-{i}", "password": "x"},
            follow_redirects=False,
        )
        assert "error=invalid" in r.headers["location"]
    r = c.post("/login", data={"username": "fahrer", "password": PASSWORD}, follow_redirects=False)
    assert "error=blocked" in r.headers["location"]


async def test_login_hashing_does_not_block_event_loop(app):
    import asyncio
    import time

    import httpx

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        logins = [c.post("/login", data={"username": f"x{i}", "password": "y"}) for i in range(16)]

        async def health():
            await asyncio.sleep(0.05)  # hashing is in progress by now
            t = time.perf_counter()
            r = await c.get("/healthz")
            return r.status_code, time.perf_counter() - t

        *_, (status, latency) = await asyncio.gather(*logins, health())
    assert status == 200 and latency < 0.3, latency


def test_post_from_foreign_site_is_rejected(http):
    c = http()
    for headers in ({"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
        r = c.post("/logout", headers=headers, follow_redirects=False)
        assert r.status_code == 403
        r = c.post(
            "/login",
            data={"username": "fahrer", "password": PASSWORD},
            headers=headers,
            follow_redirects=False,
        )
        assert r.status_code == 403
    # the own origin is fine
    for origin in ("http://testserver",):
        r = c.post(
            "/login",
            data={"username": "fahrer", "password": PASSWORD},
            headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert r.status_code == 303 and "error" not in r.headers["location"], origin


def test_csv_neutralises_formulas(http, conn, users):
    values = {**START, "destination": '=HYPERLINK("https://x";"a")', "reason": "+1"}
    service.start_trip(conn, users("fahrer"), 1, values, now=NOW)
    text = http("admin").get("/trips/export.csv").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and ";'+1;" in text
    assert ";=HYPERLINK" not in text


def test_origin_of_base_url_is_accepted(tmp_path):
    """Behind a proxy that rewrites Host, the FB_BASE_URL origin must still work."""
    from starlette.requests import Request

    from fahrtenbuch.main import is_cross_site
    from fahrtenbuch.settings import Settings

    def req(origin):
        headers = [(b"host", b"10.0.0.5:8000"), (b"origin", origin.encode())]
        return Request({"type": "http", "method": "POST", "headers": headers})

    s = Settings(data_dir=tmp_path, base_url="https://fahrtenbuch.example.de")
    assert not is_cross_site(req("https://fahrtenbuch.example.de"), s)
    assert not is_cross_site(req("http://10.0.0.5:8000"), s)
    assert is_cross_site(req("https://evil.example"), s)
