"""Driving licence classes: drivers only get vehicles their class covers (C includes B)."""

from __future__ import annotations

import sqlite3

import pytest
from nicegui import ui

from fahrtenbuch import db, repo, service
from fahrtenbuch.service import FormError

from .test_service import NOW, start


@pytest.fixture
def truck(conn, users):
    """HLF 20 (vehicle 1, unit Nord) needs class C; Berta Beide (id 4) holds class C."""
    admin = users("admin")
    edit = {"call_sign": "HLF 20", "plate": "XX-FW 1", "initial_km": "10000", "notes": ""}
    service.update_vehicle(conn, admin, 1, **edit, unit_id=1, license_class="C")
    service.update_user(
        conn, admin, 4, full_name="Berta Beide", is_admin=False, unit_ids=[1, 2],
        leader_unit_ids=[], license_class="C",
    )  # fmt: skip
    return repo.get_vehicle(conn, 1)


def test_defaults_are_class_b(conn):
    assert {u["license_class"] for u in repo.list_users(conn)} == {"B"}
    assert {v["license_class"] for v in repo.list_vehicles(conn, active_only=False)} == {"B"}


def test_licensed_for():
    b, c = {"license_class": "B"}, {"license_class": "C"}
    assert service.licensed_for(b, b) and service.licensed_for(c, b) and service.licensed_for(c, c)
    assert not service.licensed_for(b, c)


def test_class_b_driver_cannot_start_truck(conn, users, truck):
    driver = users("fahrer")
    assert 1 not in service.dashboard(conn, driver)["startable"]
    with pytest.raises(FormError, match="Klasse C"):
        start(conn, driver)
    with pytest.raises(FormError, match="Klasse C"):
        start(conn, driver, driver_id=4)  # not even for a licensed colleague
    assert repo.open_trip(conn, 1) is None


def test_truck_driver_list_only_class_c(conn, users, truck):
    berta = users("beide")
    assert 1 in service.dashboard(conn, berta)["startable"]
    assert [d["full_name"] for d in service.drivers_for(conn, berta, truck)] == ["Berta Beide"]
    with pytest.raises(FormError, match="Fahrer"):
        start(conn, berta, driver_id=2)  # Max Muster, class B
    start(conn, berta)
    assert repo.open_trip(conn, 1)["driver_name"] == "Berta Beide"


def test_class_b_member_may_end_running_truck_trip(conn, users, truck):
    trip_id = start(conn, users("beide"))
    service.end_trip(
        conn, users("fahrer"), 1, trip_id, {"end_time": "2026-11-30T12:00", "end_km": "10010"}
    )
    assert repo.get_trip(conn, trip_id)["end_km"] == 10010


def test_admin_records_truck_trip_for_licensed_driver(conn, users, truck):
    admin = users("admin")  # class B, but admins may record trips for others
    with pytest.raises(FormError, match="Fahrer auswählen"):
        start(conn, admin)  # default driver is the admin, who lacks class C
    start(conn, admin, driver_id=4)
    assert repo.open_trip(conn, 1)["driver_name"] == "Berta Beide"


def test_class_c_driver_drives_cars(conn, users, truck):
    berta = users("beide")
    start(conn, berta, vehicle_id=2, start_km="5000")  # TLF 3000, class B
    assert repo.open_trip(conn, 2)["driver_name"] == "Berta Beide"


def test_license_class_validation(conn, users):
    admin = users("admin")
    with pytest.raises(FormError, match="Führerscheinklasse"):
        service.create_vehicle(conn, admin, call_sign="ELW", license_class="D", now=NOW)
    uid = service.create_user(
        conn, admin, username="neu", full_name="Erika", password="langes-passwort",
        license_class="c", now=NOW,
    )  # fmt: skip
    assert repo.get_user(conn, uid)["license_class"] == "C"


def test_update_without_class_keeps_it(conn, users, truck):
    admin = users("admin")
    edit = {"call_sign": "HLF 20", "plate": "", "initial_km": "10000", "notes": "", "unit_id": 1}
    service.update_vehicle(conn, admin, 1, **edit)
    assert repo.get_vehicle(conn, 1)["license_class"] == "C"


def test_migration_adds_license_columns(tmp_path):
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL, "
        "full_name TEXT NOT NULL, password_hash TEXT NOT NULL, is_admin INTEGER NOT NULL "
        "DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)"
    )
    old.execute(
        "CREATE TABLE vehicles (id INTEGER PRIMARY KEY, call_sign TEXT NOT NULL, "
        "plate TEXT NOT NULL DEFAULT '', initial_km INTEGER NOT NULL DEFAULT 0, "
        "active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)"
    )
    old.execute("INSERT INTO users (username, full_name, password_hash, created_at) "
                "VALUES ('x', 'X', 'h', 't')")  # fmt: skip
    old.execute("INSERT INTO vehicles (call_sign, created_at) VALUES ('ELW', 't')")
    old.commit()
    old.close()
    db.init_db(path)
    conn = db.connect(path)
    assert conn.execute("SELECT license_class FROM users").fetchone()[0] == "B"
    assert conn.execute("SELECT license_class FROM vehicles").fetchone()[0] == "B"
    conn.close()


# --- pages ---------------------------------------------------------------------------


async def test_dashboard_marks_truck_for_class_b(ui_user, truck):
    user = await ui_user("fahrer")
    await user.open("/")
    await user.should_see("Nur mit Führerschein Klasse C")
    await user.should_not_see("Fahrt starten ›")
    await user.open("/v/1")
    await user.should_see("Für HLF 20 ist ein Führerschein der Klasse C nötig.")
    await user.should_not_see(kind=ui.button, content="Fahrt starten")


async def test_truck_page_for_class_c(ui_user, truck):
    user = await ui_user("beide")
    await user.open("/")
    await user.should_see("Fahrt starten ›")
    await user.open("/v/1")
    await user.should_see(kind=ui.button, content="Fahrt starten")
    driver = user.find(kind=ui.select, content="Fahrer").elements.pop()
    assert list(driver.options) == [4]


async def test_admin_sets_license_classes(ui_user, conn):
    user = await ui_user("admin")
    await user.open("/admin/vehicles/1")
    user.find(kind=ui.select, content="Nötige Führerscheinklasse").elements.pop().set_value("C")
    user.find(kind=ui.button, content="Speichern").click()
    await user.should_see("Gespeichert.")
    assert repo.get_vehicle(conn, 1)["license_class"] == "C"
    await user.open("/admin/users/2")
    user.find(kind=ui.select, content="Führerscheinklasse").elements.pop().set_value("C")
    user.find(kind=ui.button, content="Speichern").click()
    await user.should_see("Gespeichert.")
    assert repo.get_user(conn, 2)["license_class"] == "C"
