"""Business rules: permissions, validation and actions, independent of the web layer.

Every function takes an open connection and the acting user (dict from `load_user`).
Errors meant for the user are raised as FormError, NotFound, Forbidden or
NeedsConfirmation; the UI shows their message.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

from . import auth, repo
from .timeutil import MINUTE_FMT, fmt_km

LARGE_TRIP_KM = 1000
MAX_KM = 9_999_999
USERNAME_RE = re.compile(r"^[a-z0-9._-]{2,40}$")
# Driving licence classes, ordered: a higher class includes the lower ones (C includes B).
LICENSE_CLASSES = {"B": "Klasse B (PKW)", "C": "Klasse C (LKW)"}

User = dict[str, Any]


class FormError(ValueError):
    """Validation error with a message meant for the user."""


class NotFound(LookupError):
    """Object does not exist or is not visible for the user (answers like missing)."""


class Forbidden(PermissionError):
    """The user is known but lacks the role for this action."""


class NeedsConfirmation(Exception):
    """Plausibility warning: the action is repeated with confirm=True after the user agrees."""


# --- parsing -----------------------------------------------------------------


def required(value: str, label: str, max_len: int = 200) -> str:
    value = (value or "").strip()
    if not value:
        raise FormError(f"Bitte „{label}“ angeben.")
    if len(value) > max_len:
        raise FormError(f"„{label}“ ist zu lang (max. {max_len} Zeichen).")
    return value


def parse_km(value: str | int | float | None, label: str = "Kilometerstand") -> int:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    cleaned = re.sub(r"[.\s']", "", str(value if value is not None else ""))  # "12.345"
    if not cleaned.isdigit():
        raise FormError(f"Bitte „{label}“ als ganze Zahl angeben.")
    km = int(cleaned)
    if km > MAX_KM:
        raise FormError(f"„{label}“ ist unplausibel groß.")
    return km


def parse_dt(value: str | None, label: str) -> str:
    try:
        return datetime.fromisoformat((value or "").strip()).strftime(MINUTE_FMT)
    except ValueError as exc:
        raise FormError(f"Bitte „{label}“ als Datum und Uhrzeit angeben.") from exc


def parse_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def parse_license_class(value: Any) -> str:
    value = str(value or "").strip().upper()
    if value not in LICENSE_CLASSES:
        raise FormError("Bitte Führerscheinklasse B oder C auswählen.")
    return value


def safe_next(value: str) -> str:
    """Only allow local redirect targets."""
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


# --- users and permissions -----------------------------------------------------


def load_user(conn: sqlite3.Connection, token: str | None) -> User | None:
    """The logged-in user for a session token, with the units they may manage."""
    row = auth.user_for_token(conn, token) if token else None
    if row is None:
        return None
    user = dict(row)
    # Units this user may manage and export: all for admins, led units for leaders.
    user["led_unit_ids"] = (
        [u["id"] for u in repo.list_units(conn)]
        if user["is_admin"]
        else repo.led_unit_ids(conn, user["id"])
    )
    return user


def is_leader(user: User) -> bool:
    return bool(user["is_admin"] or user["led_unit_ids"])


def require_admin(user: User) -> None:
    if not user["is_admin"]:
        raise Forbidden("Diese Seite ist nur für Administratoren.")


def require_leader(user: User) -> None:
    if not is_leader(user):
        raise Forbidden("Diese Seite ist nur für Einheitsführer und Admins.")


def visible_units(conn: sqlite3.Connection, user: User) -> list[int] | None:
    """Unit ids the user may see; None = all (admins)."""
    if user["is_admin"]:
        return None
    return repo.user_unit_ids(conn, user["id"])


def can_see_unit(conn: sqlite3.Connection, user: User, unit_id: int | None) -> bool:
    units = visible_units(conn, user)
    return units is None or unit_id in units


def overview_units(user: User) -> list[int] | None:
    """Units whose full trip history the user may list and export; None = all (admins).

    Plain members only see the latest trip per vehicle (dashboard).
    """
    if user["is_admin"]:
        return None
    if not user["led_unit_ids"]:
        raise Forbidden("Die Fahrtenübersicht ist nur für Admins und Einheitsführer.")
    return user["led_unit_ids"]


def can_view_trip(conn: sqlite3.Connection, user: User, trip: sqlite3.Row) -> bool:
    """Admins and leaders of the unit: every trip. Members: only the vehicle's latest."""
    if user["is_admin"] or trip["unit_id"] in user["led_unit_ids"]:
        return True
    return can_see_unit(conn, user, trip["unit_id"]) and repo.is_latest_trip(
        conn, trip["id"], trip["vehicle_id"]
    )


# --- dashboard and vehicles ----------------------------------------------------


def licensed_for(driver: Any, vehicle: Any) -> bool:
    """Whether the driver's licence class covers the vehicle (C includes B)."""
    order = list(LICENSE_CLASSES)
    return order.index(driver["license_class"]) >= order.index(vehicle["license_class"])


def may_start(user: User, vehicle: Any) -> bool:
    """Members only start trips on vehicles they may drive themselves.

    Admins may record trips for other (licensed) drivers.
    """
    return bool(user["is_admin"]) or licensed_for(user, vehicle)


def dashboard(conn: sqlite3.Connection, user: User) -> dict[str, Any]:
    units = visible_units(conn, user)
    vehicles = repo.list_vehicles(conn, unit_ids=units)
    return {
        "vehicles": vehicles,
        "startable": {v["id"] for v in vehicles if may_start(user, v)},
        "recent": repo.latest_trips(conn, unit_ids=units),
    }


def active_vehicle(conn: sqlite3.Connection, user: User, vehicle_id: int) -> sqlite3.Row:
    vehicle = repo.get_vehicle(conn, vehicle_id)
    # Vehicles of other units answer like missing ones (no information leak).
    if vehicle is None or not vehicle["active"] or not can_see_unit(conn, user, vehicle["unit_id"]):
        raise NotFound("Fahrzeug nicht gefunden oder außer Dienst.")
    return vehicle


def drivers_for(conn: sqlite3.Connection, user: User, vehicle: sqlite3.Row) -> list[Any]:
    """Possible drivers: active members of the vehicle's unit plus the current user,
    each only with a licence class that covers the vehicle."""
    drivers: list[Any] = list(repo.list_unit_members(conn, vehicle["unit_id"]))
    if all(d["id"] != user["id"] for d in drivers):
        drivers = sorted([*drivers, user], key=lambda d: d["full_name"].lower())
    return [d for d in drivers if licensed_for(d, vehicle)]


def license_hint(vehicle: Any) -> str:
    return f"Für {vehicle['call_sign']} ist ein Führerschein der Klasse C nötig."


def _parse_driver(value: Any, default_id: int, allowed: Iterable[Any]) -> int:
    if value in (None, ""):
        return default_id
    if str(value).isdigit() and int(value) in {d["id"] for d in allowed}:
        return int(value)
    raise FormError("Bitte einen gültigen Fahrer auswählen.")


def start_trip(
    conn: sqlite3.Connection,
    user: User,
    vehicle_id: int,
    values: dict[str, Any],
    *,
    now: str,
    confirm: bool = False,
) -> int:
    """Start a trip; values: start_time, start_km, destination, reason, driver_id."""
    vehicle = active_vehicle(conn, user, vehicle_id)
    if not may_start(user, vehicle):
        raise FormError(license_hint(vehicle))
    if repo.open_trip(conn, vehicle_id):
        raise FormError("Für dieses Fahrzeug läuft bereits eine Fahrt.")
    start_time = parse_dt(values.get("start_time"), "Beginn")
    start_km = parse_km(values.get("start_km"), "km-Stand Start")
    destination = required(values.get("destination", ""), "Fahrtziel")
    reason = required(values.get("reason", ""), "Grund der Fahrt")
    drivers = drivers_for(conn, user, vehicle)
    driver_id = _parse_driver(values.get("driver_id"), user["id"], drivers)
    if driver_id not in {d["id"] for d in drivers}:  # default (own id) without licence
        raise FormError(f"Bitte einen Fahrer auswählen. {license_hint(vehicle)}")

    last = repo.last_km(conn, vehicle_id)
    if start_km != last and not confirm:
        if start_km < last:
            raise NeedsConfirmation(
                f"Der km-Stand ist kleiner als der zuletzt erfasste ({fmt_km(last)} km). "
                "Bitte Eingabe prüfen."
            )
        raise NeedsConfirmation(
            f"Seit dem zuletzt erfassten Stand ({fmt_km(last)} km) fehlen "
            f"{fmt_km(start_km - last)} km. Wurde eine Fahrt nicht eingetragen?"
        )
    try:
        return repo.start_trip(
            conn,
            vehicle_id=vehicle_id,
            driver_id=driver_id,
            start_time=start_time,
            start_km=start_km,
            destination=destination,
            reason=reason,
            created_by=user["id"],
            now=now,
        )
    except sqlite3.IntegrityError as exc:
        raise FormError("Für dieses Fahrzeug wurde gerade eine Fahrt gestartet.") from exc


def end_trip(
    conn: sqlite3.Connection,
    user: User,
    vehicle_id: int,
    trip_id: int,
    values: dict[str, Any],
    *,
    confirm: bool = False,
) -> None:
    """End the running trip; trip_id guards against a trip changed meanwhile."""
    active_vehicle(conn, user, vehicle_id)
    trip = repo.open_trip(conn, vehicle_id)
    if trip is None or trip["id"] != trip_id:
        raise FormError("Diese Fahrt ist bereits beendet oder wurde geändert.")
    end_time = parse_dt(values.get("end_time"), "Ende")
    end_km = parse_km(values.get("end_km"), "km-Stand Ende")
    if end_time < trip["start_time"]:
        raise FormError("Das Fahrtende liegt vor dem Fahrtbeginn.")
    if end_km < trip["start_km"]:
        raise FormError(
            f"Der km-Stand Ende ist kleiner als der km-Stand Start ({fmt_km(trip['start_km'])} km)."
        )
    distance = end_km - trip["start_km"]
    if distance > LARGE_TRIP_KM and not confirm:
        raise NeedsConfirmation(f"Die Fahrt wäre {fmt_km(distance)} km lang. Bitte Eingabe prüfen.")
    repo.end_trip(conn, trip["id"], end_time=end_time, end_km=end_km, closed_by=user["id"])


# --- trips ---------------------------------------------------------------------


def trip_filter(vehicle: str | int | None, date_from: str, date_to: str) -> dict[str, Any]:
    d_from, d_to = parse_date(date_from), parse_date(date_to)
    vehicle = "" if vehicle is None else str(vehicle)
    return {
        "vehicle_id": int(vehicle) if vehicle.isdigit() else None,
        "date_from": d_from.isoformat() if d_from else None,
        "date_to_exclusive": (d_to + timedelta(days=1)).isoformat() if d_to else None,
    }


def list_trips(
    conn: sqlite3.Connection,
    user: User,
    vehicle: str | int | None = "",
    date_from: str = "",
    date_to: str = "",
    limit: int | None = 500,
) -> list[sqlite3.Row]:
    return repo.list_trips(
        conn, **trip_filter(vehicle, date_from, date_to), unit_ids=overview_units(user), limit=limit
    )


def overview_vehicles(conn: sqlite3.Connection, user: User) -> list[sqlite3.Row]:
    return repo.list_vehicles(conn, active_only=False, unit_ids=overview_units(user))


def existing_trip(conn: sqlite3.Connection, user: User, trip_id: int) -> sqlite3.Row:
    trip = repo.get_trip(conn, trip_id)
    if trip is None or not can_view_trip(conn, user, trip):
        raise NotFound("Fahrt nicht gefunden.")
    return trip


def correction_drivers(conn: sqlite3.Connection, trip: sqlite3.Row) -> list[sqlite3.Row]:
    """Active users plus the trip's current driver (who may be deactivated meanwhile)."""
    return [u for u in repo.list_users(conn) if u["active"] or u["id"] == trip["driver_id"]]


def correct_trip(
    conn: sqlite3.Connection, admin: User, trip_id: int, values: dict[str, Any], *, now: str
) -> None:
    require_admin(admin)
    trip = existing_trip(conn, admin, trip_id)
    note = required(values.get("note", ""), "Begründung der Korrektur", 500)
    new: dict[str, Any] = {
        "start_time": parse_dt(values.get("start_time"), "Beginn"),
        "start_km": parse_km(values.get("start_km"), "km Start"),
        "destination": required(values.get("destination", ""), "Fahrtziel"),
        "reason": required(values.get("reason", ""), "Grund"),
        "driver_id": _parse_driver(
            values.get("driver_id"), trip["driver_id"], correction_drivers(conn, trip)
        ),
    }
    if trip["end_time"] is not None:
        new["end_time"] = parse_dt(values.get("end_time"), "Ende")
        new["end_km"] = parse_km(values.get("end_km"), "km Ende")
        if new["end_km"] < new["start_km"]:
            raise FormError("km Ende muss größer oder gleich km Start sein.")
        if new["end_time"] < new["start_time"]:
            raise FormError("Das Ende liegt vor dem Beginn.")
    changes = {f: (trip[f], v) for f, v in new.items() if trip[f] != v}
    if not changes:
        raise FormError("Es wurde nichts geändert.")
    repo.correct_trip(conn, trip_id, changes, changed_by=admin["id"], note=note, now=now)


# --- own account -----------------------------------------------------------------


def change_password(
    conn: sqlite3.Connection, user: User, current: str, new: str, repeat: str, keep_token: str
) -> None:
    """Change the own password and log out all other devices."""
    if not auth.verify_password(current or "", user["password_hash"]):
        raise FormError("Das aktuelle Passwort ist falsch.")
    if len(new or "") < auth.MIN_PASSWORD_LENGTH:
        raise FormError(f"Das neue Passwort braucht mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen.")
    if new != repeat:
        raise FormError("Die neuen Passwörter stimmen nicht überein.")
    repo.set_password(conn, user["id"], auth.hash_password(new))
    auth.delete_other_sessions(conn, user["id"], keep_token)


# --- administration ----------------------------------------------------------------


def _unit_id(conn: sqlite3.Connection, value: Any) -> int | None:
    if value in (None, ""):
        return None
    if not str(value).isdigit() or repo.get_unit(conn, int(value)) is None:
        raise FormError("Bitte eine gültige Einheit auswählen.")
    return int(value)


def _unit_ids(conn: sqlite3.Connection, values: Iterable[Any]) -> list[int]:
    known = {u["id"] for u in repo.list_units(conn)}
    ids = [int(v) for v in values if str(v).isdigit()]
    if len(ids) != len(list(values)) or not set(ids) <= known:
        raise FormError("Unbekannte Einheit ausgewählt.")
    return ids


def _unit_name(conn: sqlite3.Connection, name: str, unit_id: int | None) -> str:
    name = required(name, "Name der Einheit", 80)
    other = repo.get_unit_by_name(conn, name)
    if other is not None and other["id"] != unit_id:
        raise FormError("Eine Einheit mit diesem Namen gibt es schon.")
    return name


def create_unit(conn: sqlite3.Connection, admin: User, name: str, *, now: str) -> int:
    require_admin(admin)
    return repo.create_unit(conn, _unit_name(conn, name, None), now)


def rename_unit(conn: sqlite3.Connection, admin: User, unit_id: int, name: str) -> None:
    require_admin(admin)
    if repo.get_unit(conn, unit_id) is None:
        raise NotFound("Einheit nicht gefunden.")
    repo.rename_unit(conn, unit_id, _unit_name(conn, name, unit_id))


def _new_user(
    conn: sqlite3.Connection, username: str, full_name: str, password: str
) -> tuple[str, str, str]:
    """Validate username, full name and start password of a new user."""
    username = (username or "").strip().lower()
    full_name = (full_name or "").strip()
    if not USERNAME_RE.match(username):
        raise FormError("Benutzername: 2–40 Zeichen, nur a–z, 0–9, Punkt, Binde- und Unterstrich.")
    if not full_name or len(full_name) > 100:
        raise FormError("Bitte den vollen Namen angeben.")
    if len(password or "") < auth.MIN_PASSWORD_LENGTH:
        raise FormError(f"Das Passwort braucht mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen.")
    if repo.get_user_by_username(conn, username):
        raise FormError("Diesen Benutzernamen gibt es schon.")
    return username, full_name, password


def create_user(
    conn: sqlite3.Connection,
    admin: User,
    *,
    username: str,
    full_name: str,
    password: str,
    unit_ids: Iterable[Any] = (),
    is_admin: bool = False,
    license_class: Any = "B",
    now: str,
) -> int:
    require_admin(admin)
    username, full_name, password = _new_user(conn, username, full_name, password)
    units = _unit_ids(conn, list(unit_ids))
    license_class = parse_license_class(license_class)
    user_id = repo.create_user(
        conn, username, full_name, auth.hash_password(password), bool(is_admin), now, license_class
    )
    repo.set_user_units(conn, user_id, units)
    return user_id


def create_initial_admin(conn: sqlite3.Connection, username: str, *, now: str) -> str | None:
    """On an empty database create an admin with a random password; returns the password."""
    if not username or conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return None
    if not USERNAME_RE.match(username):
        raise FormError(f"FB_INITIAL_ADMIN ist kein gültiger Benutzername: {username!r}")
    password = secrets.token_urlsafe(12)
    repo.create_user(conn, username, "Administrator", auth.hash_password(password), True, now)
    return password


def existing_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row:
    target = repo.get_user(conn, user_id)
    if target is None:
        raise NotFound("Benutzer nicht gefunden.")
    return target


def update_user(
    conn: sqlite3.Connection,
    admin: User,
    user_id: int,
    *,
    full_name: str,
    is_admin: bool,
    unit_ids: Iterable[Any],
    leader_unit_ids: Iterable[Any],
    license_class: Any = None,
) -> None:
    """license_class=None keeps the current class."""
    require_admin(admin)
    target = existing_user(conn, user_id)
    full_name = required(full_name, "Voller Name", 100)
    units = _unit_ids(conn, list(unit_ids))
    leads = _unit_ids(conn, list(leader_unit_ids))
    license_class = (
        target["license_class"] if license_class is None else parse_license_class(license_class)
    )
    if target["id"] == admin["id"] and not is_admin:
        raise FormError("Du kannst dir die Admin-Rechte nicht selbst entziehen.")
    repo.update_user(
        conn, user_id, full_name=full_name, is_admin=bool(is_admin), license_class=license_class
    )
    repo.set_user_units(conn, user_id, units, leads)


def set_password(conn: sqlite3.Connection, admin: User, user_id: int, password: str) -> None:
    require_admin(admin)
    existing_user(conn, user_id)
    if len(password or "") < auth.MIN_PASSWORD_LENGTH:
        raise FormError(f"Das Passwort braucht mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen.")
    repo.set_password(conn, user_id, auth.hash_password(password))
    auth.delete_user_sessions(conn, user_id)


def toggle_user(conn: sqlite3.Connection, admin: User, user_id: int) -> bool:
    """Activate or deactivate a user; returns the new state."""
    require_admin(admin)
    target = existing_user(conn, user_id)
    if target["id"] == admin["id"]:
        raise FormError("Du kannst dich nicht selbst deaktivieren.")
    repo.set_user_active(conn, user_id, not target["active"])
    if target["active"]:
        auth.delete_user_sessions(conn, user_id)
    return not target["active"]


def existing_vehicle(conn: sqlite3.Connection, vehicle_id: int) -> sqlite3.Row:
    vehicle = repo.get_vehicle(conn, vehicle_id)
    if vehicle is None:
        raise NotFound("Fahrzeug nicht gefunden.")
    return vehicle


def create_vehicle(
    conn: sqlite3.Connection,
    admin: User,
    *,
    call_sign: str,
    plate: str = "",
    initial_km: Any = 0,
    unit_id: Any = None,
    license_class: Any = "B",
    now: str,
) -> int:
    require_admin(admin)
    call_sign = required(call_sign, "Funkrufname / Bezeichnung", 60)
    plate = (plate or "").strip()
    if len(plate) > 20:
        raise FormError("Das Kennzeichen ist zu lang (max. 20 Zeichen).")
    km = parse_km(initial_km if initial_km not in (None, "") else 0, "aktueller km-Stand")
    return repo.create_vehicle(
        conn, call_sign, plate, km, now, _unit_id(conn, unit_id), parse_license_class(license_class)
    )


def update_vehicle(
    conn: sqlite3.Connection,
    admin: User,
    vehicle_id: int,
    *,
    call_sign: str,
    plate: str,
    initial_km: Any,
    notes: str,
    unit_id: Any,
    license_class: Any = None,
) -> None:
    """license_class=None keeps the current class."""
    require_admin(admin)
    vehicle = existing_vehicle(conn, vehicle_id)
    license_class = (
        vehicle["license_class"] if license_class is None else parse_license_class(license_class)
    )
    call_sign = required(call_sign, "Funkrufname / Bezeichnung", 60)
    plate = (plate or "").strip()
    if len(plate) > 20:
        raise FormError("Das Kennzeichen ist zu lang (max. 20 Zeichen).")
    km = parse_km(initial_km if initial_km not in (None, "") else 0, "km-Stand bei Aufnahme")
    first_km = repo.first_trip_km(conn, vehicle_id)
    if first_km is not None and km > first_km:
        raise FormError(
            f"Der km-Stand bei Aufnahme darf nicht über dem Start der ersten "
            f"erfassten Fahrt liegen ({fmt_km(first_km)} km)."
        )
    notes = (notes or "").strip()
    if len(notes) > 500:
        raise FormError("Die Bemerkung ist zu lang (max. 500 Zeichen).")
    repo.update_vehicle(
        conn,
        vehicle_id,
        call_sign=call_sign,
        plate=plate,
        initial_km=km,
        notes=notes,
        unit_id=_unit_id(conn, unit_id),
        license_class=license_class,
    )


def toggle_vehicle(conn: sqlite3.Connection, admin: User, vehicle_id: int) -> bool:
    require_admin(admin)
    vehicle = existing_vehicle(conn, vehicle_id)
    repo.set_vehicle_active(conn, vehicle_id, not vehicle["active"])
    return not vehicle["active"]


# --- unit leaders (Einheitsfuehrer) -----------------------------------------------------


def led_units(conn: sqlite3.Connection, leader: User) -> list[dict[str, Any]]:
    require_leader(leader)
    return [
        {"unit": u, "members": repo.list_unit_members(conn, u["id"])}
        for u in repo.list_units(conn)
        if u["id"] in leader["led_unit_ids"]
    ]


def _led_unit(conn: sqlite3.Connection, leader: User, unit_id: int) -> sqlite3.Row:
    require_leader(leader)
    unit = repo.get_unit(conn, unit_id)
    if unit is None or unit_id not in leader["led_unit_ids"]:
        raise NotFound("Einheit nicht gefunden.")
    return unit


def unit_create_user(
    conn: sqlite3.Connection,
    leader: User,
    unit_id: int,
    *,
    username: str,
    full_name: str,
    password: str,
    now: str,
) -> int:
    _led_unit(conn, leader, unit_id)
    username, full_name, password = _new_user(conn, username, full_name, password)
    user_id = repo.create_user(conn, username, full_name, auth.hash_password(password), False, now)
    repo.add_member(conn, user_id, unit_id)
    return user_id


def unit_add_member(conn: sqlite3.Connection, leader: User, unit_id: int, username: str) -> str:
    """Unlock an existing user for the unit; returns the user's full name."""
    unit = _led_unit(conn, leader, unit_id)
    target = repo.get_user_by_username(conn, (username or "").strip().lower())
    if target is None or not target["active"]:
        raise FormError("Kein aktiver Benutzer mit diesem Benutzernamen gefunden.")
    if repo.membership(conn, target["id"], unit_id):
        raise FormError(f"{target['full_name']} gehört bereits zu {unit['name']}.")
    repo.add_member(conn, target["id"], unit_id)
    return target["full_name"]


def unit_remove_member(conn: sqlite3.Connection, leader: User, unit_id: int, user_id: int) -> None:
    _led_unit(conn, leader, unit_id)
    member = repo.membership(conn, user_id, unit_id)
    if member is None:
        raise NotFound("Benutzer gehört nicht zu dieser Einheit.")
    if member["is_leader"] and not leader["is_admin"]:
        raise FormError("Einheitsführer können nur von einem Admin entfernt werden.")
    repo.remove_member(conn, user_id, unit_id)
