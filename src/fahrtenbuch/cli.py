"""Command line administration: `fahrtenbuch-admin --help`."""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
from pathlib import Path

from . import auth, db, repo
from .settings import Settings
from .timeutil import now_local


def _ask_password() -> str:
    while True:
        pw = getpass.getpass("Passwort: ")
        if len(pw) < auth.MIN_PASSWORD_LENGTH:
            print(f"Mindestens {auth.MIN_PASSWORD_LENGTH} Zeichen.")
            continue
        if pw != getpass.getpass("Passwort wiederholen: "):
            print("Passwörter stimmen nicht überein.")
            continue
        return pw


def _backup(settings: Settings, target: Path) -> int:
    if not settings.db_path.exists():
        print(f"Datenbank nicht gefunden: {settings.db_path}", file=sys.stderr)
        return 1
    if target.exists():
        print(f"Zieldatei existiert bereits: {target}", file=sys.stderr)
        return 1
    src = db.connect(settings.db_path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)  # online backup, consistent while the app is running
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if result != "ok":
        print(f"Integritätsprüfung fehlgeschlagen: {result}", file=sys.stderr)
        return 1
    print(f"Sicherung geschrieben: {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fahrtenbuch-admin")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-user", help="Benutzer anlegen")
    p.add_argument("username")
    p.add_argument("full_name")
    p.add_argument("--admin", action="store_true")
    p.add_argument("--unit", action="append", default=[], help="Einheit (mehrfach möglich)")
    p.add_argument(
        "--lead", action="append", default=[], help="Einheit, die der Benutzer führt (mehrfach)"
    )
    p.add_argument("--license", choices=["B", "C"], default="B", help="Führerscheinklasse")
    p = sub.add_parser("set-password", help="Passwort setzen")
    p.add_argument("username")
    p = sub.add_parser("add-vehicle", help="Fahrzeug anlegen")
    p.add_argument("call_sign", help='z. B. "HLF 20"')
    p.add_argument("--plate", default="")
    p.add_argument("--initial-km", type=int, default=0)
    p.add_argument("--unit", help="Einheit des Fahrzeugs")
    p.add_argument(
        "--license", choices=["B", "C"], default="B", help="Nötige Führerscheinklasse (C = LKW)"
    )
    p = sub.add_parser("add-unit", help="Einheit anlegen")
    p.add_argument("name", help='z. B. "Löschzug Musterstadt"')
    p = sub.add_parser("backup", help="Konsistente Kopie der Datenbank schreiben")
    p.add_argument("target", type=Path, help="Zieldatei, darf noch nicht existieren")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "backup":
        return _backup(settings, args.target)
    db.init_db(settings.db_path)
    conn = db.connect(settings.db_path)
    now = now_local(settings)

    def unit_id(name: str) -> int:
        unit = repo.get_unit_by_name(conn, name)
        if unit is None:
            raise SystemExit(f"Einheit nicht gefunden: {name}")
        return unit["id"]

    try:
        if args.cmd == "create-user":
            if repo.get_user_by_username(conn, args.username):
                print("Benutzername existiert bereits.", file=sys.stderr)
                return 1
            unit_ids = [unit_id(name) for name in args.unit]
            leader_ids = [unit_id(name) for name in args.lead]
            pw_hash = auth.hash_password(_ask_password())
            uid = repo.create_user(
                conn, args.username, args.full_name, pw_hash, args.admin, now, args.license
            )
            repo.set_user_units(conn, uid, unit_ids, leader_ids)
            print(f"Benutzer {args.username} angelegt.")
        elif args.cmd == "set-password":
            user = repo.get_user_by_username(conn, args.username)
            if user is None:
                print("Benutzer nicht gefunden.", file=sys.stderr)
                return 1
            repo.set_password(conn, user["id"], auth.hash_password(_ask_password()))
            auth.delete_user_sessions(conn, user["id"])
            print("Passwort geändert.")
        elif args.cmd == "add-vehicle":
            uid = unit_id(args.unit) if args.unit else None
            repo.create_vehicle(
                conn, args.call_sign, args.plate, args.initial_km, now, uid, args.license
            )
            print(f"Fahrzeug {args.call_sign} angelegt.")
        elif args.cmd == "add-unit":
            if repo.get_unit_by_name(conn, args.name):
                print("Einheit existiert bereits.", file=sys.stderr)
                return 1
            repo.create_unit(conn, args.name, now)
            print(f"Einheit {args.name} angelegt.")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
