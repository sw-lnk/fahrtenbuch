"""NiceGUI pages, laid out for phones first (one column, large touch targets).

Every page checks the session cookie when it is built, and every action loads the user
again from the session token: a deactivated user or a logged-out session cannot save
anything from a page that is still open. Permissions and validation live in service.py.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import qrcode
import qrcode.image.svg
from fastapi import Request
from fastapi.responses import RedirectResponse
from nicegui import ui

from . import auth, db, repo, service
from .service import Forbidden, FormError, NeedsConfirmation, NotFound, User
from .settings import Settings
from .timeutil import fmt_dt, fmt_km, now_local

SESSION_COOKIE = "fb_session"
PRIMARY = "#b71c1c"
NEW_PASSWORD_PROPS = (
    f'autocomplete=new-password hint="mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen"'
)
REASONS = ["Einsatz", "Übung", "Dienstfahrt", "Werkstatt", "Tanken", "Bewegungsfahrt"]

OK_MESSAGES = {
    "started": "Fahrt gestartet. Gute Fahrt!",
    "ended": "Fahrt beendet und gespeichert.",
    "corrected": "Korrektur gespeichert.",
    "saved": "Gespeichert.",
}

HEAD_HTML = f"""
<meta name="theme-color" content="{PRIMARY}">
<meta name="mobile-web-app-capable" content="yes">
<style>
  a.card-link {{ color: inherit; text-decoration: none; display: block; width: 100%; }}
  a.card-link:active .q-card {{ background: #f3e5e5; }}
  .muted {{ color: #616161; }}
  /* Page content fills the screen, so the operator footer sits at the bottom. */
  .nicegui-content {{ min-height: inherit; }}
  footer.operator {{ margin-top: auto; border-top: 1px solid #bdbdbd; color: #424242; }}
  footer.operator a {{ color: inherit; }}
  @media print {{ .q-header, .q-drawer, .no-print {{ display: none !important; }} }}
</style>
"""

_settings: Settings | None = None


# --- helpers -------------------------------------------------------------------


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    assert _settings is not None, "pages.register() was not called"
    conn = db.connect(_settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def now() -> str:
    assert _settings is not None
    return now_local(_settings)


@dataclass
class Session:
    token: str
    user: User


def open_session(request: Request) -> Session | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    with connection() as conn:
        user = service.load_user(conn, token)
    return Session(token, user) if user else None


def to_login(request: Request) -> RedirectResponse:
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(f"/login?next={quote(target)}", status_code=303)


def notify_error(message: str) -> None:
    ui.notify(message, type="negative", position="top", multi_line=True, close_button="OK")


def notify_ok(message: str) -> None:
    ui.notify(message, type="positive", position="top")


def show_ok(ok: str) -> None:
    if ok in OK_MESSAGES:
        notify_ok(OK_MESSAGES[ok])


def confirm(message: str, on_yes: Callable[[], Any], yes_label: str = "Ja") -> None:
    """Modal question; on_yes runs after the user agrees."""
    with ui.dialog() as dialog, ui.card().classes("w-full max-w-sm"):
        ui.label(message).classes("text-body1")
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Abbrechen", on_click=dialog.close).props("flat no-caps")

            def yes() -> None:
                dialog.close()
                on_yes()

            ui.button(yes_label, on_click=yes).props("unelevated no-caps")
    dialog.on("hide", dialog.delete)
    dialog.open()


def act(
    token: str,
    action: Callable[[sqlite3.Connection, User, bool], Any],
    done: Callable[[Any], Any] | None = None,
) -> None:
    """Run an action for the session's current user and show errors as notifications.

    NeedsConfirmation opens a dialog; agreeing runs the action again with confirm=True.
    """

    def run(confirmed: bool) -> None:
        with connection() as conn:
            user = service.load_user(conn, token)
            if user is None:
                ui.navigate.to("/login")
                return
            try:
                result = action(conn, user, confirmed)
            except NeedsConfirmation as exc:
                confirm(str(exc), lambda: run(True), "Angaben sind richtig")
                return
            except (FormError, NotFound, Forbidden) as exc:
                notify_error(str(exc))
                return
        if done is not None:
            done(result)

    run(False)


# --- layout --------------------------------------------------------------------


def nav_items(user: User) -> list[tuple[str, str, str]]:
    items = [("Fahrzeuge", "/", "local_shipping")]
    if service.is_leader(user):
        items.append(("Fahrten", "/trips", "list_alt"))
        items.append(("Einheiten" if user["is_admin"] else "Meine Einheit", "/unit", "groups"))
    if user["is_admin"]:
        items.append(("Verwaltung", "/admin", "settings"))
    items.append(("Mein Konto", "/account", "person"))
    return items


def logout_form(label: str = "Abmelden", flat: bool = True) -> None:
    # A real form POST: logging out deletes the httponly cookie, which a websocket cannot do.
    with ui.element("form").props('method="post" action="/logout"').classes("w-full"):
        button = ui.button(label, icon="logout").props("type=submit no-caps").classes("w-full")
        if flat:
            button.props("flat align=left")


def setup_page() -> None:
    ui.colors(primary=PRIMARY)
    ui.add_head_html(HEAD_HTML)
    ui.query("body").classes("bg-grey-2")


def frame(user: User | None, title: str) -> ui.column:
    """Header with menu, navigation drawer and the centered content column."""
    setup_page()
    if user is not None:
        with ui.left_drawer(value=False).props("overlay behavior=mobile bordered") as drawer:
            ui.label(user["full_name"]).classes("text-subtitle1 text-weight-medium q-pa-md")
            with ui.list().classes("w-full"):
                for label, path, icon in nav_items(user):
                    with ui.item(on_click=lambda p=path: ui.navigate.to(p)).props("clickable"):
                        with ui.item_section().props("avatar"):
                            ui.icon(icon)
                        ui.item_section(label)
            ui.separator()
            logout_form()
    with ui.header(elevated=True).classes("items-center px-2 py-1 gap-1 no-print"):
        if user is not None:
            ui.button(icon="menu", on_click=drawer.toggle).props(
                'flat round color=white aria-label="Menü"'
            ).classes("lt-md")
        ui.link("🚒 Fahrtenbuch", "/").classes("text-white text-h6 no-underline q-px-sm")
        ui.space()
        if user is not None:
            for label, path, _icon in nav_items(user):
                ui.link(label, path).classes("gt-sm text-white no-underline q-px-sm")
    content = ui.column().classes("w-full max-w-screen-sm mx-auto q-pa-sm gap-3")
    with content:
        ui.label(title).classes("text-h5 q-mt-sm")
    operator_footer()
    return content


def operator_footer() -> None:
    """Footer with the operator of the site (from the FB_OPERATOR_* settings)."""
    assert _settings is not None
    st = _settings
    if not any((st.operator_name, st.operator_address, st.operator_contact, st.operator_url)):
        return
    # A plain <footer> after the content column: later page content goes into the column,
    # the footer stays last. ui.footer would be a Quasar layout footer with odd spacing.
    with (
        ui.element("footer").classes("operator w-full no-print"),
        ui.column().classes("w-full max-w-screen-sm mx-auto q-px-sm q-pt-sm gap-0 text-caption"),
    ):
        if st.operator_name:
            ui.label(f"Betreiber: {st.operator_name}").classes("text-weight-medium")
        if st.operator_address:
            ui.label(st.operator_address)
        if st.operator_contact:
            contact = st.operator_contact
            if "@" in contact and " " not in contact:
                ui.link(contact, f"mailto:{contact}")
            else:
                ui.label(contact)
        if st.operator_url:
            host = urlsplit(st.operator_url).netloc or st.operator_url
            ui.link(host, st.operator_url, new_tab=True)


def error_page(user: User | None, message: str, status: int) -> None:
    ui.context.client.status_code = status
    with frame(user, "Hinweis"), ui.card().classes("w-full"):
        ui.label(message).classes("text-body1")
        ui.button("Zur Startseite", icon="home", on_click=lambda: ui.navigate.to("/")).props(
            "unelevated"
        )


def labelled(element: Any, label: str) -> Any:
    """Set an accessible label; values from the database never go through props strings."""
    element.props["aria-label"] = label
    return element


def km_input(label: str, value: Any = "") -> ui.input:
    return ui.input(label, value="" if value is None else str(value)).props(
        'inputmode=numeric pattern="[0-9 .]*" clearable'
    )


def dt_input(label: str, value: str, kind: str = "datetime-local") -> ui.input:
    return ui.input(label, value=value).props(f"type={kind} stack-label")


def big_button(label: str, icon: str, on_click: Callable[[], Any]) -> ui.button:
    return (
        ui.button(label, icon=icon, on_click=on_click)
        .props("unelevated size=lg no-caps")
        .classes("w-full q-mt-sm")
    )


def facts(rows: list[tuple[str, str]]) -> None:
    with ui.grid(columns="auto 1fr").classes("gap-x-4 gap-y-1 w-full"):
        for key, value in rows:
            ui.label(key).classes("muted")
            ui.label(value).classes("break-words")


def link_card(target: str) -> ui.card:
    """A card that is a real link (tap target over the whole card)."""
    with ui.link(target=target).classes("card-link"):
        return ui.card().props("flat bordered").classes("w-full q-pa-md gap-1")


def trip_card(t: Any) -> None:
    with link_card(f"/trips/{t['id']}"):
        with ui.row().classes("w-full items-center no-wrap"):
            ui.label(t["call_sign"]).classes("text-subtitle1 text-weight-bold")
            ui.space()
            if t["end_time"]:
                ui.badge(f"{fmt_km(t['distance'])} km", color="grey-7")
            else:
                ui.badge("läuft", color="orange-9")
        end = fmt_dt(t["end_time"]) if t["end_time"] else "läuft"
        ui.label(f"{fmt_dt(t['start_time'])} – {end}").classes("text-body2")
        ui.label(f"{t['destination']} · {t['reason']}").classes("text-body2 break-words")
        ui.label(
            f"{fmt_km(t['start_km'])} → {fmt_km(t['end_km'])} km · {t['driver_name']}"
        ).classes("text-caption muted")


def license_select(value: str = "B", label: str = "Führerscheinklasse") -> ui.select:
    return ui.select(service.LICENSE_CLASSES, value=value, label=label)


def unit_options(conn: sqlite3.Connection, none_label: str) -> dict[int, str]:
    return {0: none_label, **{u["id"]: u["name"] for u in repo.list_units(conn)}}


# --- pages ---------------------------------------------------------------------


def register(settings: Settings) -> None:
    """Register all pages; called once by create_app."""
    global _settings
    _settings = settings
    ui.input.default_props("outlined")
    ui.input.default_classes("w-full")
    ui.select.default_props("outlined")
    ui.select.default_classes("w-full")

    # --- login ----------------------------------------------------------------

    @ui.page("/login", title="Anmelden – Fahrtenbuch")
    def login_page(next: str = "/", error: str = "") -> None:
        messages = {
            "invalid": "Benutzername oder Passwort falsch.",
            "blocked": "Zu viele Fehlversuche. Bitte in einigen Minuten erneut versuchen.",
        }
        with frame(None, "Anmelden"), ui.card().classes("w-full max-w-sm self-center"):
            if error in messages:
                ui.label(messages[error]).classes("text-negative text-body1")
            # Plain HTML form: the server sets the httponly session cookie in the response.
            with (
                ui.element("form")
                .props('method="post" action="/login"')
                .classes("w-full column gap-3")
            ):
                ui.input("Benutzername").props(
                    "name=username autocomplete=username autocapitalize=none autofocus"
                )
                ui.input("Passwort", password=True, password_toggle_button=True).props(
                    "name=password autocomplete=current-password"
                )
                hidden = ui.element("input").props('type=hidden name="next"')
                hidden.props["value"] = service.safe_next(next)
                ui.button("Anmelden", icon="login").props(
                    "type=submit unelevated size=lg no-caps"
                ).classes("w-full")

    # --- dashboard --------------------------------------------------------------

    @ui.page("/", title="Fahrtenbuch")
    def dashboard(request: Request, ok: str = "") -> Any:
        s = open_session(request)
        if s is None:
            return to_login(request)
        with connection() as conn:
            data = service.dashboard(conn, s.user)
        show_ok(ok)
        with frame(s.user, "Fahrzeuge"):
            if not data["vehicles"]:
                with ui.card().classes("w-full bg-amber-1"):
                    if s.user["is_admin"]:
                        ui.label("Noch keine Fahrzeuge angelegt.")
                        ui.link("Jetzt anlegen", "/admin?tab=vehicles")
                    else:
                        ui.label(
                            "Für dich sind keine Fahrzeuge freigegeben. Bitte wende dich an "
                            "einen Administrator, damit er dich deiner Einheit zuordnet."
                        )
            for v in data["vehicles"]:
                startable = v["id"] in data["startable"]
                # Without a matching licence a free vehicle is shown, but cannot be opened.
                if v["open_trip_id"] or startable:
                    card = link_card(f"/v/{v['id']}")
                else:
                    card = ui.card().props("flat bordered").classes("w-full q-pa-md gap-1")
                with card:
                    with ui.row().classes("w-full items-center no-wrap"):
                        with ui.column().classes("gap-0"):
                            ui.label(v["call_sign"]).classes("text-h6")
                            unit = v["unit_name"] or ("keine Einheit" if s.user["is_admin"] else "")
                            lkw = "Klasse C" if v["license_class"] == "C" else ""
                            ui.label(" · ".join(x for x in (v["plate"], unit, lkw) if x)).classes(
                                "text-caption muted"
                            )
                        ui.space()
                        if v["open_trip_id"]:
                            ui.badge("unterwegs", color="orange-9").classes("text-body2")
                        else:
                            ui.badge("frei", color="green-8").classes("text-body2")
                    if v["open_trip_id"]:
                        ui.label(f"seit {fmt_dt(v['open_since'])} · {v['open_driver']}").classes(
                            "text-body2"
                        )
                        ui.label("Fahrt beenden ›").classes("text-primary text-weight-medium")
                    else:
                        ui.label(f"{fmt_km(v['last_km'])} km").classes("text-body2")
                        if startable:
                            ui.label("Fahrt starten ›").classes("text-primary text-weight-medium")
                        else:
                            ui.label("Nur mit Führerschein Klasse C").classes("muted")

            ui.label("Letzte Fahrt je Fahrzeug").classes("text-h6 q-mt-md")
            if not data["recent"]:
                ui.label("Noch keine Fahrten.").classes("muted")
            for t in data["recent"]:
                trip_card(t)
            if service.is_leader(s.user):
                ui.link("Alle Fahrten und Export", "/trips")

    # --- vehicle: start and end trips ---------------------------------------------

    @ui.page("/v/{vehicle_id}", title="Fahrzeug – Fahrtenbuch")
    def vehicle_page(request: Request, vehicle_id: int) -> Any:
        s = open_session(request)
        if s is None:
            return to_login(request)
        with connection() as conn:
            try:
                vehicle = service.active_vehicle(conn, s.user, vehicle_id)
            except NotFound as exc:
                return error_page(s.user, str(exc), 404)
            trip = repo.open_trip(conn, vehicle_id)
            last = repo.last_km(conn, vehicle_id)
            drivers = service.drivers_for(conn, s.user, vehicle)

        with frame(s.user, vehicle["call_sign"]):
            lkw = "Führerschein Klasse C" if vehicle["license_class"] == "C" else ""
            sub = " · ".join(x for x in (vehicle["plate"], lkw, vehicle["notes"]) if x)
            if sub:
                ui.label(sub).classes("muted -mt-3")
            if trip is not None:
                with ui.card().classes("w-full"):
                    ui.label("Fahrt läuft").classes("text-h6")
                    facts(
                        [
                            ("Beginn", fmt_dt(trip["start_time"])),
                            ("Fahrer", trip["driver_name"]),
                            ("km Start", f"{fmt_km(trip['start_km'])} km"),
                            ("Ziel", trip["destination"]),
                            ("Grund", trip["reason"]),
                        ]
                    )
                with ui.card().classes("w-full"):
                    ui.label("Fahrt beenden").classes("text-h6")
                    end_km = km_input("km-Stand Ende").props("autofocus")
                    end_time = dt_input("Ende", now())

                    def end() -> None:
                        values = {"end_km": end_km.value, "end_time": end_time.value}
                        act(
                            s.token,
                            lambda c, u, ok: service.end_trip(
                                c, u, vehicle_id, trip["id"], values, confirm=ok
                            ),
                            lambda _: ui.navigate.to("/?ok=ended"),
                        )

                    big_button("Fahrt beenden", "flag", end)
            elif not service.may_start(s.user, vehicle):
                with ui.card().classes("w-full bg-amber-1"):
                    ui.label(service.license_hint(vehicle)).classes("text-body1")
                    ui.label(
                        "Deine Führerscheinklasse passt nicht. Falls das nicht stimmt, wende "
                        "dich an einen Administrator."
                    ).classes("text-body2")
            else:
                with ui.card().classes("w-full"):
                    ui.label("Fahrt starten").classes("text-h6")
                    start_km = km_input("km-Stand Start", last).props(
                        f'hint="Zuletzt erfasst: {fmt_km(last)} km"'
                    )
                    destination = ui.input("Fahrtziel").props("maxlength=200")
                    reason = ui.input("Grund der Fahrt", autocomplete=REASONS).props(
                        "maxlength=200"
                    )
                    with ui.row().classes("gap-1 -mt-2"):
                        for r in REASONS:
                            ui.chip(r, on_click=lambda r=r: reason.set_value(r)).props(
                                "clickable outline color=primary"
                            )
                    driver_ids = [d["id"] for d in drivers]
                    driver = ui.select(
                        {d["id"]: d["full_name"] for d in drivers},
                        value=s.user["id"] if s.user["id"] in driver_ids else None,
                        label="Fahrer",
                    )
                    if vehicle["license_class"] == "C":
                        driver.props('hint="nur Fahrer mit Führerschein Klasse C"')
                    start_time = dt_input("Beginn", now())

                    def start() -> None:
                        values = {
                            "start_km": start_km.value,
                            "destination": destination.value,
                            "reason": reason.value,
                            "driver_id": driver.value,
                            "start_time": start_time.value,
                        }
                        act(
                            s.token,
                            lambda c, u, ok: service.start_trip(
                                c, u, vehicle_id, values, now=now(), confirm=ok
                            ),
                            lambda _: ui.navigate.to("/?ok=started"),
                        )

                    big_button("Fahrt starten", "play_arrow", start)

    # --- trips overview ---------------------------------------------------------

    @ui.page("/trips", title="Fahrten – Fahrtenbuch")
    def trips_page(request: Request) -> Any:
        s = open_session(request)
        if s is None:
            return to_login(request)
        with connection() as conn:
            try:
                vehicles = service.overview_vehicles(conn, s.user)
            except Forbidden as exc:
                return error_page(s.user, str(exc), 403)

        with frame(s.user, "Fahrten"):
            with (
                ui.expansion("Filter", icon="filter_list", value=True).classes(
                    "w-full bg-white rounded-borders"
                ),
                ui.column().classes("w-full gap-2 q-pa-sm"),
            ):
                vehicle = ui.select(
                    {0: "alle Fahrzeuge", **{v["id"]: v["call_sign"] for v in vehicles}},
                    value=0,
                    label="Fahrzeug",
                )
                with ui.grid(columns=2).classes("w-full gap-2"):
                    date_from = dt_input("von", "", "date")
                    date_to = dt_input("bis", "", "date")
                ui.button("Anzeigen", icon="search", on_click=lambda: results.refresh()).props(
                    "unelevated no-caps"
                ).classes("w-full")

            @ui.refreshable
            def results() -> None:
                params = {
                    "vehicle": vehicle.value or "",
                    "date_from": date_from.value or "",
                    "date_to": date_to.value or "",
                }
                with connection() as conn:
                    user = service.load_user(conn, s.token)
                    if user is None:
                        ui.navigate.to("/login")
                        return
                    try:
                        rows = service.list_trips(conn, user, **params)
                    except Forbidden as exc:
                        notify_error(str(exc))
                        return
                total = sum(r["distance"] or 0 for r in rows)
                count = "1 Fahrt" if len(rows) == 1 else f"{len(rows)} Fahrten"
                with ui.row().classes("w-full items-center"):
                    ui.label(f"{count}, zusammen {fmt_km(total)} km").classes("muted")
                    ui.space()
                    label = "CSV-Export" + ("" if user["is_admin"] else " (geführte Einheiten)")
                    url = "/trips/export.csv?" + urlencode(params)
                    ui.button(label, icon="download", on_click=lambda: ui.navigate.to(url)).props(
                        "outline no-caps"
                    )
                if not rows:
                    ui.label("Keine Fahrten gefunden.").classes("muted")
                for t in rows:
                    trip_card(t)

            results()

    # --- trip detail and correction -------------------------------------------------

    @ui.page("/trips/{trip_id}", title="Fahrt – Fahrtenbuch")
    def trip_page(request: Request, trip_id: int, ok: str = "") -> Any:
        s = open_session(request)
        if s is None:
            return to_login(request)
        with connection() as conn:
            try:
                trip = service.existing_trip(conn, s.user, trip_id)
            except NotFound as exc:
                return error_page(s.user, str(exc), 404)
            changes = repo.trip_changes(conn, trip_id)
            drivers = service.correction_drivers(conn, trip) if s.user["is_admin"] else []
        show_ok(ok)

        with frame(s.user, f"Fahrt #{trip['id']} – {trip['call_sign']}"):
            with ui.card().classes("w-full"):
                closed = trip["closed_by_name"]
                facts(
                    [
                        ("Einheit", trip["unit_name"] or "–"),
                        ("Beginn", fmt_dt(trip["start_time"])),
                        ("Ende", fmt_dt(trip["end_time"]) if trip["end_time"] else "läuft"),
                        ("Fahrtziel", trip["destination"]),
                        ("Grund", trip["reason"]),
                        ("km Start", fmt_km(trip["start_km"])),
                        ("km Ende", fmt_km(trip["end_km"])),
                        ("gefahren", f"{fmt_km(trip['distance'])} km"),
                        ("Fahrer", trip["driver_name"]),
                        (
                            "erfasst von",
                            trip["created_by_name"] + (f", beendet von {closed}" if closed else ""),
                        ),
                    ]
                )

            if changes:
                with ui.card().classes("w-full"):
                    ui.label("Korrekturen").classes("text-h6")
                    for c in changes:
                        field = repo.CORRECTABLE_FIELDS.get(c["field"], c["field"])
                        old = c["old_value"] if c["old_value"] is not None else "–"
                        new = c["new_value"] if c["new_value"] is not None else "–"
                        with ui.column().classes("gap-0"):
                            ui.label(f"{fmt_dt(c['changed_at'])}, {c['changed_by_name']}").classes(
                                "text-caption muted"
                            )
                            ui.html(
                                f"<b>{_esc(field)}</b>: <s>{_esc(old)}</s> → {_esc(new)}",
                                sanitize=False,
                            )
                            ui.label(f"Grund: {c['note']}").classes("text-caption")

            if s.user["is_admin"]:
                with (
                    ui.expansion("Fahrt korrigieren", icon="edit").classes(
                        "w-full bg-white rounded-borders"
                    ),
                    ui.column().classes("w-full gap-2 q-pa-sm"),
                ):
                    fields: dict[str, Any] = {
                        "start_time": dt_input("Beginn", trip["start_time"]),
                        "start_km": km_input("km Start", trip["start_km"]),
                    }
                    if trip["end_time"]:
                        fields["end_time"] = dt_input("Ende", trip["end_time"])
                        fields["end_km"] = km_input("km Ende", trip["end_km"])
                    fields["destination"] = ui.input("Fahrtziel", value=trip["destination"])
                    fields["reason"] = ui.input("Grund", value=trip["reason"])
                    fields["driver_id"] = ui.select(
                        {d["id"]: d["full_name"] for d in drivers},
                        value=trip["driver_id"],
                        label="Fahrer",
                    )
                    fields["note"] = ui.input("Begründung der Korrektur").props("maxlength=500")

                    def correct() -> None:
                        values = {k: f.value for k, f in fields.items()}
                        act(
                            s.token,
                            lambda c, u, _ok: service.correct_trip(
                                c, u, trip_id, values, now=now()
                            ),
                            lambda _: ui.navigate.to(f"/trips/{trip_id}?ok=corrected"),
                        )

                    big_button("Korrektur speichern", "save", correct)

    # --- own account ------------------------------------------------------------------

    @ui.page("/account", title="Mein Konto – Fahrtenbuch")
    def account_page(request: Request) -> Any:
        s = open_session(request)
        if s is None:
            return to_login(request)
        with frame(s.user, "Mein Konto"):
            with ui.card().classes("w-full"):
                facts(
                    [
                        ("Name", s.user["full_name"]),
                        ("Benutzername", s.user["username"]),
                        ("Führerschein", service.LICENSE_CLASSES[s.user["license_class"]]),
                    ]
                )
            with ui.card().classes("w-full"):
                ui.label("Passwort ändern").classes("text-h6")
                current = ui.input("Aktuelles Passwort", password=True).props(
                    "autocomplete=current-password"
                )
                new = ui.input("Neues Passwort", password=True, password_toggle_button=True)
                new.props(NEW_PASSWORD_PROPS)
                repeat = ui.input("Neues Passwort wiederholen", password=True).props(
                    "autocomplete=new-password"
                )

                def change() -> None:
                    def done(_: Any) -> None:
                        for field in (current, new, repeat):
                            field.set_value("")
                        notify_ok("Passwort geändert. Andere Geräte wurden abgemeldet.")

                    act(
                        s.token,
                        lambda c, u, _ok: service.change_password(
                            c, u, current.value, new.value, repeat.value, s.token
                        ),
                        done,
                    )

                big_button("Passwort ändern", "key", change)
            logout_form("Abmelden", flat=False)

    # --- unit leaders -------------------------------------------------------------------

    @ui.page("/unit", title="Einheit – Fahrtenbuch")
    def unit_page(request: Request) -> Any:
        s = open_session(request)
        if s is None:
            return to_login(request)
        if not service.is_leader(s.user):
            return error_page(s.user, "Diese Seite ist nur für Einheitsführer und Admins.", 403)

        with frame(s.user, "Einheiten" if s.user["is_admin"] else "Meine Einheit"):

            @ui.refreshable
            def content() -> None:
                with connection() as conn:
                    user = service.load_user(conn, s.token)
                    if user is None:
                        ui.navigate.to("/login")
                        return
                    try:
                        units = service.led_units(conn, user)
                    except Forbidden as exc:
                        notify_error(str(exc))
                        return
                if not units:
                    ui.label("Noch keine Einheiten angelegt.").classes("muted")
                for entry in units:
                    unit_card(user, entry["unit"], entry["members"])

            def changed(message: str) -> Callable[[Any], None]:
                def done(_: Any) -> None:
                    notify_ok(message)
                    content.refresh()

                return done

            def remove_member(unit: Any, member: Any) -> None:
                confirm(
                    f"{member['full_name']} aus {unit['name']} entfernen?",
                    lambda: act(
                        s.token,
                        lambda c, u, _ok: service.unit_remove_member(
                            c, u, unit["id"], member["id"]
                        ),
                        changed("Benutzer wurde aus der Einheit entfernt."),
                    ),
                    "Entfernen",
                )

            def unit_card(user: User, unit: Any, members: list[Any]) -> None:
                unit_id = unit["id"]
                with ui.card().classes("w-full"):
                    ui.label(unit["name"]).classes("text-h6")
                    if not members:
                        ui.label("Noch keine Mitglieder.").classes("muted")
                    with ui.list().props("separator").classes("w-full"):
                        for m in members:
                            with ui.item():
                                with ui.item_section():
                                    ui.item_label(m["full_name"])
                                    role = "Einheitsführer" if m["is_leader"] else "Mitglied"
                                    ui.item_label(f"{m['username']} · {role}").props("caption")
                                removable = not m["is_leader"] or user["is_admin"]
                                if removable and m["id"] != user["id"]:
                                    with ui.item_section().props("side"):
                                        labelled(
                                            ui.button(
                                                icon="person_remove",
                                                on_click=lambda m=m: remove_member(unit, m),
                                            ).props("flat round color=negative"),
                                            f"{m['username']} entfernen",
                                        )

                    with (
                        ui.expansion(
                            "Bestehenden Benutzer freischalten", icon="person_add_alt"
                        ).classes("w-full"),
                        ui.column().classes("w-full gap-2"),
                    ):
                        ui.label(
                            "Für Benutzer, die schon ein Konto haben, z. B. aus einer anderen "
                            "Einheit. Den Benutzernamen erfährst du von der Person selbst."
                        ).classes("text-caption muted")
                        username = (
                            ui.input("Benutzername")
                            .props("autocapitalize=none")
                            .mark("unlock_username")
                        )
                        ui.button(
                            "Freischalten",
                            on_click=lambda: act(
                                s.token,
                                lambda c, u, _ok: service.unit_add_member(
                                    c, u, unit_id, username.value
                                ),
                                changed("Benutzer wurde für die Einheit freigeschaltet."),
                            ),
                        ).props("unelevated no-caps").classes("w-full")

                    with (
                        ui.expansion("Neuen Benutzer anlegen", icon="person_add").classes("w-full"),
                        ui.column().classes("w-full gap-2"),
                    ):
                        full_name = ui.input("Voller Name").props("maxlength=100")
                        new_username = ui.input("Benutzername").props("autocapitalize=none")
                        password = ui.input(
                            "Startpasswort", password=True, password_toggle_button=True
                        ).props(
                            f'autocomplete=new-password hint="mindestens '
                            f'{auth.MIN_PASSWORD_LENGTH} Zeichen, persönlich weitergeben"'
                        )
                        ui.button(
                            "Anlegen",
                            on_click=lambda: act(
                                s.token,
                                lambda c, u, _ok: service.unit_create_user(
                                    c,
                                    u,
                                    unit_id,
                                    username=new_username.value,
                                    full_name=full_name.value,
                                    password=password.value,
                                    now=now(),
                                ),
                                changed("Benutzer angelegt und der Einheit zugeordnet."),
                            ),
                        ).props("unelevated no-caps").classes("w-full")

            content()

    # --- administration --------------------------------------------------------------

    def admin_session(request: Request) -> Session | RedirectResponse | None:
        """Session of an admin; None after showing the 403 page."""
        s = open_session(request)
        if s is None:
            return to_login(request)
        if not s.user["is_admin"]:
            error_page(s.user, "Diese Seite ist nur für Administratoren.", 403)
            return None
        return s

    @ui.page("/admin", title="Verwaltung – Fahrtenbuch")
    def admin_page(request: Request, ok: str = "", tab: str = "units") -> Any:
        s = admin_session(request)
        if not isinstance(s, Session):
            return s
        show_ok(ok)

        def changed(_: Any = None) -> None:
            notify_ok("Gespeichert.")
            panels_content.refresh()

        with frame(s.user, "Verwaltung"):
            initial = tab if tab in {"units", "vehicles", "users"} else "units"
            with (
                ui.tabs(value=initial)
                .classes("w-full bg-white text-primary")
                .props("dense no-caps") as tabs
            ):
                ui.tab("units", "Einheiten", icon="groups")
                ui.tab("vehicles", "Fahrzeuge", icon="local_shipping")
                ui.tab("users", "Benutzer", icon="person")

            @ui.refreshable
            def panels_content() -> None:
                with connection() as conn:
                    units = repo.list_units(conn)
                    vehicles = repo.list_vehicles(conn, active_only=False)
                    users = repo.list_users(conn)
                    unit_choice = unit_options(conn, "– keine –")
                with ui.tab_panels(tabs, value=tabs.value).classes("w-full bg-transparent"):
                    with ui.tab_panel("units").classes("column gap-3").style("padding: 0"):
                        units_panel(units)
                    with ui.tab_panel("vehicles").classes("column gap-3").style("padding: 0"):
                        vehicles_panel(vehicles, unit_choice)
                    with ui.tab_panel("users").classes("column gap-3").style("padding: 0"):
                        users_panel(users, units)

            def units_panel(units: list[Any]) -> None:
                ui.label(
                    "Benutzer sehen nur die Fahrzeuge ihrer Einheiten, Admins sehen alle. "
                    "Einheitsführer legt man beim jeweiligen Benutzer fest."
                ).classes("text-caption muted")
                for u in units:
                    counts = f"{u['vehicle_count']} Fahrzeuge · {u['member_count']} Mitglieder"
                    with (
                        ui.card().props("flat bordered").classes("w-full q-pa-md gap-1"),
                        ui.row().classes("w-full items-center no-wrap"),
                    ):
                        with ui.column().classes("gap-0"):
                            ui.label(u["name"]).classes("text-subtitle1 text-weight-medium")
                            ui.label(counts).classes("text-caption muted")
                        ui.space()
                        labelled(
                            ui.button(icon="edit", on_click=lambda u=u: rename_dialog(u)),
                            f"{u['name']} umbenennen",
                        ).props("flat round")
                if not units:
                    ui.label("Noch keine Einheiten angelegt.").classes("muted")
                with ui.card().classes("w-full"):
                    ui.label("Einheit anlegen").classes("text-subtitle1")
                    name = ui.input("Name der Einheit", placeholder="z. B. Löschzug Musterstadt")
                    ui.button(
                        "Einheit anlegen",
                        on_click=lambda: act(
                            s.token,
                            lambda c, u, _ok: service.create_unit(c, u, name.value, now=now()),
                            changed,
                        ),
                    ).props("unelevated no-caps").classes("w-full")

            def rename_dialog(unit: Any) -> None:
                with ui.dialog() as dialog, ui.card().classes("w-full max-w-sm"):
                    name = ui.input("Neuer Name", value=unit["name"]).props("maxlength=80")

                    def save() -> None:
                        def done(_: Any) -> None:
                            dialog.close()
                            changed()

                        act(
                            s.token,
                            lambda c, u, _ok: service.rename_unit(c, u, unit["id"], name.value),
                            done,
                        )

                    with ui.row().classes("w-full justify-end"):
                        ui.button("Abbrechen", on_click=dialog.close).props("flat no-caps")
                        ui.button("Umbenennen", on_click=save).props("unelevated no-caps")
                dialog.on("hide", dialog.delete)
                dialog.open()

            def vehicles_panel(vehicles: list[Any], unit_choice: dict[int, str]) -> None:
                for v in vehicles:
                    with ui.card().props("flat bordered").classes("w-full q-pa-md gap-1"):
                        with ui.row().classes("w-full items-center no-wrap"):
                            with ui.column().classes("gap-0"):
                                ui.label(v["call_sign"]).classes(
                                    "text-subtitle1 text-weight-medium"
                                )
                                ui.label(
                                    " · ".join(
                                        x
                                        for x in (
                                            v["plate"],
                                            f"Kl. {v['license_class']}",
                                            f"{fmt_km(v['last_km'])} km",
                                            v["notes"],
                                        )
                                        if x
                                    )
                                ).classes("text-caption muted")
                            ui.space()
                            if v["unit_name"]:
                                ui.badge(v["unit_name"], color="grey-7")
                            else:
                                ui.badge("keine Einheit", color="orange-9")
                        if not v["active"]:
                            ui.label("außer Dienst").classes("text-negative text-caption")
                        with ui.row().classes("gap-1"):
                            ui.button(
                                "bearbeiten",
                                icon="edit",
                                on_click=lambda v=v: ui.navigate.to(f"/admin/vehicles/{v['id']}"),
                            ).props("flat dense no-caps")
                            ui.button(
                                "QR-Code",
                                icon="qr_code_2",
                                on_click=lambda v=v: ui.navigate.to(
                                    f"/admin/vehicles/{v['id']}/qr"
                                ),
                            ).props("flat dense no-caps")
                            ui.button(
                                "außer Dienst stellen" if v["active"] else "aktivieren",
                                icon="power_settings_new",
                                on_click=lambda v=v: act(
                                    s.token,
                                    lambda c, u, _ok: service.toggle_vehicle(c, u, v["id"]),
                                    changed,
                                ),
                            ).props("flat dense no-caps")
                with ui.card().classes("w-full"):
                    ui.label("Fahrzeug anlegen").classes("text-subtitle1")
                    call_sign = ui.input("Funkrufname / Bezeichnung", placeholder="z. B. HLF 20")
                    plate = ui.input("Kennzeichen", placeholder="WES-…").props("maxlength=20")
                    initial_km = km_input("aktueller km-Stand")
                    unit = ui.select(unit_choice, value=0, label="Einheit")
                    vehicle_class = license_select(label="Nötige Führerscheinklasse")
                    ui.button(
                        "Fahrzeug anlegen",
                        on_click=lambda: act(
                            s.token,
                            lambda c, u, _ok: service.create_vehicle(
                                c,
                                u,
                                call_sign=call_sign.value,
                                plate=plate.value,
                                initial_km=initial_km.value,
                                unit_id=unit.value or None,
                                license_class=vehicle_class.value,
                                now=now(),
                            ),
                            changed,
                        ),
                    ).props("unelevated no-caps").classes("w-full")

            def users_panel(users: list[Any], units: list[Any]) -> None:
                for u in users:
                    with ui.card().props("flat bordered").classes("w-full q-pa-md gap-1"):
                        with ui.row().classes("w-full items-center no-wrap"):
                            with ui.column().classes("gap-0"):
                                ui.label(u["full_name"]).classes(
                                    "text-subtitle1 text-weight-medium"
                                )
                                caption = (
                                    f"{u['username']} · Kl. {u['license_class']} · "
                                    f"{u['unit_names'] or '–'}"
                                )
                                ui.label(caption).classes("text-caption muted break-words")
                            ui.space()
                            if u["is_admin"]:
                                ui.badge("Admin", color="primary")
                        if not u["active"]:
                            ui.label("deaktiviert").classes("text-negative text-caption")
                        with ui.row().classes("gap-1"):
                            ui.button(
                                "bearbeiten",
                                icon="edit",
                                on_click=lambda u=u: ui.navigate.to(f"/admin/users/{u['id']}"),
                            ).props("flat dense no-caps")
                            ui.button(
                                "Passwort",
                                icon="key",
                                on_click=lambda u=u: password_dialog(u),
                            ).props("flat dense no-caps")
                            if u["id"] != s.user["id"]:
                                ui.button(
                                    "deaktivieren" if u["active"] else "aktivieren",
                                    icon="block" if u["active"] else "check_circle",
                                    on_click=lambda u=u: act(
                                        s.token,
                                        lambda c, a, _ok: service.toggle_user(c, a, u["id"]),
                                        changed,
                                    ),
                                ).props("flat dense no-caps")
                with ui.card().classes("w-full"):
                    ui.label("Benutzer anlegen").classes("text-subtitle1")
                    full_name = ui.input("Voller Name").props("maxlength=100")
                    username = ui.input("Benutzername").props("autocapitalize=none")
                    password = ui.input(
                        "Startpasswort", password=True, password_toggle_button=True
                    ).props(NEW_PASSWORD_PROPS)
                    ui.label("Einheiten").classes("text-caption muted")
                    unit_boxes = {un["id"]: ui.checkbox(un["name"]) for un in units}
                    if not units:
                        ui.label("Zuerst Einheiten anlegen.").classes("muted")
                    user_class = license_select()
                    is_admin = ui.checkbox("Admin")
                    ui.button(
                        "Benutzer anlegen",
                        on_click=lambda: act(
                            s.token,
                            lambda c, a, _ok: service.create_user(
                                c,
                                a,
                                username=username.value,
                                full_name=full_name.value,
                                password=password.value,
                                unit_ids=[i for i, box in unit_boxes.items() if box.value],
                                is_admin=is_admin.value,
                                license_class=user_class.value,
                                now=now(),
                            ),
                            changed,
                        ),
                    ).props("unelevated no-caps").classes("w-full")

            def password_dialog(target: Any) -> None:
                with ui.dialog() as dialog, ui.card().classes("w-full max-w-sm"):
                    ui.label(f"Neues Passwort für {target['full_name']}").classes("text-subtitle1")
                    password = ui.input(
                        "Neues Passwort", password=True, password_toggle_button=True
                    ).props("autocomplete=new-password")

                    def save() -> None:
                        def done(_: Any) -> None:
                            dialog.close()
                            notify_ok("Passwort gesetzt. Der Benutzer wurde überall abgemeldet.")

                        act(
                            s.token,
                            lambda c, a, _ok: service.set_password(
                                c, a, target["id"], password.value
                            ),
                            done,
                        )

                    with ui.row().classes("w-full justify-end"):
                        ui.button("Abbrechen", on_click=dialog.close).props("flat no-caps")
                        ui.button("Setzen", on_click=save).props("unelevated no-caps")
                dialog.on("hide", dialog.delete)
                dialog.open()

            panels_content()

    @ui.page("/admin/users/{user_id}", title="Benutzer – Fahrtenbuch")
    def admin_user_page(request: Request, user_id: int) -> Any:
        s = admin_session(request)
        if not isinstance(s, Session):
            return s
        with connection() as conn:
            try:
                target = service.existing_user(conn, user_id)
            except NotFound as exc:
                return error_page(s.user, str(exc), 404)
            units = repo.list_units(conn)
            member_of = set(repo.user_unit_ids(conn, user_id))
            leads = set(repo.led_unit_ids(conn, user_id))

        with frame(s.user, "Benutzer bearbeiten"), ui.card().classes("w-full"):
            ui.label(f"Benutzername: {target['username']}").classes("muted")
            full_name = ui.input("Voller Name", value=target["full_name"]).props("maxlength=100")
            user_class = license_select(target["license_class"])
            ui.label("Klasse C darf auch Fahrzeuge der Klasse B fahren.").classes(
                "text-caption muted"
            )
            ui.label("Einheiten").classes("text-subtitle1 q-mt-sm")
            boxes: dict[int, tuple[ui.checkbox, ui.checkbox]] = {}
            with ui.grid(columns="1fr auto auto").classes("w-full items-center gap-x-2"):
                ui.label("Einheit").classes("text-caption muted")
                ui.label("Mitglied").classes("text-caption muted")
                ui.label("Führer").classes("text-caption muted")
                for un in units:
                    ui.label(un["name"]).classes("break-words")
                    member = labelled(
                        ui.checkbox(value=un["id"] in member_of), f"Mitglied {un['name']}"
                    )
                    leader = labelled(
                        ui.checkbox(value=un["id"] in leads), f"Einheitsführer {un['name']}"
                    )
                    boxes[un["id"]] = (member, leader)
            if not units:
                ui.label("Noch keine Einheiten angelegt.").classes("muted")
            ui.label(
                "Mitglieder sehen die Fahrzeuge der Einheit und können dort als Fahrer gewählt "
                "werden. Einheitsführer legen zusätzlich Benutzer für ihre Einheit an, schalten "
                "sie frei und sehen und exportieren deren Fahrten."
            ).classes("text-caption muted")
            is_admin = ui.checkbox(
                "Admin (sieht alle Fahrzeuge, darf verwalten und korrigieren)",
                value=bool(target["is_admin"]),
            )

            def save() -> None:
                act(
                    s.token,
                    lambda c, a, _ok: service.update_user(
                        c,
                        a,
                        user_id,
                        full_name=full_name.value,
                        is_admin=is_admin.value,
                        unit_ids=[i for i, (m, _l) in boxes.items() if m.value],
                        leader_unit_ids=[i for i, (_m, ld) in boxes.items() if ld.value],
                        license_class=user_class.value,
                    ),
                    lambda _: ui.navigate.to("/admin?ok=saved&tab=users"),
                )

            big_button("Speichern", "save", save)
            ui.link("Zurück zur Verwaltung", "/admin?tab=users")

    @ui.page("/admin/vehicles/{vehicle_id}", title="Fahrzeug bearbeiten – Fahrtenbuch")
    def admin_vehicle_page(request: Request, vehicle_id: int) -> Any:
        s = admin_session(request)
        if not isinstance(s, Session):
            return s
        with connection() as conn:
            try:
                vehicle = service.existing_vehicle(conn, vehicle_id)
            except NotFound as exc:
                return error_page(s.user, str(exc), 404)
            current_km = repo.last_km(conn, vehicle_id)
            first_km = repo.first_trip_km(conn, vehicle_id)
            unit_choice = unit_options(conn, "– keine (nur für Admins sichtbar) –")

        if first_km is not None:
            hint = f"höchstens {fmt_km(first_km)} km (Start der ersten Fahrt)"
        else:
            hint = "Ausgangsstand für die erste Fahrt"
        with frame(s.user, "Fahrzeug bearbeiten"), ui.card().classes("w-full"):
            call_sign = ui.input("Funkrufname / Bezeichnung", value=vehicle["call_sign"]).props(
                "maxlength=60"
            )
            plate = ui.input("Kennzeichen", value=vehicle["plate"]).props("maxlength=20")
            initial_km = km_input("km-Stand bei Aufnahme", vehicle["initial_km"]).props(
                f'hint="{hint}"'
            )
            ui.label(f"Aktuell gilt {fmt_km(current_km)} km als letzter Stand.").classes(
                "text-caption muted"
            )
            unit = ui.select(unit_choice, value=vehicle["unit_id"] or 0, label="Einheit")
            vehicle_class = license_select(vehicle["license_class"], "Nötige Führerscheinklasse")
            notes = ui.input(
                "Bemerkung", value=vehicle["notes"], placeholder="z. B. Fahrzeugtyp, Standort"
            ).props("maxlength=500")

            def save() -> None:
                act(
                    s.token,
                    lambda c, a, _ok: service.update_vehicle(
                        c,
                        a,
                        vehicle_id,
                        call_sign=call_sign.value,
                        plate=plate.value,
                        initial_km=initial_km.value,
                        notes=notes.value,
                        unit_id=unit.value or None,
                        license_class=vehicle_class.value,
                    ),
                    lambda _: ui.navigate.to("/admin?ok=saved&tab=vehicles"),
                )

            big_button("Speichern", "save", save)
            ui.link("Zurück zur Verwaltung", "/admin?tab=vehicles")

    @ui.page("/admin/vehicles/{vehicle_id}/qr", title="QR-Code – Fahrtenbuch")
    def admin_qr_page(request: Request, vehicle_id: int) -> Any:
        s = admin_session(request)
        if not isinstance(s, Session):
            return s
        with connection() as conn:
            try:
                vehicle = service.existing_vehicle(conn, vehicle_id)
            except NotFound as exc:
                return error_page(s.user, str(exc), 404)
        assert _settings is not None
        base = _settings.base_url or str(request.base_url).rstrip("/")
        url = f"{base}/v/{vehicle_id}"
        img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=20)
        svg = img.to_string(encoding="unicode")

        with frame(s.user, vehicle["call_sign"]), ui.card().classes("w-full items-center"):
            ui.label(vehicle["plate"]).classes("text-subtitle1")
            ui.html(svg, sanitize=False).classes("w-full max-w-xs")  # generated locally
            ui.label(url).classes("text-caption break-all")
            ui.label("Scannen öffnet die Seite des Fahrzeugs.").classes("text-caption muted")
            ui.button(
                "Drucken", icon="print", on_click=lambda: ui.run_javascript("window.print()")
            ).props("unelevated no-caps").classes("no-print")


def _esc(value: Any) -> str:
    return escape(str(value))
