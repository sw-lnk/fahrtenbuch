"""Application factory: FastAPI for plain HTTP endpoints, NiceGUI for the pages.

Start: uvicorn --factory fahrtenbuch.main:create_app

Plain HTTP (no websocket) stays for everything that sets cookies or returns files:
login, logout, CSV export and the health check. All pages are NiceGUI (see pages.py).
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import date
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from nicegui import ui

from . import auth, db, pages, repo, service
from .settings import Settings
from .timeutil import fmt_dt, now_local

SESSION_COOKIE = pages.SESSION_COOKIE
log = logging.getLogger("uvicorn.error")  # shown in the uvicorn log / journal


def create_initial_admin(settings: Settings) -> None:
    conn = db.connect(settings.db_path)
    try:
        password = service.create_initial_admin(
            conn, settings.initial_admin, now=now_local(settings)
        )
    finally:
        conn.close()
    if password:
        log.warning(
            "Erstes Admin-Konto '%s' angelegt. Passwort: %s "
            "(nach der Anmeldung unter 'Mein Konto' ändern)",
            settings.initial_admin,
            password,
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    db.init_db(settings.db_path)
    create_initial_admin(settings)

    app = FastAPI(title="Fahrtenbuch", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    throttle = auth.LoginThrottle()

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        # Reject oversized bodies early; all forms are small (no uploads).
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > settings.max_body_bytes:
            return Response("Anfrage zu groß.", status_code=413, media_type="text/plain")
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if not request.url.path.startswith("/_nicegui"):
            # Pages contain personal data: never cache them (NiceGUI's own assets may be cached).
            response.headers.setdefault("Cache-Control", "no-store")
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> Response:
        conn = db.connect(settings.db_path)
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        return Response("ok", media_type="text/plain")

    # --- login / logout (plain HTTP, because they set the httponly cookie) -------

    @app.post("/login")
    async def login(request: Request) -> Response:
        form = await request.form()
        username = form.get("username")
        username = username.strip() if isinstance(username, str) else ""
        password = form.get("password")
        password = password if isinstance(password, str) else ""
        nxt = form.get("next")
        nxt = service.safe_next(nxt if isinstance(nxt, str) else "/")
        back = f"/login?next={quote(nxt)}"
        ip = request.client.host if request.client else "?"
        key = f"{ip}|{username.lower()}"
        if throttle.is_blocked(key):
            return RedirectResponse(back + "&error=blocked", status_code=303)
        conn = db.connect(settings.db_path)
        try:
            user = repo.get_user_by_username(conn, username) if username else None
            valid = auth.verify_password(
                password, user["password_hash"] if user else auth.DUMMY_HASH
            )
            if user is None or not user["active"] or not valid:
                throttle.register_failure(key)
                return RedirectResponse(back + "&error=invalid", status_code=303)
            throttle.reset(key)
            token = auth.create_session(conn, user["id"], settings.session_days)
        finally:
            conn.close()
        response = RedirectResponse(nxt, status_code=303)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=settings.session_days * 86400,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
        )
        return response

    @app.post("/logout")
    def logout(request: Request) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            conn = db.connect(settings.db_path)
            try:
                auth.delete_session(conn, token)
            finally:
                conn.close()
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE)
        return response

    # --- CSV export (file download) ------------------------------------------------

    @app.get("/trips/export.csv")
    def export_csv(
        request: Request, vehicle: str = "", date_from: str = "", date_to: str = ""
    ) -> Response:
        conn = db.connect(settings.db_path)
        try:
            user = service.load_user(conn, request.cookies.get(SESSION_COOKIE))
            if user is None:
                return RedirectResponse("/login?next=/trips", status_code=303)
            try:
                rows = service.list_trips(conn, user, vehicle, date_from, date_to, limit=None)
            except service.Forbidden as exc:
                return Response(str(exc), status_code=403, media_type="text/plain")
        finally:
            conn.close()
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(
            [
                "Fahrzeug",
                "Kennzeichen",
                "Einheit",
                "Beginn",
                "Ende",
                "Fahrtziel",
                "Grund",
                "km Start",
                "km Ende",
                "gefahrene km",
                "Fahrer",
            ]
        )
        for r in reversed(rows):  # chronological order like the paper logbook
            writer.writerow(
                [
                    r["call_sign"],
                    r["plate"],
                    r["unit_name"] or "",
                    fmt_dt(r["start_time"]),
                    fmt_dt(r["end_time"]) if r["end_time"] else "",
                    r["destination"],
                    r["reason"],
                    r["start_km"],
                    "" if r["end_km"] is None else r["end_km"],
                    "" if r["distance"] is None else r["distance"],
                    r["driver_name"],
                ]
            )
        filename = f"fahrtenbuch_{date.today().isoformat()}.csv"
        return Response(
            buf.getvalue().encode("utf-8-sig"),  # BOM: LibreOffice/Excel detect UTF-8
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # --- NiceGUI pages -------------------------------------------------------------

    pages.register(settings)
    ui.run_with(
        app,
        title="Fahrtenbuch",
        favicon="🚒",
        language="de",
        # Phones often lose the connection briefly (tunnel, standby): keep the page state.
        reconnect_timeout=30.0,
        show_welcome_message=False,
    )
    return app
