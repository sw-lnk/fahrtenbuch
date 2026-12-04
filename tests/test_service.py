"""Business rules (permissions, plausibility, roles) on the service layer."""

from __future__ import annotations

import sqlite3

import pytest

from fahrtenbuch import auth, db, repo, service
from fahrtenbuch.service import Forbidden, FormError, NeedsConfirmation, NotFound

from .conftest import PASSWORD

NOW = "2026-11-30T09:00"
START = {
    "start_time": "2026-11-30T10:00",
    "start_km": "10000",
    "destination": "Wache Nord",
    "reason": "Übung",
}


def start(conn, user, vehicle_id=1, **values):
    return service.start_trip(conn, user, vehicle_id, {**START, **values}, now=NOW)


def end(conn, user, trip_id, vehicle_id=1, **values):
    service.end_trip(conn, user, vehicle_id, trip_id, values)


# --- trips -----------------------------------------------------------------------


def test_full_trip(conn, users):
    driver = users("fahrer")
    trip_id = start(conn, driver)
    assert repo.open_trip(conn, 1)["driver_name"] == "Max Muster"
    end(conn, driver, trip_id, end_time="2026-11-30T12:00", end_km="10.042")
    done = repo.get_trip(conn, trip_id)
    assert done["end_km"] == 10042 and done["distance"] == 42
    assert repo.last_km(conn, 1) == 10042


def test_km_deviation_needs_confirmation(conn, users):
    driver = users("fahrer")
    with pytest.raises(NeedsConfirmation, match="fehlen"):
        start(conn, driver, start_km="10100")
    assert repo.open_trip(conn, 1) is None
    with pytest.raises(NeedsConfirmation, match="kleiner"):
        start(conn, driver, start_km="9000")
    service.start_trip(conn, driver, 1, {**START, "start_km": "10100"}, now=NOW, confirm=True)
    assert repo.open_trip(conn, 1)["start_km"] == 10100


def test_end_km_below_start_rejected(conn, users):
    driver = users("fahrer")
    trip_id = start(conn, driver)
    with pytest.raises(FormError, match="kleiner"):
        end(conn, driver, trip_id, end_time="2026-11-30T12:00", end_km="9999")
    assert repo.open_trip(conn, 1) is not None


def test_end_before_start_rejected(conn, users):
    driver = users("fahrer")
    trip_id = start(conn, driver)
    with pytest.raises(FormError, match="vor dem Fahrtbeginn"):
        end(conn, driver, trip_id, end_time="2026-11-30T09:00", end_km="10010")


def test_long_trip_needs_confirmation(conn, users):
    driver = users("fahrer")
    trip_id = start(conn, driver)
    with pytest.raises(NeedsConfirmation):
        end(conn, driver, trip_id, end_time="2026-11-30T12:00", end_km="12000")
    service.end_trip(
        conn, driver, 1, trip_id, {"end_time": "2026-11-30T12:00", "end_km": "12000"}, confirm=True
    )
    assert repo.get_trip(conn, trip_id)["end_km"] == 12000


def test_end_with_stale_trip_id_rejected(conn, users):
    driver = users("fahrer")
    trip_id = start(conn, driver)
    with pytest.raises(FormError, match="bereits beendet"):
        end(conn, driver, trip_id + 1, end_time="2026-11-30T12:00", end_km="10010")


def test_second_start_rejected(conn, users):
    driver = users("fahrer")
    start(conn, driver)
    with pytest.raises(FormError, match="läuft bereits"):
        start(conn, driver)


def test_missing_fields(conn, users):
    with pytest.raises(FormError, match="Fahrtziel"):
        start(conn, users("fahrer"), destination="  ")
    with pytest.raises(FormError, match="Beginn"):
        start(conn, users("fahrer"), start_time="")
    with pytest.raises(FormError, match="ganze Zahl"):
        start(conn, users("fahrer"), start_km="zehn")


def test_trip_filter_by_date(conn, users):
    start(conn, users("fahrer"))
    leader = users("fuehrer")
    assert service.list_trips(conn, leader, "", "2026-11-30", "2026-11-30")
    assert not service.list_trips(conn, leader, "", "2026-12-01", "")
    assert service.list_trips(conn, leader, 1)
    assert not service.list_trips(conn, leader, 2)


# --- corrections -----------------------------------------------------------------------


def test_admin_correction_is_logged(conn, users):
    admin = users("admin")
    trip_id = start(conn, admin)
    trip = repo.get_trip(conn, trip_id)
    values = {**START, "destination": "Wache Süd", "driver_id": trip["driver_id"], "note": "Tipp"}
    service.correct_trip(conn, admin, trip_id, values, now=NOW)
    changes = repo.trip_changes(conn, trip_id)
    assert [(c["field"], c["old_value"], c["new_value"]) for c in changes] == [
        ("destination", "Wache Nord", "Wache Süd")
    ]
    with pytest.raises(FormError, match="nichts geändert"):
        service.correct_trip(conn, admin, trip_id, values, now=NOW)


def test_correction_requires_note_and_admin(conn, users):
    admin = users("admin")
    trip_id = start(conn, admin)
    with pytest.raises(FormError, match="Begründung"):
        service.correct_trip(conn, admin, trip_id, {**START, "note": ""}, now=NOW)
    with pytest.raises(Forbidden):
        service.correct_trip(conn, users("fuehrer"), trip_id, {**START, "note": "x"}, now=NOW)


# --- administration -----------------------------------------------------------------


def test_admin_creates_user_and_vehicle(conn, users):
    admin = users("admin")
    uid = service.create_user(
        conn,
        admin,
        username="Neu",
        full_name="Erika Beispiel",
        password="langes-passwort",
        unit_ids=[2],
        now=NOW,
    )
    service.create_vehicle(conn, admin, call_sign="ELW 1", initial_km="500", unit_id=2, now=NOW)
    new = repo.get_user(conn, uid)
    assert new["username"] == "neu" and auth.verify_password(
        "langes-passwort", new["password_hash"]
    )
    names = [v["call_sign"] for v in service.dashboard(conn, users("neu"))["vehicles"]]
    assert names == ["ELW 1", "TLF 3000"]


def test_new_user_validation(conn, users):
    admin = users("admin")
    base = {"username": "neu", "full_name": "Erika", "password": "langes-passwort", "now": NOW}
    with pytest.raises(FormError, match="Benutzername"):
        service.create_user(conn, admin, **{**base, "username": "a b"})
    with pytest.raises(FormError, match="Passwort"):
        service.create_user(conn, admin, **{**base, "password": "kurz"})
    with pytest.raises(FormError, match="gibt es schon"):
        service.create_user(conn, admin, **{**base, "username": "FAHRER"})


def test_admin_functions_need_admin(conn, users):
    for name in ("fahrer", "fuehrer"):
        user = users(name)
        with pytest.raises(Forbidden):
            service.create_unit(conn, user, "X", now=NOW)
        with pytest.raises(Forbidden):
            service.set_password(conn, user, 2, "x" * 12)
        with pytest.raises(Forbidden):
            service.update_user(
                conn, user, 2, full_name="X", is_admin=False, unit_ids=[], leader_unit_ids=[]
            )
        with pytest.raises(Forbidden):
            service.toggle_vehicle(conn, user, 1)


def test_deactivated_user_is_logged_out(conn, users):
    token = auth.create_session(conn, 2, 1)
    assert service.toggle_user(conn, users("admin"), 2) is False
    assert service.load_user(conn, token) is None
    with pytest.raises(FormError, match="selbst"):
        service.toggle_user(conn, users("admin"), 1)


def test_admin_sets_password_logs_out(conn, users):
    token = auth.create_session(conn, 2, 1)
    with pytest.raises(FormError):
        service.set_password(conn, users("admin"), 2, "kurz")
    service.set_password(conn, users("admin"), 2, "neues-passwort-1")
    assert service.load_user(conn, token) is None
    with pytest.raises(NotFound):
        service.set_password(conn, users("admin"), 99, "neues-passwort-1")


def test_password_change_keeps_current_session(conn):
    keep = auth.create_session(conn, 2, 1)
    other = auth.create_session(conn, 2, 1)
    user = service.load_user(conn, keep)
    with pytest.raises(FormError, match="aktuelle"):
        service.change_password(conn, user, "falsch", "neues-passwort-1", "neues-passwort-1", keep)
    with pytest.raises(FormError, match="überein"):
        service.change_password(conn, user, PASSWORD, "neues-passwort-1", "anderes-pw-12", keep)
    service.change_password(conn, user, PASSWORD, "neues-passwort-1", "neues-passwort-1", keep)
    assert service.load_user(conn, keep) is not None
    assert service.load_user(conn, other) is None


def test_admin_edits_vehicle(conn, users):
    admin = users("admin")
    service.update_vehicle(
        conn,
        admin,
        1,
        call_sign="HLF 20/1",
        plate="XX-FW 99",
        initial_km="9000",
        notes="Wache Nord",
        unit_id=1,
    )
    v = repo.get_vehicle(conn, 1)
    assert (v["call_sign"], v["plate"], v["initial_km"], v["notes"]) == (
        "HLF 20/1",
        "XX-FW 99",
        9000,
        "Wache Nord",
    )


def test_vehicle_validation(conn, users):
    admin = users("admin")
    start(conn, admin)  # starts at 10000
    edit = {"call_sign": "HLF 20", "plate": "", "initial_km": "10000", "notes": "", "unit_id": 1}
    with pytest.raises(FormError, match="ersten"):
        service.update_vehicle(conn, admin, 1, **{**edit, "initial_km": "10500"})
    with pytest.raises(FormError, match="Funkrufname"):
        service.update_vehicle(conn, admin, 1, **{**edit, "call_sign": ""})
    with pytest.raises(FormError, match="Einheit"):
        service.update_vehicle(conn, admin, 1, **{**edit, "unit_id": 99})
    assert repo.get_vehicle(conn, 1)["initial_km"] == 10000


def test_migration_adds_notes_column(tmp_path):
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE vehicles (id INTEGER PRIMARY KEY, call_sign TEXT NOT NULL, "
        "plate TEXT NOT NULL DEFAULT '', initial_km INTEGER NOT NULL DEFAULT 0, "
        "active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL)"
    )
    old.execute("INSERT INTO vehicles (call_sign, created_at) VALUES ('ELW', 'x')")
    old.commit()
    old.close()
    db.init_db(path)
    conn = db.connect(path)
    assert conn.execute("SELECT notes FROM vehicles").fetchone()[0] == ""
    conn.close()


def test_migration_adds_leader_column(tmp_path):
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE user_units (user_id INTEGER NOT NULL, unit_id INTEGER NOT NULL, "
        "PRIMARY KEY (user_id, unit_id))"
    )
    old.execute("INSERT INTO user_units VALUES (1, 1)")
    old.commit()
    old.close()
    db.init_db(path)
    conn = db.connect(path)
    assert conn.execute("SELECT is_leader FROM user_units").fetchone()[0] == 0
    conn.close()


# --- units and visibility ----------------------------------------------------------


def names(conn, user) -> set[str]:
    return {v["call_sign"] for v in service.dashboard(conn, user)["vehicles"]}


def test_dashboard_shows_only_own_units(conn, users):
    assert names(conn, users("fahrer")) == {"HLF 20"}
    assert names(conn, users("sued")) == {"TLF 3000"}
    assert names(conn, users("beide")) == {"HLF 20", "TLF 3000"}
    assert names(conn, users("admin")) == {"HLF 20", "TLF 3000", "MTF"}


def test_foreign_vehicle_not_accessible(conn, users):
    driver = users("fahrer")
    for vehicle_id in (2, 3, 99):  # other unit, no unit, missing
        with pytest.raises(NotFound):
            service.active_vehicle(conn, driver, vehicle_id)
    with pytest.raises(NotFound):
        start(conn, driver, vehicle_id=2, start_km="5000")


def test_vehicle_out_of_service_not_accessible(conn, users):
    service.toggle_vehicle(conn, users("admin"), 1)
    with pytest.raises(NotFound):
        service.active_vehicle(conn, users("fahrer"), 1)


def test_foreign_trips_hidden(conn, users):
    south = users("sued")
    trip_id = start(conn, south, vehicle_id=2, start_km="5000", destination="Süd-Ziel")
    driver = users("fahrer")
    with pytest.raises(Forbidden):
        service.list_trips(conn, driver)
    assert all(t["destination"] != "Süd-Ziel" for t in service.dashboard(conn, driver)["recent"])
    with pytest.raises(NotFound):
        service.existing_trip(conn, driver, trip_id)
    assert service.existing_trip(conn, south, trip_id)["id"] == trip_id


def test_driver_choice_limited_to_unit(conn, users):
    driver = users("fahrer")
    vehicle = repo.get_vehicle(conn, 1)
    drivers = {d["full_name"] for d in service.drivers_for(conn, driver, vehicle)}
    assert "Berta Beide" in drivers and "Sven Süd" not in drivers
    with pytest.raises(FormError, match="Fahrer"):
        start(conn, driver, driver_id=3)  # Sven Süd
    start(conn, driver, driver_id=4)
    assert repo.open_trip(conn, 1)["driver_name"] == "Berta Beide"


def test_user_without_unit_sees_nothing(conn, users):
    service.create_user(
        conn, users("admin"), username="neu", full_name="E B", password="langes-passwort", now=NOW
    )
    assert names(conn, users("neu")) == set()


def test_admin_manages_units(conn, users):
    admin = users("admin")
    unit_id = service.create_unit(conn, admin, "Löschgruppe Ost", now=NOW)
    with pytest.raises(FormError, match="gibt es schon"):
        service.create_unit(conn, admin, "löschgruppe ost", now=NOW)
    service.rename_unit(conn, admin, unit_id, "LG Ost")
    assert repo.get_unit(conn, unit_id)["name"] == "LG Ost"
    with pytest.raises(NotFound):
        service.rename_unit(conn, admin, 99, "X")


def test_admin_assigns_user_to_units(conn, users):
    admin = users("admin")
    edit = {"full_name": "Max Muster", "is_admin": False, "leader_unit_ids": []}
    service.update_user(conn, admin, 2, **edit, unit_ids=[1, 2])
    assert names(conn, users("fahrer")) == {"HLF 20", "TLF 3000"}
    service.update_user(conn, admin, 2, **edit, unit_ids=[2])
    with pytest.raises(NotFound):
        service.active_vehicle(conn, users("fahrer"), 1)
    with pytest.raises(FormError, match="Unbekannte"):
        service.update_user(conn, admin, 2, **edit, unit_ids=[99])


def test_admin_cannot_remove_own_admin_flag(conn, users):
    with pytest.raises(FormError, match="selbst"):
        service.update_user(
            conn, users("admin"), 1, full_name="A", is_admin=False, unit_ids=[], leader_unit_ids=[]
        )
    assert repo.get_user(conn, 1)["is_admin"] == 1


def test_vehicle_unit_change(conn, users):
    service.update_vehicle(
        conn, users("admin"), 3, call_sign="MTF", plate="", initial_km="100", notes="", unit_id=2
    )
    assert "MTF" in names(conn, users("sued"))
    assert "MTF" not in names(conn, users("fahrer"))


# --- unit leaders (Einheitsfuehrer) and export rights --------------------------------


def test_overview_forbidden_for_plain_members(conn, users):
    for name in ("fahrer", "sued", "beide"):
        with pytest.raises(Forbidden):
            service.list_trips(conn, users(name))


def test_leader_sees_only_led_units(conn, users):
    start(conn, users("fahrer"), destination="Nord-Ziel")
    start(conn, users("sued"), vehicle_id=2, start_km="5000", destination="Süd-Ziel")
    leader = [t["destination"] for t in service.list_trips(conn, users("fuehrer"))]
    assert leader == ["Nord-Ziel"]  # only member of Süd, not leader
    admin = {t["destination"] for t in service.list_trips(conn, users("admin"))}
    assert admin == {"Nord-Ziel", "Süd-Ziel"}


def test_unit_page_access(conn, users):
    with pytest.raises(Forbidden):
        service.led_units(conn, users("fahrer"))
    leader = service.led_units(conn, users("fuehrer"))
    assert [e["unit"]["name"] for e in leader] == ["Einheit Nord"]
    assert "Max Muster" in {m["full_name"] for m in leader[0]["members"]}
    admin = service.led_units(conn, users("admin"))
    assert [e["unit"]["name"] for e in admin] == ["Einheit Nord", "Einheit Süd"]


def test_leader_creates_user_in_own_unit(conn, users):
    uid = service.unit_create_user(
        conn,
        users("fuehrer"),
        1,
        username="neuling",
        full_name="Nina Neu",
        password="langes-passwort",
        now=NOW,
    )
    assert repo.user_unit_ids(conn, uid) == [1]
    assert not repo.get_user(conn, uid)["is_admin"] and repo.led_unit_ids(conn, uid) == []
    assert names(conn, users("neuling")) == {"HLF 20"}


def test_leader_cannot_manage_other_units(conn, users):
    leader = users("fuehrer")
    with pytest.raises(NotFound):
        service.unit_create_user(
            conn, leader, 2, username="fremd", full_name="F", password="langes-passwort", now=NOW
        )
    assert repo.get_user_by_username(conn, "fremd") is None
    with pytest.raises(NotFound):
        service.unit_add_member(conn, leader, 2, "fahrer")
    with pytest.raises(NotFound):
        service.unit_remove_member(conn, leader, 2, 3)
    with pytest.raises(Forbidden):
        service.unit_add_member(conn, users("fahrer"), 1, "sued")


def test_leader_unlocks_existing_user(conn, users):
    leader = users("fuehrer")
    assert service.unit_add_member(conn, leader, 1, "Sued") == "Sven Süd"
    assert sorted(repo.user_unit_ids(conn, 3)) == [1, 2]  # Süd membership kept
    with pytest.raises(FormError, match="bereits"):
        service.unit_add_member(conn, leader, 1, "sued")
    with pytest.raises(FormError, match="Kein aktiver"):
        service.unit_add_member(conn, leader, 1, "gibtsnicht")


def test_leader_removes_member(conn, users):
    leader = users("fuehrer")
    service.unit_remove_member(conn, leader, 1, 2)
    assert repo.user_unit_ids(conn, 2) == []
    # leaders cannot remove leaders (here: themselves); admins can
    with pytest.raises(FormError, match="Admin"):
        service.unit_remove_member(conn, leader, 1, 5)
    service.unit_remove_member(conn, users("admin"), 1, 5)
    with pytest.raises(NotFound):
        service.unit_remove_member(conn, users("admin"), 1, 5)


def test_admin_sets_leader_flag(conn, users):
    with pytest.raises(Forbidden):
        service.led_units(conn, users("beide"))
    service.update_user(
        conn,
        users("admin"),
        4,
        full_name="Berta Beide",
        is_admin=False,
        unit_ids=[1],
        leader_unit_ids=[2],
    )
    assert sorted(repo.user_unit_ids(conn, 4)) == [1, 2]  # leading implies membership
    assert repo.led_unit_ids(conn, 4) == [2]
    assert service.led_units(conn, users("beide"))
    assert service.list_trips(conn, users("beide")) == []


# --- members only see the latest trip per vehicle -----------------------------------


def two_trips(conn, user, vehicle_id=1, km=10000, names=("Erste Fahrt", "Zweite Fahrt")):
    first = start(conn, user, vehicle_id, start_km=str(km), destination=names[0])
    end(conn, user, first, vehicle_id, end_time="2026-11-30T11:00", end_km=str(km + 10))
    second = start(
        conn,
        user,
        vehicle_id,
        start_time="2026-11-30T12:00",
        start_km=str(km + 10),
        destination=names[1],
    )
    return first, second


def test_member_sees_only_latest_trip(conn, users):
    driver = users("fahrer")
    first, second = two_trips(conn, driver)
    recent = [t["destination"] for t in service.dashboard(conn, driver)["recent"]]
    assert recent == ["Zweite Fahrt"]
    assert service.existing_trip(conn, driver, second)
    with pytest.raises(NotFound):
        service.existing_trip(conn, driver, first)


def test_leader_sees_all_trips_of_led_unit(conn, users):
    first, _second = two_trips(conn, users("fahrer"))
    leader = users("fuehrer")
    assert len(service.list_trips(conn, leader)) == 2
    assert service.existing_trip(conn, leader, first)
    assert service.existing_trip(conn, users("admin"), first)
    recent = [t["destination"] for t in service.dashboard(conn, leader)["recent"]]
    assert "Erste Fahrt" not in recent  # dashboard: latest trip per vehicle for everyone


def test_leader_is_plain_member_in_other_unit(conn, users):
    first, _ = two_trips(conn, users("sued"), 2, 5000, ("Süd 1", "Süd 2"))
    leader = users("fuehrer")
    with pytest.raises(NotFound):
        service.existing_trip(conn, leader, first)
    assert "Süd 2" in [t["destination"] for t in service.dashboard(conn, leader)["recent"]]


def test_latest_trips_one_per_vehicle(conn, users):
    two_trips(conn, users("fahrer"))
    start(conn, users("sued"), vehicle_id=2, start_km="5000", destination="Süd-Ziel")
    rows = repo.latest_trips(conn)
    assert sorted(r["vehicle_id"] for r in rows) == [1, 2]
    assert repo.latest_trips(conn, unit_ids=[2])[0]["destination"] == "Süd-Ziel"


def test_parse_helpers():
    assert service.parse_km("12.345") == 12345
    assert service.parse_km(12345.0) == 12345
    with pytest.raises(FormError):
        service.parse_km("1" * 9)
    assert service.safe_next("//evil.example") == "/"
    assert service.safe_next("/v/1") == "/v/1"


def test_initial_admin_only_on_empty_database(tmp_path, conn):
    assert service.create_initial_admin(conn, "chef", now=NOW) is None  # users exist
    assert repo.get_user_by_username(conn, "chef") is None
    db.init_db(tmp_path / "leer.sqlite3")
    empty = db.connect(tmp_path / "leer.sqlite3")
    try:
        assert service.create_initial_admin(empty, "", now=NOW) is None  # not configured
        with pytest.raises(FormError):
            service.create_initial_admin(empty, "a b", now=NOW)
        password = service.create_initial_admin(empty, "chef", now=NOW)
        user = repo.get_user_by_username(empty, "chef")
        assert user["is_admin"] and auth.verify_password(password, user["password_hash"])
        assert len(password) >= auth.MIN_PASSWORD_LENGTH
        assert service.create_initial_admin(empty, "chef2", now=NOW) is None  # only once
    finally:
        empty.close()
