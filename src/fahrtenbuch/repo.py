"""Database queries for users, units, vehicles and trips."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from typing import Any

# Fields an admin may correct, mapped to their German labels for the change log.
CORRECTABLE_FIELDS = {
    "start_time": "Beginn",
    "end_time": "Ende",
    "start_km": "km Start",
    "end_km": "km Ende",
    "destination": "Fahrtziel",
    "reason": "Grund",
    "driver_id": "Fahrer",
}

_TRIP_SELECT = """
SELECT t.*, v.call_sign, v.plate, v.unit_id, un.name AS unit_name, d.full_name AS driver_name,
       c.full_name AS created_by_name, cl.full_name AS closed_by_name,
       CASE WHEN t.end_km IS NULL THEN NULL ELSE t.end_km - t.start_km END AS distance
FROM trips t
JOIN vehicles v ON v.id = t.vehicle_id
LEFT JOIN units un ON un.id = v.unit_id
JOIN users d ON d.id = t.driver_id
JOIN users c ON c.id = t.created_by
LEFT JOIN users cl ON cl.id = t.closed_by
"""


def _in_clause(column: str, ids: Iterable[int]) -> tuple[str, list[int]]:
    """SQL 'column IN (?, ...)'; an empty id list matches nothing."""
    ids = list(ids)
    if not ids:
        return "0", []
    return f"{column} IN ({', '.join('?' * len(ids))})", ids


# --- users -----------------------------------------------------------------


def create_user(
    conn: sqlite3.Connection,
    username: str,
    full_name: str,
    password_hash: str,
    is_admin: bool,
    now: str,
    license_class: str = "B",
) -> int:
    with conn:
        cur = conn.execute(
            """INSERT INTO users (username, full_name, password_hash, is_admin, license_class,
                                  created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (username, full_name, password_hash, int(is_admin), license_class, now),
        )
    return cur.lastrowid


def get_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(conn: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def list_users(conn: sqlite3.Connection, active_only: bool = False) -> list[sqlite3.Row]:
    sql = """SELECT u.*, (SELECT GROUP_CONCAT(n.name, ', ') FROM
                (SELECT un.name || CASE WHEN uu.is_leader THEN ' (Führung)' ELSE '' END AS name
                 FROM user_units uu JOIN units un ON un.id = uu.unit_id
                 WHERE uu.user_id = u.id ORDER BY un.name COLLATE NOCASE) n) AS unit_names
             FROM users u"""
    if active_only:
        sql += " WHERE u.active = 1"
    return conn.execute(sql + " ORDER BY u.full_name COLLATE NOCASE").fetchall()


def list_unit_members(conn: sqlite3.Connection, unit_id: int | None) -> list[sqlite3.Row]:
    """Active users assigned to a unit (with their is_leader flag)."""
    return conn.execute(
        """SELECT u.*, uu.is_leader FROM users u JOIN user_units uu ON uu.user_id = u.id
           WHERE uu.unit_id = ? AND u.active = 1 ORDER BY u.full_name COLLATE NOCASE""",
        (unit_id,),
    ).fetchall()


def update_user(
    conn: sqlite3.Connection, user_id: int, *, full_name: str, is_admin: bool, license_class: str
) -> None:
    with conn:
        conn.execute(
            "UPDATE users SET full_name = ?, is_admin = ?, license_class = ? WHERE id = ?",
            (full_name, int(is_admin), license_class, user_id),
        )


def set_password(conn: sqlite3.Connection, user_id: int, password_hash: str) -> None:
    with conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))


def set_user_active(conn: sqlite3.Connection, user_id: int, active: bool) -> None:
    with conn:
        conn.execute("UPDATE users SET active = ? WHERE id = ?", (int(active), user_id))


def user_unit_ids(conn: sqlite3.Connection, user_id: int) -> list[int]:
    rows = conn.execute("SELECT unit_id FROM user_units WHERE user_id = ?", (user_id,))
    return [r[0] for r in rows]


def led_unit_ids(conn: sqlite3.Connection, user_id: int) -> list[int]:
    """Units the user leads (Einheitsfuehrer)."""
    rows = conn.execute(
        "SELECT unit_id FROM user_units WHERE user_id = ? AND is_leader = 1", (user_id,)
    )
    return [r[0] for r in rows]


def set_user_units(
    conn: sqlite3.Connection,
    user_id: int,
    unit_ids: Iterable[int],
    leader_unit_ids: Iterable[int] = (),
) -> None:
    """Replace all memberships; leading a unit implies membership."""
    leader_ids = set(leader_unit_ids)
    with conn:
        conn.execute("DELETE FROM user_units WHERE user_id = ?", (user_id,))
        conn.executemany(
            "INSERT INTO user_units (user_id, unit_id, is_leader) VALUES (?, ?, ?)",
            [(user_id, uid, int(uid in leader_ids)) for uid in set(unit_ids) | leader_ids],
        )


def add_member(conn: sqlite3.Connection, user_id: int, unit_id: int) -> None:
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO user_units (user_id, unit_id) VALUES (?, ?)",
            (user_id, unit_id),
        )


def remove_member(conn: sqlite3.Connection, user_id: int, unit_id: int) -> None:
    with conn:
        conn.execute("DELETE FROM user_units WHERE user_id = ? AND unit_id = ?", (user_id, unit_id))


def membership(conn: sqlite3.Connection, user_id: int, unit_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM user_units WHERE user_id = ? AND unit_id = ?", (user_id, unit_id)
    ).fetchone()


# --- units -----------------------------------------------------------------


def create_unit(conn: sqlite3.Connection, name: str, now: str) -> int:
    with conn:
        cur = conn.execute("INSERT INTO units (name, created_at) VALUES (?, ?)", (name, now))
    return cur.lastrowid


def get_unit(conn: sqlite3.Connection, unit_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM units WHERE id = ?", (unit_id,)).fetchone()


def get_unit_by_name(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM units WHERE name = ?", (name,)).fetchone()


def rename_unit(conn: sqlite3.Connection, unit_id: int, name: str) -> None:
    with conn:
        conn.execute("UPDATE units SET name = ? WHERE id = ?", (name, unit_id))


def list_units(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT un.*,
                  (SELECT COUNT(*) FROM vehicles v WHERE v.unit_id = un.id) AS vehicle_count,
                  (SELECT COUNT(*) FROM user_units uu JOIN users u ON u.id = uu.user_id
                   WHERE uu.unit_id = un.id AND u.active = 1) AS member_count
           FROM units un ORDER BY un.name COLLATE NOCASE"""
    ).fetchall()


# --- vehicles --------------------------------------------------------------


def create_vehicle(
    conn: sqlite3.Connection,
    call_sign: str,
    plate: str,
    initial_km: int,
    now: str,
    unit_id: int | None = None,
    license_class: str = "B",
) -> int:
    with conn:
        cur = conn.execute(
            """INSERT INTO vehicles (call_sign, plate, initial_km, unit_id, license_class,
                                     created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (call_sign, plate, initial_km, unit_id, license_class, now),
        )
    return cur.lastrowid


def get_vehicle(conn: sqlite3.Connection, vehicle_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()


def update_vehicle(
    conn: sqlite3.Connection,
    vehicle_id: int,
    *,
    call_sign: str,
    plate: str,
    initial_km: int,
    notes: str,
    unit_id: int | None,
    license_class: str,
) -> None:
    with conn:
        conn.execute(
            """UPDATE vehicles SET call_sign = ?, plate = ?, initial_km = ?, notes = ?,
                                  unit_id = ?, license_class = ?
               WHERE id = ?""",
            (call_sign, plate, initial_km, notes, unit_id, license_class, vehicle_id),
        )


def set_vehicle_active(conn: sqlite3.Connection, vehicle_id: int, active: bool) -> None:
    with conn:
        conn.execute("UPDATE vehicles SET active = ? WHERE id = ?", (int(active), vehicle_id))


def list_vehicles(
    conn: sqlite3.Connection,
    active_only: bool = True,
    unit_ids: Iterable[int] | None = None,
) -> list[sqlite3.Row]:
    """Vehicles with status; unit_ids=None means all units (admins)."""
    sql = """
    SELECT v.*, un.name AS unit_name,
           MAX(v.initial_km, COALESCE((SELECT MAX(end_km) FROM trips
                                       WHERE vehicle_id = v.id), 0)) AS last_km,
           o.id AS open_trip_id, o.start_time AS open_since, u.full_name AS open_driver
    FROM vehicles v
    LEFT JOIN units un ON un.id = v.unit_id
    LEFT JOIN trips o ON o.vehicle_id = v.id AND o.end_time IS NULL
    LEFT JOIN users u ON u.id = o.driver_id
    """
    clauses: list[str] = []
    params: list[int] = []
    if active_only:
        clauses.append("v.active = 1")
    if unit_ids is not None:
        clause, params = _in_clause("v.unit_id", unit_ids)
        clauses.append(clause)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY un.name COLLATE NOCASE, v.call_sign COLLATE NOCASE"
    return conn.execute(sql, params).fetchall()


def last_km(conn: sqlite3.Connection, vehicle_id: int) -> int:
    """Highest known odometer reading: initial value or the end of any recorded trip."""
    row = conn.execute(
        """SELECT MAX(v.initial_km, COALESCE(MAX(t.end_km), 0))
           FROM vehicles v LEFT JOIN trips t ON t.vehicle_id = v.id
           WHERE v.id = ?""",
        (vehicle_id,),
    ).fetchone()
    return int(row[0] or 0)


def first_trip_km(conn: sqlite3.Connection, vehicle_id: int) -> int | None:
    """Lowest recorded start reading of a vehicle, None without trips."""
    row = conn.execute("SELECT MIN(start_km) FROM trips WHERE vehicle_id = ?", (vehicle_id,))
    return row.fetchone()[0]


# --- trips -----------------------------------------------------------------


def open_trip(conn: sqlite3.Connection, vehicle_id: int) -> sqlite3.Row | None:
    return conn.execute(
        _TRIP_SELECT + " WHERE t.vehicle_id = ? AND t.end_time IS NULL", (vehicle_id,)
    ).fetchone()


def get_trip(conn: sqlite3.Connection, trip_id: int) -> sqlite3.Row | None:
    return conn.execute(_TRIP_SELECT + " WHERE t.id = ?", (trip_id,)).fetchone()


def start_trip(
    conn: sqlite3.Connection,
    *,
    vehicle_id: int,
    driver_id: int,
    start_time: str,
    start_km: int,
    destination: str,
    reason: str,
    created_by: int,
    now: str,
) -> int:
    with conn:
        cur = conn.execute(
            """INSERT INTO trips (vehicle_id, driver_id, start_time, start_km, destination,
                                  reason, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (vehicle_id, driver_id, start_time, start_km, destination, reason, created_by, now),
        )
    return cur.lastrowid


def end_trip(
    conn: sqlite3.Connection,
    trip_id: int,
    *,
    end_time: str,
    end_km: int,
    closed_by: int,
) -> None:
    with conn:
        conn.execute(
            """UPDATE trips SET end_time = ?, end_km = ?, closed_by = ?
               WHERE id = ? AND end_time IS NULL""",
            (end_time, end_km, closed_by, trip_id),
        )


def list_trips(
    conn: sqlite3.Connection,
    *,
    vehicle_id: int | None = None,
    date_from: str | None = None,
    date_to_exclusive: str | None = None,
    unit_ids: Iterable[int] | None = None,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    """Trips, newest first; unit_ids=None means all units (admins)."""
    clauses: list[str] = []
    params: list[Any] = []
    if unit_ids is not None:
        clause, ids = _in_clause("v.unit_id", unit_ids)
        clauses.append(clause)
        params.extend(ids)
    if vehicle_id is not None:
        clauses.append("t.vehicle_id = ?")
        params.append(vehicle_id)
    if date_from:
        clauses.append("t.start_time >= ?")
        params.append(date_from)
    if date_to_exclusive:
        clauses.append("t.start_time < ?")
        params.append(date_to_exclusive)
    sql = _TRIP_SELECT
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY t.start_time DESC, t.id DESC"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return conn.execute(sql, params).fetchall()


def latest_trips(
    conn: sqlite3.Connection, unit_ids: Iterable[int] | None = None
) -> list[sqlite3.Row]:
    """The most recent trip of every vehicle (optionally limited to units), newest first."""
    sql = (
        _TRIP_SELECT
        + """ WHERE t.id = (SELECT t2.id FROM trips t2
                                         WHERE t2.vehicle_id = t.vehicle_id
                                         ORDER BY t2.start_time DESC, t2.id DESC LIMIT 1)"""
    )
    params: list[int] = []
    if unit_ids is not None:
        clause, params = _in_clause("v.unit_id", unit_ids)
        sql += " AND " + clause
    return conn.execute(sql + " ORDER BY t.start_time DESC, t.id DESC", params).fetchall()


def is_latest_trip(conn: sqlite3.Connection, trip_id: int, vehicle_id: int) -> bool:
    row = conn.execute(
        "SELECT id FROM trips WHERE vehicle_id = ? ORDER BY start_time DESC, id DESC LIMIT 1",
        (vehicle_id,),
    ).fetchone()
    return row is not None and row[0] == trip_id


def trip_changes(conn: sqlite3.Connection, trip_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT c.*, u.full_name AS changed_by_name FROM trip_changes c
           JOIN users u ON u.id = c.changed_by
           WHERE c.trip_id = ? ORDER BY c.changed_at, c.id""",
        (trip_id,),
    ).fetchall()


def correct_trip(
    conn: sqlite3.Connection,
    trip_id: int,
    changes: dict[str, tuple[Any, Any]],
    *,
    changed_by: int,
    note: str,
    now: str,
) -> None:
    """Apply corrections and log every changed field with old and new value."""
    unknown = set(changes) - set(CORRECTABLE_FIELDS)
    if unknown:
        raise ValueError(f"not correctable: {unknown}")
    with conn:
        for field, (old, new) in changes.items():
            conn.execute(f"UPDATE trips SET {field} = ? WHERE id = ?", (new, trip_id))
            conn.execute(
                """INSERT INTO trip_changes
                   (trip_id, changed_by, changed_at, field, old_value, new_value, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    trip_id,
                    changed_by,
                    now,
                    field,
                    None if old is None else str(old),
                    None if new is None else str(new),
                    note,
                ),
            )
