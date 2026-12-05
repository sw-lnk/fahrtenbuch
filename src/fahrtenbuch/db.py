"""SQLite connection handling and schema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    -- Driving licence class: 'B' (car) or 'C' (truck, includes B).
    license_class TEXT NOT NULL DEFAULT 'B',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY,
    call_sign TEXT NOT NULL,
    plate TEXT NOT NULL DEFAULT '',
    initial_km INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    unit_id INTEGER REFERENCES units(id),
    active INTEGER NOT NULL DEFAULT 1,
    -- Licence class needed to drive the vehicle: 'B' (car) or 'C' (truck).
    license_class TEXT NOT NULL DEFAULT 'B',
    created_at TEXT NOT NULL
);

-- Organisational units (e.g. Loeschzug, Loeschgruppe). A vehicle belongs to one unit,
-- a user can be member of several units and only sees vehicles of these units.
CREATE TABLE IF NOT EXISTS units (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL
);

-- is_leader: unit leader (Einheitsfuehrer) may add members to this unit and export its trips.
CREATE TABLE IF NOT EXISTS user_units (
    user_id INTEGER NOT NULL REFERENCES users(id),
    unit_id INTEGER NOT NULL REFERENCES units(id),
    is_leader INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, unit_id)
);

CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    driver_id INTEGER NOT NULL REFERENCES users(id),
    start_time TEXT NOT NULL,
    end_time TEXT,
    start_km INTEGER NOT NULL,
    end_km INTEGER,
    destination TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_by INTEGER NOT NULL REFERENCES users(id),
    closed_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    CHECK (end_km IS NULL OR end_km >= start_km)
);

-- At most one running trip per vehicle.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_trip_per_vehicle
    ON trips(vehicle_id) WHERE end_time IS NULL;

CREATE INDEX IF NOT EXISTS trips_start_time ON trips(start_time);

-- Audit trail for corrections (replaces crossing out in the paper logbook).
CREATE TABLE IF NOT EXISTS trip_changes (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    changed_by INTEGER NOT NULL REFERENCES users(id),
    changed_at TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    note TEXT NOT NULL
);
"""


# Columns added after the first release: (table, column, definition).
MIGRATIONS = [
    ("vehicles", "notes", "TEXT NOT NULL DEFAULT ''"),
    ("vehicles", "unit_id", "INTEGER REFERENCES units(id)"),
    ("user_units", "is_leader", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "license_class", "TEXT NOT NULL DEFAULT 'B'"),
    ("vehicles", "license_class", "TEXT NOT NULL DEFAULT 'B'"),
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, definition in MIGRATIONS:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()
