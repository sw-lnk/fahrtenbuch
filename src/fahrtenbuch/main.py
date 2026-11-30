"""FastAPI application: routes and request handling.

Start: uvicorn --factory fahrtenbuch.main:create_app
"""

import csv
import io
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

import qrcode
import qrcode.image.svg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import FormData
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, db, repo
from .settings import Settings
from .timeutil import MINUTE_FMT, fmt_dt, fmt_km, now_local

SESSION_COOKIE = "fb_session"
PKG_DIR = Path(__file__).parent
LARGE_TRIP_KM = 1000
MAX_KM = 9_999_999
USERNAME_RE = re.compile(r"^[a-z0-9._-]{2,40}$")

OK_MESSAGES = {
    "started": "Fahrt gestartet. Gute Fahrt!",
    "ended": "Fahrt beendet und gespeichert.",
    "corrected": "Korrektur gespeichert.",
    "password": "Passwort geändert.",
    "saved": "Gespeichert.",
    "member_added": "Benutzer wurde für die Einheit freigeschaltet.",
    "member_removed": "Benutzer wurde aus der Einheit entfernt.",
    "user_created": "Benutzer angelegt und der Einheit zugeordnet.",
}


class LoginRequired(Exception):
    def __init__(self, next_path: str) -> None:
        self.next_path = next_path


class FormError(ValueError):
    """Validation error with a message meant for the user."""


# --- form helpers ------------------------------------------------------------


def form_str(form: FormData, key: str) -> str:
    value = form.get(key)
    return value.strip() if isinstance(value, str) else ""


def required(value: str, label: str, max_len: int = 200) -> str:
    if not value:
        raise FormError(f"Bitte „{label}“ angeben.")
    if len(value) > max_len:
        raise FormError(f"„{label}“ ist zu lang (max. {max_len} Zeichen).")
    return value


def parse_km(value: str, label: str = "Kilometerstand") -> int:
    cleaned = re.sub(r"[.\s']", "", value)  # allow "12.345" and "12 345"
    if not cleaned.isdigit():
        raise FormError(f"Bitte „{label}“ als ganze Zahl angeben.")
    km = int(cleaned)
    if km > MAX_KM:
        raise FormError(f"„{label}“ ist unplausibel groß.")
    return km


def parse_dt(value: str, label: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime(MINUTE_FMT)
    except ValueError as exc:
        raise FormError(f"Bitte „{label}“ als Datum und Uhrzeit angeben.") from exc


def parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def safe_next(value: str) -> str:
    """Only allow local redirect targets."""
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


def form_ids(form: FormData, key: str) -> list[int]:
    """All integer values of a multi-value field (e.g. checkboxes)."""
    return [int(v) for v in form.getlist(key) if isinstance(v, str) and v.isdigit()]


# --- application -------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    db.init_db(settings.db_path)

    app = FastAPI(title="Fahrtenbuch", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    templates = Jinja2Templates(directory=PKG_DIR / "templates")
    templates.env.filters["dt"] = fmt_dt
    templates.env.filters["km"] = fmt_km
    app.mount("/static", StaticFiles(directory=PKG_DIR / "static"), name="static")
    throttle = auth.LoginThrottle()

    def now() -> str:
        return now_local(settings)

    def get_conn():
        conn = db.connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    Conn = Annotated[sqlite3.Connection, Depends(get_conn)]

    def current_user(request: Request, conn: Conn) -> dict[str, Any]:
        token = request.cookies.get(SESSION_COOKIE)
        row = auth.user_for_token(conn, token) if token else None
        if row is None:
            raise LoginRequired(request.url.path)
        user = dict(row)
        # Units this user may manage and export: all for admins, led units for leaders.
        user["led_unit_ids"] = (
            [u["id"] for u in repo.list_units(conn)]
            if user["is_admin"]
            else repo.led_unit_ids(conn, user["id"])
        )
        return user

    User = Annotated[dict[str, Any], Depends(current_user)]

    def admin_user(user: User) -> sqlite3.Row:
        if not user["is_admin"]:
            raise HTTPException(403, "Diese Seite ist nur für Administratoren.")
        return user

    Admin = Annotated[sqlite3.Row, Depends(admin_user)]

    def leader_user(user: User) -> dict[str, Any]:
        if not user["is_admin"] and not user["led_unit_ids"]:
            raise HTTPException(403, "Diese Seite ist nur für Einheitsführer und Admins.")
        return user

    Leader = Annotated[dict[str, Any], Depends(leader_user)]

    def overview_units(user: dict[str, Any]) -> list[int] | None:
        """Units whose full trip history the user may list and export; None = all (admins).

        Plain members only see the latest trip per vehicle (dashboard).
        """
        if user["is_admin"]:
            return None
        if not user["led_unit_ids"]:
            raise HTTPException(403, "Die Fahrtenübersicht ist nur für Admins und Einheitsführer.")
        return user["led_unit_ids"]

    def visible_units(conn: sqlite3.Connection, user: sqlite3.Row) -> list[int] | None:
        """Unit ids the user may see; None = all (admins)."""
        if user["is_admin"]:
            return None
        return repo.user_unit_ids(conn, user["id"])

    def can_see_unit(conn: sqlite3.Connection, user: sqlite3.Row, unit_id: int | None) -> bool:
        units = visible_units(conn, user)
        return units is None or unit_id in units

    def render(
        request: Request, name: str, user: Any, status_code: int = 200, **ctx: Any
    ) -> Response:
        response = templates.TemplateResponse(
            request, name, {"user": user, **ctx}, status_code=status_code
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(LoginRequired)
    async def _login_redirect(request: Request, exc: LoginRequired) -> Response:
        return RedirectResponse(f"/login?next={quote(exc.next_path)}", status_code=303)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> Response:
        return render(request, "error.html", None, exc.status_code, message=exc.detail)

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
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz(conn: Conn) -> Response:
        conn.execute("SELECT 1").fetchone()
        return Response("ok", media_type="text/plain")

    # --- login ---------------------------------------------------------------

    @app.get("/login")
    def login_form(request: Request, next: str = "/") -> Response:
        return render(request, "login.html", None, next=safe_next(next))

    @app.post("/login")
    async def login(request: Request, conn: Conn) -> Response:
        form = await request.form()
        username = form_str(form, "username")
        password = form.get("password")
        password = password if isinstance(password, str) else ""
        nxt = safe_next(form_str(form, "next"))
        ip = request.client.host if request.client else "?"
        key = f"{ip}|{username.lower()}"
        if throttle.is_blocked(key):
            return render(
                request,
                "login.html",
                None,
                429,
                next=nxt,
                error="Zu viele Fehlversuche. Bitte in einigen Minuten erneut versuchen.",
            )
        user = repo.get_user_by_username(conn, username) if username else None
        valid = auth.verify_password(password, user["password_hash"] if user else auth.DUMMY_HASH)
        if user is None or not user["active"] or not valid:
            throttle.register_failure(key)
            return render(
                request,
                "login.html",
                None,
                401,
                next=nxt,
                username=username,
                error="Benutzername oder Passwort falsch.",
            )
        throttle.reset(key)
        token = auth.create_session(conn, user["id"], settings.session_days)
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
    def logout(request: Request, conn: Conn) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            auth.delete_session(conn, token)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE)
        return response

    # --- dashboard and vehicles ----------------------------------------------

    @app.get("/")
    def dashboard(request: Request, conn: Conn, user: User, ok: str = "") -> Response:
        return render(
            request,
            "dashboard.html",
            user,
            vehicles=repo.list_vehicles(conn, unit_ids=visible_units(conn, user)),
            recent=repo.latest_trips(conn, unit_ids=visible_units(conn, user)),
            ok=OK_MESSAGES.get(ok),
        )

    def active_vehicle(conn: sqlite3.Connection, user: sqlite3.Row, vehicle_id: int) -> sqlite3.Row:
        vehicle = repo.get_vehicle(conn, vehicle_id)
        # Vehicles of other units answer like missing ones (no information leak).
        if (
            vehicle is None
            or not vehicle["active"]
            or not can_see_unit(conn, user, vehicle["unit_id"])
        ):
            raise HTTPException(404, "Fahrzeug nicht gefunden oder außer Dienst.")
        return vehicle

    def drivers_for(
        conn: sqlite3.Connection, user: sqlite3.Row, vehicle: sqlite3.Row
    ) -> list[sqlite3.Row]:
        """Possible drivers: active members of the vehicle's unit plus the current user."""
        drivers = repo.list_unit_members(conn, vehicle["unit_id"])
        if all(d["id"] != user["id"] for d in drivers):
            drivers = sorted([*drivers, user], key=lambda d: d["full_name"].lower())
        return drivers

    def render_vehicle(
        request: Request,
        conn: sqlite3.Connection,
        user: sqlite3.Row,
        vehicle: sqlite3.Row,
        *,
        values: dict[str, str] | None = None,
        error: str | None = None,
        warning: str | None = None,
        status_code: int = 200,
    ) -> Response:
        return render(
            request,
            "vehicle.html",
            user,
            status_code,
            vehicle=vehicle,
            trip=repo.open_trip(conn, vehicle["id"]),
            last_km=repo.last_km(conn, vehicle["id"]),
            drivers=drivers_for(conn, user, vehicle),
            now=now(),
            values=values or {},
            error=error,
            warning=warning,
        )

    @app.get("/v/{vehicle_id}")
    def vehicle_page(request: Request, vehicle_id: int, conn: Conn, user: User) -> Response:
        return render_vehicle(request, conn, user, active_vehicle(conn, user, vehicle_id))

    def parse_driver(value: str, default_id: int, allowed: list[sqlite3.Row]) -> int:
        if not value:
            return default_id
        if not value.isdigit() or int(value) not in {d["id"] for d in allowed}:
            raise FormError("Bitte einen gültigen Fahrer auswählen.")
        return int(value)

    @app.post("/v/{vehicle_id}/start")
    async def start_trip(request: Request, vehicle_id: int, conn: Conn, user: User) -> Response:
        vehicle = active_vehicle(conn, user, vehicle_id)
        form = await request.form()
        keys = ("start_time", "start_km", "destination", "reason", "driver_id")
        values = {k: form_str(form, k) for k in keys}
        try:
            if repo.open_trip(conn, vehicle_id):
                raise FormError("Für dieses Fahrzeug läuft bereits eine Fahrt.")
            start_time = parse_dt(values["start_time"], "Beginn")
            start_km = parse_km(values["start_km"], "km-Stand Start")
            destination = required(values["destination"], "Fahrtziel")
            reason = required(values["reason"], "Grund der Fahrt")
            driver_id = parse_driver(
                values["driver_id"], user["id"], drivers_for(conn, user, vehicle)
            )
        except FormError as exc:
            return render_vehicle(
                request, conn, user, vehicle, values=values, error=str(exc), status_code=400
            )

        last = repo.last_km(conn, vehicle_id)
        if start_km != last and not form.get("confirm"):
            if start_km < last:
                warning = (
                    f"Der km-Stand ist kleiner als der zuletzt erfasste ({fmt_km(last)} km). "
                    "Bitte Eingabe prüfen."
                )
            else:
                warning = (
                    f"Seit dem zuletzt erfassten Stand ({fmt_km(last)} km) fehlen "
                    f"{fmt_km(start_km - last)} km. Wurde eine Fahrt nicht eingetragen?"
                )
            return render_vehicle(
                request, conn, user, vehicle, values=values, warning=warning, status_code=409
            )
        try:
            repo.start_trip(
                conn,
                vehicle_id=vehicle_id,
                driver_id=driver_id,
                start_time=start_time,
                start_km=start_km,
                destination=destination,
                reason=reason,
                created_by=user["id"],
                now=now(),
            )
        except sqlite3.IntegrityError:
            return render_vehicle(
                request,
                conn,
                user,
                vehicle,
                values=values,
                error="Für dieses Fahrzeug wurde gerade eine Fahrt gestartet.",
                status_code=409,
            )
        return RedirectResponse("/?ok=started", status_code=303)

    @app.post("/v/{vehicle_id}/end")
    async def end_trip(request: Request, vehicle_id: int, conn: Conn, user: User) -> Response:
        vehicle = active_vehicle(conn, user, vehicle_id)
        form = await request.form()
        values = {k: form_str(form, k) for k in ("end_time", "end_km", "trip_id")}
        trip = repo.open_trip(conn, vehicle_id)
        try:
            if trip is None or str(trip["id"]) != values["trip_id"]:
                raise FormError("Diese Fahrt ist bereits beendet oder wurde geändert.")
            end_time = parse_dt(values["end_time"], "Ende")
            end_km = parse_km(values["end_km"], "km-Stand Ende")
            if end_time < trip["start_time"]:
                raise FormError("Das Fahrtende liegt vor dem Fahrtbeginn.")
            if end_km < trip["start_km"]:
                raise FormError(
                    f"Der km-Stand Ende ist kleiner als der km-Stand Start "
                    f"({fmt_km(trip['start_km'])} km)."
                )
        except FormError as exc:
            return render_vehicle(
                request, conn, user, vehicle, values=values, error=str(exc), status_code=400
            )
        distance = end_km - trip["start_km"]
        if distance > LARGE_TRIP_KM and not form.get("confirm"):
            warning = f"Die Fahrt wäre {fmt_km(distance)} km lang. Bitte Eingabe prüfen."
            return render_vehicle(
                request, conn, user, vehicle, values=values, warning=warning, status_code=409
            )
        repo.end_trip(
            conn,
            trip["id"],
            end_time=end_time,
            end_km=end_km,
            closed_by=user["id"],
        )
        return RedirectResponse("/?ok=ended", status_code=303)

    # --- trips -----------------------------------------------------------------

    def trip_filter(vehicle: str, date_from: str, date_to: str) -> dict[str, Any]:
        d_from, d_to = parse_date(date_from), parse_date(date_to)
        return {
            "vehicle_id": int(vehicle) if vehicle.isdigit() else None,
            "date_from": d_from.isoformat() if d_from else None,
            "date_to_exclusive": (d_to + timedelta(days=1)).isoformat() if d_to else None,
        }

    @app.get("/trips")
    def trips(
        request: Request,
        conn: Conn,
        user: User,
        vehicle: str = "",
        date_from: str = "",
        date_to: str = "",
    ) -> Response:
        units = overview_units(user)
        rows = repo.list_trips(
            conn, **trip_filter(vehicle, date_from, date_to), unit_ids=units, limit=500
        )
        return render(
            request,
            "trips.html",
            user,
            trips=rows,
            vehicles=repo.list_vehicles(conn, active_only=False, unit_ids=units),
            filters={"vehicle": vehicle, "date_from": date_from, "date_to": date_to},
            total_km=sum(r["distance"] or 0 for r in rows),
        )

    @app.get("/trips/export.csv")
    def export_csv(
        conn: Conn, user: User, vehicle: str = "", date_from: str = "", date_to: str = ""
    ) -> Response:
        rows = repo.list_trips(
            conn, **trip_filter(vehicle, date_from, date_to), unit_ids=overview_units(user)
        )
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

    def existing_trip(conn: sqlite3.Connection, user: sqlite3.Row, trip_id: int) -> sqlite3.Row:
        trip = repo.get_trip(conn, trip_id)
        if trip is None or not can_view_trip(conn, user, trip):
            raise HTTPException(404, "Fahrt nicht gefunden.")
        return trip

    def can_view_trip(conn: sqlite3.Connection, user: dict[str, Any], trip: sqlite3.Row) -> bool:
        """Admins and leaders of the unit: every trip. Members: only the vehicle's latest."""
        if user["is_admin"] or trip["unit_id"] in user["led_unit_ids"]:
            return True
        return can_see_unit(conn, user, trip["unit_id"]) and repo.is_latest_trip(
            conn, trip["id"], trip["vehicle_id"]
        )

    def correction_drivers(conn: sqlite3.Connection, trip: sqlite3.Row) -> list[sqlite3.Row]:
        """Active users plus the trip's current driver (who may be deactivated meanwhile)."""
        return [u for u in repo.list_users(conn) if u["active"] or u["id"] == trip["driver_id"]]

    def render_trip(request, conn, user, trip, error=None, ok=None, status_code=200) -> Response:
        return render(
            request,
            "trip_detail.html",
            user,
            status_code,
            trip=trip,
            changes=repo.trip_changes(conn, trip["id"]),
            field_labels=repo.CORRECTABLE_FIELDS,
            drivers=correction_drivers(conn, trip),
            error=error,
            ok=ok,
        )

    @app.get("/trips/{trip_id}")
    def trip_detail(
        request: Request, trip_id: int, conn: Conn, user: User, ok: str = ""
    ) -> Response:
        return render_trip(
            request, conn, user, existing_trip(conn, user, trip_id), ok=OK_MESSAGES.get(ok)
        )

    @app.post("/trips/{trip_id}/correct")
    async def correct_trip(request: Request, trip_id: int, conn: Conn, admin: Admin) -> Response:
        trip = existing_trip(conn, admin, trip_id)
        form = await request.form()
        is_open = trip["end_time"] is None
        try:
            note = required(form_str(form, "note"), "Begründung der Korrektur", 500)
            new: dict[str, Any] = {
                "start_time": parse_dt(form_str(form, "start_time"), "Beginn"),
                "start_km": parse_km(form_str(form, "start_km"), "km Start"),
                "destination": required(form_str(form, "destination"), "Fahrtziel"),
                "reason": required(form_str(form, "reason"), "Grund"),
                "driver_id": parse_driver(
                    form_str(form, "driver_id"), trip["driver_id"], correction_drivers(conn, trip)
                ),
            }
            if not is_open:
                new["end_time"] = parse_dt(form_str(form, "end_time"), "Ende")
                new["end_km"] = parse_km(form_str(form, "end_km"), "km Ende")
                if new["end_km"] < new["start_km"]:
                    raise FormError("km Ende muss größer oder gleich km Start sein.")
                if new["end_time"] < new["start_time"]:
                    raise FormError("Das Ende liegt vor dem Beginn.")
        except FormError as exc:
            return render_trip(request, conn, admin, trip, error=str(exc), status_code=400)
        changes = {f: (trip[f], v) for f, v in new.items() if trip[f] != v}
        if not changes:
            return render_trip(
                request, conn, admin, trip, error="Es wurde nichts geändert.", status_code=400
            )
        repo.correct_trip(conn, trip_id, changes, changed_by=admin["id"], note=note, now=now())
        return RedirectResponse(f"/trips/{trip_id}?ok=corrected", status_code=303)

    # --- own account -----------------------------------------------------------

    @app.get("/account")
    def account(request: Request, user: User, ok: str = "") -> Response:
        return render(request, "account.html", user, ok=OK_MESSAGES.get(ok))

    @app.post("/account/password")
    async def change_password(request: Request, conn: Conn, user: User) -> Response:
        form = await request.form()
        current = form.get("current") if isinstance(form.get("current"), str) else ""
        new = form.get("new") if isinstance(form.get("new"), str) else ""
        repeat = form.get("repeat") if isinstance(form.get("repeat"), str) else ""
        error = None
        if not auth.verify_password(current, user["password_hash"]):
            error = "Das aktuelle Passwort ist falsch."
        elif len(new) < auth.MIN_PASSWORD_LENGTH:
            error = f"Das neue Passwort braucht mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen."
        elif new != repeat:
            error = "Die neuen Passwörter stimmen nicht überein."
        if error:
            return render(request, "account.html", user, 400, error=error)
        repo.set_password(conn, user["id"], auth.hash_password(new))
        # Log out other devices, keep the current session.
        token = request.cookies.get(SESSION_COOKIE, "")
        auth.delete_user_sessions(conn, user["id"])
        new_token = auth.create_session(conn, user["id"], settings.session_days)
        response = RedirectResponse("/account?ok=password", status_code=303)
        if token:
            response.set_cookie(
                SESSION_COOKIE,
                new_token,
                max_age=settings.session_days * 86400,
                httponly=True,
                secure=settings.cookie_secure,
                samesite="lax",
            )
        return response

    # --- administration --------------------------------------------------------

    def render_admin(request, conn, admin, error=None, ok=None, status_code=200) -> Response:
        return render(
            request,
            "admin.html",
            admin,
            status_code,
            users=repo.list_users(conn),
            units=repo.list_units(conn),
            vehicles=repo.list_vehicles(conn, active_only=False),
            error=error,
            ok=ok,
            min_pw=auth.MIN_PASSWORD_LENGTH,
        )

    @app.get("/admin")
    def admin_page(request: Request, conn: Conn, admin: Admin, ok: str = "") -> Response:
        return render_admin(request, conn, admin, ok=OK_MESSAGES.get(ok))

    def parse_unit(conn: sqlite3.Connection, value: str) -> int | None:
        if not value:
            return None
        if not value.isdigit() or repo.get_unit(conn, int(value)) is None:
            raise FormError("Bitte eine gültige Einheit auswählen.")
        return int(value)

    def parse_unit_ids(
        conn: sqlite3.Connection, form: FormData, key: str = "unit_ids"
    ) -> list[int]:
        known = {u["id"] for u in repo.list_units(conn)}
        ids = form_ids(form, key)
        if not set(ids) <= known:
            raise FormError("Unbekannte Einheit ausgewählt.")
        return ids

    # units

    def parse_unit_name(conn: sqlite3.Connection, form: FormData, unit_id: int | None) -> str:
        name = required(form_str(form, "name"), "Name der Einheit", 80)
        other = repo.get_unit_by_name(conn, name)
        if other is not None and other["id"] != unit_id:
            raise FormError("Eine Einheit mit diesem Namen gibt es schon.")
        return name

    @app.post("/admin/units")
    async def admin_create_unit(request: Request, conn: Conn, admin: Admin) -> Response:
        form = await request.form()
        try:
            name = parse_unit_name(conn, form, None)
        except FormError as exc:
            return render_admin(request, conn, admin, error=str(exc), status_code=400)
        repo.create_unit(conn, name, now())
        return RedirectResponse("/admin?ok=saved", status_code=303)

    @app.post("/admin/units/{unit_id}")
    async def admin_rename_unit(
        request: Request, unit_id: int, conn: Conn, admin: Admin
    ) -> Response:
        if repo.get_unit(conn, unit_id) is None:
            raise HTTPException(404, "Einheit nicht gefunden.")
        form = await request.form()
        try:
            name = parse_unit_name(conn, form, unit_id)
        except FormError as exc:
            return render_admin(request, conn, admin, error=str(exc), status_code=400)
        repo.rename_unit(conn, unit_id, name)
        return RedirectResponse("/admin?ok=saved", status_code=303)

    # users

    def parse_new_user(conn: sqlite3.Connection, form: FormData) -> tuple[str, str, str]:
        """Validate username, full name and start password of a new user."""
        username = form_str(form, "username").lower()
        full_name = form_str(form, "full_name")
        password = form.get("password") if isinstance(form.get("password"), str) else ""
        if not USERNAME_RE.match(username):
            raise FormError(
                "Benutzername: 2–40 Zeichen, nur a–z, 0–9, Punkt, Binde- und Unterstrich."
            )
        if not full_name or len(full_name) > 100:
            raise FormError("Bitte den vollen Namen angeben.")
        if len(password) < auth.MIN_PASSWORD_LENGTH:
            raise FormError(f"Das Passwort braucht mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen.")
        if repo.get_user_by_username(conn, username):
            raise FormError("Diesen Benutzernamen gibt es schon.")
        return username, full_name, password

    @app.post("/admin/users")
    async def admin_create_user(request: Request, conn: Conn, admin: Admin) -> Response:
        form = await request.form()
        try:
            username, full_name, password = parse_new_user(conn, form)
            unit_ids = parse_unit_ids(conn, form)
        except FormError as exc:
            return render_admin(request, conn, admin, error=str(exc), status_code=400)
        user_id = repo.create_user(
            conn,
            username,
            full_name,
            auth.hash_password(password),
            bool(form.get("is_admin")),
            now(),
        )
        repo.set_user_units(conn, user_id, unit_ids)
        return RedirectResponse("/admin?ok=saved", status_code=303)

    def existing_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row:
        target = repo.get_user(conn, user_id)
        if target is None:
            raise HTTPException(404, "Benutzer nicht gefunden.")
        return target

    def render_user_edit(request, conn, admin, target, values=None, error=None, status=200):
        return render(
            request,
            "user_edit.html",
            admin,
            status,
            target=target,
            values=values
            or {
                "full_name": target["full_name"],
                "is_admin": bool(target["is_admin"]),
                "unit_ids": repo.user_unit_ids(conn, target["id"]),
                "leader_unit_ids": repo.led_unit_ids(conn, target["id"]),
            },
            units=repo.list_units(conn),
            error=error,
        )

    @app.get("/admin/users/{user_id}")
    def admin_edit_user_form(request: Request, user_id: int, conn: Conn, admin: Admin) -> Response:
        return render_user_edit(request, conn, admin, existing_user(conn, user_id))

    @app.post("/admin/users/{user_id}")
    async def admin_edit_user(request: Request, user_id: int, conn: Conn, admin: Admin) -> Response:
        target = existing_user(conn, user_id)
        form = await request.form()
        values = {
            "full_name": form_str(form, "full_name"),
            "is_admin": bool(form.get("is_admin")),
            "unit_ids": form_ids(form, "unit_ids"),
            "leader_unit_ids": form_ids(form, "leader_unit_ids"),
        }
        try:
            full_name = required(values["full_name"], "Voller Name", 100)
            unit_ids = parse_unit_ids(conn, form)
            leader_ids = parse_unit_ids(conn, form, "leader_unit_ids")
            if target["id"] == admin["id"] and not values["is_admin"]:
                raise FormError("Du kannst dir die Admin-Rechte nicht selbst entziehen.")
        except FormError as exc:
            return render_user_edit(request, conn, admin, target, values, str(exc), 400)
        repo.update_user(conn, user_id, full_name=full_name, is_admin=values["is_admin"])
        repo.set_user_units(conn, user_id, unit_ids, leader_ids)
        return RedirectResponse("/admin?ok=saved", status_code=303)

    @app.post("/admin/users/{user_id}/password")
    async def admin_set_password(
        request: Request, user_id: int, conn: Conn, admin: Admin
    ) -> Response:
        form = await request.form()
        password = form.get("password") if isinstance(form.get("password"), str) else ""
        if repo.get_user(conn, user_id) is None:
            raise HTTPException(404, "Benutzer nicht gefunden.")
        if len(password) < auth.MIN_PASSWORD_LENGTH:
            return render_admin(
                request,
                conn,
                admin,
                status_code=400,
                error=f"Das Passwort braucht mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen.",
            )
        repo.set_password(conn, user_id, auth.hash_password(password))
        auth.delete_user_sessions(conn, user_id)
        return RedirectResponse("/admin?ok=saved", status_code=303)

    @app.post("/admin/users/{user_id}/toggle")
    def admin_toggle_user(request: Request, user_id: int, conn: Conn, admin: Admin) -> Response:
        target = repo.get_user(conn, user_id)
        if target is None:
            raise HTTPException(404, "Benutzer nicht gefunden.")
        if target["id"] == admin["id"]:
            return render_admin(
                request,
                conn,
                admin,
                status_code=400,
                error="Du kannst dich nicht selbst deaktivieren.",
            )
        repo.set_user_active(conn, user_id, not target["active"])
        if target["active"]:
            auth.delete_user_sessions(conn, user_id)
        return RedirectResponse("/admin?ok=saved", status_code=303)

    @app.post("/admin/vehicles")
    async def admin_create_vehicle(request: Request, conn: Conn, admin: Admin) -> Response:
        form = await request.form()
        try:
            call_sign = required(form_str(form, "call_sign"), "Funkrufname / Bezeichnung", 60)
            plate = form_str(form, "plate")[:20]
            initial_km = parse_km(form_str(form, "initial_km") or "0", "aktueller km-Stand")
            unit_id = parse_unit(conn, form_str(form, "unit_id"))
        except FormError as exc:
            return render_admin(request, conn, admin, error=str(exc), status_code=400)
        repo.create_vehicle(conn, call_sign, plate, initial_km, now(), unit_id)
        return RedirectResponse("/admin?ok=saved", status_code=303)

    def existing_vehicle(conn: sqlite3.Connection, vehicle_id: int) -> sqlite3.Row:
        vehicle = repo.get_vehicle(conn, vehicle_id)
        if vehicle is None:
            raise HTTPException(404, "Fahrzeug nicht gefunden.")
        return vehicle

    def render_vehicle_edit(request, conn, admin, vehicle, values=None, error=None, status=200):
        return render(
            request,
            "vehicle_edit.html",
            admin,
            status,
            vehicle=vehicle,
            values=values or dict(vehicle),
            current_km=repo.last_km(conn, vehicle["id"]),
            first_trip_km=repo.first_trip_km(conn, vehicle["id"]),
            units=repo.list_units(conn),
            error=error,
        )

    @app.get("/admin/vehicles/{vehicle_id}")
    def admin_edit_vehicle_form(
        request: Request, vehicle_id: int, conn: Conn, admin: Admin
    ) -> Response:
        return render_vehicle_edit(request, conn, admin, existing_vehicle(conn, vehicle_id))

    @app.post("/admin/vehicles/{vehicle_id}")
    async def admin_edit_vehicle(
        request: Request, vehicle_id: int, conn: Conn, admin: Admin
    ) -> Response:
        vehicle = existing_vehicle(conn, vehicle_id)
        form = await request.form()
        keys = ("call_sign", "plate", "initial_km", "notes", "unit_id")
        values = {k: form_str(form, k) for k in keys}
        try:
            call_sign = required(values["call_sign"], "Funkrufname / Bezeichnung", 60)
            plate = values["plate"]
            if len(plate) > 20:
                raise FormError("Das Kennzeichen ist zu lang (max. 20 Zeichen).")
            initial_km = parse_km(values["initial_km"] or "0", "km-Stand bei Aufnahme")
            first_km = repo.first_trip_km(conn, vehicle_id)
            if first_km is not None and initial_km > first_km:
                raise FormError(
                    f"Der km-Stand bei Aufnahme darf nicht über dem Start der ersten "
                    f"erfassten Fahrt liegen ({fmt_km(first_km)} km)."
                )
            notes = values["notes"]
            if len(notes) > 500:
                raise FormError("Die Bemerkung ist zu lang (max. 500 Zeichen).")
            unit_id = parse_unit(conn, values["unit_id"])
        except FormError as exc:
            return render_vehicle_edit(request, conn, admin, vehicle, values, str(exc), 400)
        repo.update_vehicle(
            conn,
            vehicle_id,
            call_sign=call_sign,
            plate=plate,
            initial_km=initial_km,
            notes=notes,
            unit_id=unit_id,
        )
        return RedirectResponse("/admin?ok=saved", status_code=303)

    @app.post("/admin/vehicles/{vehicle_id}/toggle")
    def admin_toggle_vehicle(vehicle_id: int, conn: Conn, admin: Admin) -> Response:
        vehicle = repo.get_vehicle(conn, vehicle_id)
        if vehicle is None:
            raise HTTPException(404, "Fahrzeug nicht gefunden.")
        repo.set_vehicle_active(conn, vehicle_id, not vehicle["active"])
        return RedirectResponse("/admin?ok=saved", status_code=303)

    @app.get("/admin/vehicles/{vehicle_id}/qr")
    def admin_vehicle_qr(request: Request, vehicle_id: int, conn: Conn, admin: Admin) -> Response:
        vehicle = repo.get_vehicle(conn, vehicle_id)
        if vehicle is None:
            raise HTTPException(404, "Fahrzeug nicht gefunden.")
        base = settings.base_url or str(request.base_url).rstrip("/")
        url = f"{base}/v/{vehicle_id}"
        img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=20)
        svg = img.to_string(encoding="unicode")
        return render(request, "qr.html", admin, vehicle=vehicle, url=url, svg=svg)

    # --- unit leaders (Einheitsfuehrer) ----------------------------------------

    def led_unit(conn: sqlite3.Connection, leader: dict[str, Any], unit_id: int) -> sqlite3.Row:
        unit = repo.get_unit(conn, unit_id)
        if unit is None or unit_id not in leader["led_unit_ids"]:
            raise HTTPException(404, "Einheit nicht gefunden.")
        return unit

    def render_units(request, conn, leader, error=None, ok=None, values=None, status=200):
        units = [
            {"unit": u, "members": repo.list_unit_members(conn, u["id"])}
            for u in repo.list_units(conn)
            if u["id"] in leader["led_unit_ids"]
        ]
        return render(
            request,
            "unit.html",
            leader,
            status,
            units=units,
            error=error,
            ok=ok,
            values=values or {},
            min_pw=auth.MIN_PASSWORD_LENGTH,
        )

    @app.get("/unit")
    def unit_page(request: Request, conn: Conn, leader: Leader, ok: str = "") -> Response:
        return render_units(request, conn, leader, ok=OK_MESSAGES.get(ok))

    @app.post("/unit/{unit_id}/users")
    async def unit_create_user(
        request: Request, unit_id: int, conn: Conn, leader: Leader
    ) -> Response:
        led_unit(conn, leader, unit_id)
        form = await request.form()
        try:
            username, full_name, password = parse_new_user(conn, form)
        except FormError as exc:
            values = {
                "unit_id": unit_id,
                "username": form_str(form, "username"),
                "full_name": form_str(form, "full_name"),
            }
            return render_units(request, conn, leader, error=str(exc), values=values, status=400)
        user_id = repo.create_user(
            conn, username, full_name, auth.hash_password(password), False, now()
        )
        repo.add_member(conn, user_id, unit_id)
        return RedirectResponse("/unit?ok=user_created", status_code=303)

    @app.post("/unit/{unit_id}/members")
    async def unit_add_member(
        request: Request, unit_id: int, conn: Conn, leader: Leader
    ) -> Response:
        unit = led_unit(conn, leader, unit_id)
        form = await request.form()
        target = repo.get_user_by_username(conn, form_str(form, "username").lower())
        if target is None or not target["active"]:
            return render_units(
                request,
                conn,
                leader,
                status=400,
                error="Kein aktiver Benutzer mit diesem Benutzernamen gefunden.",
            )
        if repo.membership(conn, target["id"], unit_id):
            return render_units(
                request,
                conn,
                leader,
                status=400,
                error=f"{target['full_name']} gehört bereits zu {unit['name']}.",
            )
        repo.add_member(conn, target["id"], unit_id)
        return RedirectResponse("/unit?ok=member_added", status_code=303)

    @app.post("/unit/{unit_id}/members/{user_id}/remove")
    def unit_remove_member(
        request: Request, unit_id: int, user_id: int, conn: Conn, leader: Leader
    ) -> Response:
        led_unit(conn, leader, unit_id)
        member = repo.membership(conn, user_id, unit_id)
        if member is None:
            raise HTTPException(404, "Benutzer gehört nicht zu dieser Einheit.")
        if member["is_leader"] and not leader["is_admin"]:
            return render_units(
                request,
                conn,
                leader,
                status=400,
                error="Einheitsführer können nur von einem Admin entfernt werden.",
            )
        repo.remove_member(conn, user_id, unit_id)
        return RedirectResponse("/unit?ok=member_removed", status_code=303)

    return app
