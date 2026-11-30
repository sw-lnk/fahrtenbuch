from __future__ import annotations

from fastapi.testclient import TestClient

from fahrtenbuch import repo

from .conftest import PASSWORD

START = {
    "start_time": "2026-11-30T10:00",
    "start_km": "10000",
    "destination": "Wache Nord",
    "reason": "Übung",
}


def test_requires_login(app):
    r = TestClient(app).get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/login")


def test_wrong_password_and_throttle(app):
    c = TestClient(app)
    for _ in range(5):
        r = c.post("/login", data={"username": "fahrer", "password": "falsch"})
        assert r.status_code == 401
    r = c.post("/login", data={"username": "fahrer", "password": PASSWORD})
    assert r.status_code == 429


def test_open_redirect_blocked(app):
    c = TestClient(app)
    r = c.post(
        "/login",
        data={"username": "fahrer", "password": PASSWORD, "next": "//evil.example"},
        follow_redirects=False,
    )
    assert r.headers["location"] == "/"


def test_full_trip(driver, conn):
    r = driver.post("/v/1/start", data=START, follow_redirects=False)
    assert r.status_code == 303
    trip = repo.open_trip(conn, 1)
    assert trip["driver_name"] == "Max Muster"

    page = driver.get("/v/1")
    assert "Fahrt beenden" in page.text
    assert 'type="file"' not in page.text

    r = driver.post(
        "/v/1/end",
        data={"trip_id": str(trip["id"]), "end_time": "2026-11-30T12:00", "end_km": "10.042"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    done = repo.get_trip(conn, trip["id"])
    assert done["end_km"] == 10042 and done["distance"] == 42
    assert repo.last_km(conn, 1) == 10042


def test_km_deviation_needs_confirmation(driver, conn):
    data = {**START, "start_km": "10100"}
    r = driver.post("/v/1/start", data=data)
    assert r.status_code == 409
    assert "fehlen" in r.text
    assert repo.open_trip(conn, 1) is None
    r = driver.post("/v/1/start", data={**data, "confirm": "1"}, follow_redirects=False)
    assert r.status_code == 303
    assert repo.open_trip(conn, 1)["start_km"] == 10100


def test_end_km_below_start_rejected(driver, conn):
    driver.post("/v/1/start", data=START)
    trip = repo.open_trip(conn, 1)
    r = driver.post(
        "/v/1/end",
        data={"trip_id": str(trip["id"]), "end_time": "2026-11-30T12:00", "end_km": "9999"},
    )
    assert r.status_code == 400
    assert repo.open_trip(conn, 1) is not None


def test_end_before_start_rejected(driver, conn):
    driver.post("/v/1/start", data=START)
    trip = repo.open_trip(conn, 1)
    r = driver.post(
        "/v/1/end",
        data={"trip_id": str(trip["id"]), "end_time": "2026-11-30T09:00", "end_km": "10010"},
    )
    assert r.status_code == 400


def test_second_start_rejected(driver):
    driver.post("/v/1/start", data=START)
    r = driver.post("/v/1/start", data=START)
    assert r.status_code == 400


def test_missing_fields(driver):
    r = driver.post("/v/1/start", data={**START, "destination": ""})
    assert r.status_code == 400
    assert "Fahrtziel" in r.text


def test_csv_export(driver, leader):
    driver.post("/v/1/start", data=START)
    r = leader.get("/trips/export.csv")
    assert r.status_code == 200
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Fahrzeug;Kennzeichen;Einheit;Beginn")
    assert "Einheit Nord" in text
    assert "30.11.2026 10:00" in text and "Wache Nord" in text


def test_trip_filter_by_date(driver, leader):
    driver.post("/v/1/start", data=START)
    assert "Wache Nord" in leader.get("/trips?date_from=2026-11-30&date_to=2026-11-30").text
    assert "Wache Nord" not in leader.get("/trips?date_from=2026-12-01").text


def test_admin_only_pages(driver, admin):
    assert driver.get("/admin").status_code == 403
    assert admin.get("/admin").status_code == 200
    assert driver.post("/admin/users", data={}).status_code == 403


def test_admin_correction_is_logged(admin, conn):
    admin.post("/v/1/start", data=START)
    trip = repo.open_trip(conn, 1)
    form = {
        "start_time": "2026-11-30T10:00",
        "start_km": "10000",
        "destination": "Wache Süd",
        "reason": "Übung",
        "driver_id": str(trip["driver_id"]),
        "note": "Tippfehler",
    }
    r = admin.post(f"/trips/{trip['id']}/correct", data=form, follow_redirects=False)
    assert r.status_code == 303
    changes = repo.trip_changes(conn, trip["id"])
    assert [(c["field"], c["old_value"], c["new_value"]) for c in changes] == [
        ("destination", "Wache Nord", "Wache Süd")
    ]
    assert "Tippfehler" in admin.get(f"/trips/{trip['id']}").text


def test_correction_requires_note(admin, conn):
    admin.post("/v/1/start", data=START)
    trip = repo.open_trip(conn, 1)
    r = admin.post(
        f"/trips/{trip['id']}/correct",
        data={**START, "driver_id": str(trip["driver_id"]), "note": ""},
    )
    assert r.status_code == 400


def test_admin_creates_user_and_vehicle(admin, app):
    r = admin.post(
        "/admin/users",
        data={
            "username": "neu",
            "full_name": "Erika Beispiel",
            "password": "langes-passwort",
            "unit_ids": ["2"],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    r = admin.post(
        "/admin/vehicles",
        data={"call_sign": "ELW 1", "plate": "", "initial_km": "500", "unit_id": "2"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    c = TestClient(app)
    r = c.post(
        "/login", data={"username": "neu", "password": "langes-passwort"}, follow_redirects=False
    )
    assert r.status_code == 303
    page = c.get("/").text
    assert "ELW 1" in page and "TLF 3000" in page and "HLF 20" not in page


def test_deactivated_user_is_logged_out(admin, driver, conn):
    uid = repo.get_user_by_username(conn, "fahrer")["id"]
    admin.post(f"/admin/users/{uid}/toggle")
    assert driver.get("/", follow_redirects=False).status_code == 303


def test_qr_code(admin):
    r = admin.get("/admin/vehicles/1/qr")
    assert r.status_code == 200
    assert "<svg" in r.text and "/v/1" in r.text


def test_password_change(driver):
    r = driver.post(
        "/account/password",
        data={"current": PASSWORD, "new": "neues-passwort-1", "repeat": "neues-passwort-1"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert driver.get("/", follow_redirects=False).status_code == 200


def test_admin_edits_vehicle(admin, driver, conn):
    assert driver.get("/admin/vehicles/1").status_code == 403
    assert "XX-FW 1" in admin.get("/admin/vehicles/1").text
    r = admin.post(
        "/admin/vehicles/1",
        data={
            "call_sign": "HLF 20/1",
            "unit_id": "1",
            "plate": "XX-FW 99",
            "initial_km": "9000",
            "notes": "Wache Nord",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    v = repo.get_vehicle(conn, 1)
    assert (v["call_sign"], v["plate"], v["initial_km"], v["notes"]) == (
        "HLF 20/1",
        "XX-FW 99",
        9000,
        "Wache Nord",
    )
    assert "Wache Nord" in admin.get("/v/1").text


def test_vehicle_initial_km_not_above_first_trip(admin, conn):
    admin.post("/v/1/start", data=START)  # starts at 10000
    r = admin.post(
        "/admin/vehicles/1",
        data={"call_sign": "HLF 20", "plate": "", "initial_km": "10500", "notes": ""},
    )
    assert r.status_code == 400
    assert repo.get_vehicle(conn, 1)["initial_km"] == 10000


def test_vehicle_edit_requires_call_sign(admin):
    r = admin.post("/admin/vehicles/1", data={"call_sign": "", "initial_km": "1"})
    assert r.status_code == 400


def test_migration_adds_notes_column(tmp_path):
    import sqlite3

    from fahrtenbuch import db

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


# --- units and visibility ------------------------------------------------------


def test_dashboard_shows_only_own_units(driver, south_user, both_user, admin):
    page = driver.get("/").text
    assert "HLF 20" in page and "TLF 3000" not in page and "MTF" not in page
    page = south_user.get("/").text
    assert "TLF 3000" in page and "HLF 20" not in page
    page = both_user.get("/").text
    assert "HLF 20" in page and "TLF 3000" in page and "MTF" not in page
    page = admin.get("/").text
    assert "HLF 20" in page and "TLF 3000" in page and "MTF" in page


def test_foreign_vehicle_not_accessible(driver):
    assert driver.get("/v/2").status_code == 404
    assert driver.get("/v/3").status_code == 404  # vehicle without unit
    r = driver.post("/v/2/start", data={**START, "start_km": "5000"})
    assert r.status_code == 404


def test_foreign_trips_hidden(south_user, driver, conn):
    south_user.post("/v/2/start", data={**START, "start_km": "5000", "destination": "Süd-Ziel"})
    trip = repo.open_trip(conn, 2)
    assert driver.get("/trips").status_code == 403
    assert "Süd-Ziel" not in driver.get("/").text
    assert driver.get(f"/trips/{trip['id']}").status_code == 404
    assert south_user.get(f"/trips/{trip['id']}").status_code == 200


def test_driver_choice_limited_to_unit(driver, conn):
    page = driver.get("/v/1").text
    assert "Berta Beide" in page and "Sven Süd" not in page
    r = driver.post("/v/1/start", data={**START, "driver_id": "3"})  # Sven Süd
    assert r.status_code == 400
    r = driver.post("/v/1/start", data={**START, "driver_id": "4"}, follow_redirects=False)
    assert r.status_code == 303
    assert repo.open_trip(conn, 1)["driver_name"] == "Berta Beide"


def test_user_without_unit_sees_hint(admin, app):
    admin.post(
        "/admin/users",
        data={"username": "neu", "full_name": "Erika Beispiel", "password": "langes-passwort"},
    )
    c = TestClient(app)
    c.post("/login", data={"username": "neu", "password": "langes-passwort"})
    page = c.get("/").text
    assert "keine Fahrzeuge freigegeben" in page and "HLF 20" not in page


def test_admin_manages_units(admin, conn):
    r = admin.post("/admin/units", data={"name": "Löschgruppe Ost"}, follow_redirects=False)
    assert r.status_code == 303
    assert admin.post("/admin/units", data={"name": "löschgruppe ost"}).status_code == 400
    unit = repo.get_unit_by_name(conn, "Löschgruppe Ost")
    r = admin.post(f"/admin/units/{unit['id']}", data={"name": "LG Ost"}, follow_redirects=False)
    assert r.status_code == 303
    assert repo.get_unit(conn, unit["id"])["name"] == "LG Ost"


def test_admin_assigns_user_to_units(admin, driver, conn):
    r = admin.post(
        "/admin/users/2",
        data={"full_name": "Max Muster", "unit_ids": ["1", "2"]},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert sorted(repo.user_unit_ids(conn, 2)) == [1, 2]
    assert "TLF 3000" in driver.get("/").text
    admin.post("/admin/users/2", data={"full_name": "Max Muster", "unit_ids": ["2"]})
    assert driver.get("/v/1").status_code == 404


def test_admin_creates_user_with_units(admin, conn):
    admin.post(
        "/admin/users",
        data={
            "username": "zwei",
            "full_name": "Zora Zwei",
            "password": "langes-passwort",
            "unit_ids": ["1", "2"],
        },
    )
    user = repo.get_user_by_username(conn, "zwei")
    assert sorted(repo.user_unit_ids(conn, user["id"])) == [1, 2]


def test_admin_cannot_remove_own_admin_flag(admin, conn):
    r = admin.post("/admin/users/1", data={"full_name": "Anna Admin"})
    assert r.status_code == 400
    assert repo.get_user(conn, 1)["is_admin"] == 1


def test_unknown_unit_rejected(admin):
    r = admin.post("/admin/users/2", data={"full_name": "Max Muster", "unit_ids": ["99"]})
    assert r.status_code == 400
    r = admin.post(
        "/admin/vehicles/1", data={"call_sign": "HLF 20", "initial_km": "10000", "unit_id": "99"}
    )
    assert r.status_code == 400


def test_vehicle_unit_change(admin, driver, south_user, conn):
    r = admin.post(
        "/admin/vehicles/3",
        data={"call_sign": "MTF", "initial_km": "100", "unit_id": "2"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert "MTF" in south_user.get("/").text
    assert "MTF" not in driver.get("/").text


# --- unit leaders (Einheitsfuehrer) and export rights ---------------------------


def test_export_forbidden_for_plain_members(driver, south_user, both_user):
    for client in (driver, south_user, both_user):
        assert client.get("/trips/export.csv").status_code == 403
    assert 'href="/trips"' not in driver.get("/").text


def test_leader_exports_only_led_units(leader, south_user, driver, admin):
    driver.post("/v/1/start", data={**START, "destination": "Nord-Ziel"})
    south_user.post("/v/2/start", data={**START, "start_km": "5000", "destination": "Süd-Ziel"})
    text = leader.get("/trips/export.csv").content.decode("utf-8-sig")
    assert "Nord-Ziel" in text and "Süd-Ziel" not in text  # only member of Süd, not leader
    assert "Süd-Ziel" not in leader.get("/trips").text  # overview also only led units
    text = admin.get("/trips/export.csv").content.decode("utf-8-sig")
    assert "Nord-Ziel" in text and "Süd-Ziel" in text


def test_unit_page_access(leader, driver, admin):
    assert driver.get("/unit").status_code == 403
    page = leader.get("/unit").text
    assert "Einheit Nord" in page and "Max Muster" in page
    assert "Einheit Süd" not in page
    page = admin.get("/unit").text
    assert "Einheit Nord" in page and "Einheit Süd" in page


def test_leader_creates_user_in_own_unit(leader, conn, app):
    r = leader.post(
        "/unit/1/users",
        data={"username": "neuling", "full_name": "Nina Neu", "password": "langes-passwort"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    user = repo.get_user_by_username(conn, "neuling")
    assert repo.user_unit_ids(conn, user["id"]) == [1]
    assert not user["is_admin"] and repo.led_unit_ids(conn, user["id"]) == []
    c = TestClient(app)
    c.post("/login", data={"username": "neuling", "password": "langes-passwort"})
    assert "HLF 20" in c.get("/").text


def test_leader_cannot_manage_other_units(leader, conn):
    r = leader.post(
        "/unit/2/users",
        data={"username": "fremd", "full_name": "Fremd", "password": "langes-passwort"},
    )
    assert r.status_code == 404
    assert repo.get_user_by_username(conn, "fremd") is None
    assert leader.post("/unit/2/members", data={"username": "fahrer"}).status_code == 404
    assert leader.post("/unit/2/members/3/remove").status_code == 404


def test_leader_has_no_admin_rights(leader):
    assert leader.get("/admin").status_code == 403
    assert leader.post("/admin/users/2", data={"full_name": "X"}).status_code == 403
    assert leader.post("/admin/users/2/password", data={"password": "x" * 12}).status_code == 403


def test_leader_unlocks_existing_user(leader, conn):
    r = leader.post("/unit/1/members", data={"username": "sued"}, follow_redirects=False)
    assert r.status_code == 303
    assert sorted(repo.user_unit_ids(conn, 3)) == [1, 2]  # Süd membership kept
    r = leader.post("/unit/1/members", data={"username": "sued"})
    assert r.status_code == 400 and "bereits" in r.text
    r = leader.post("/unit/1/members", data={"username": "gibtsnicht"})
    assert r.status_code == 400


def test_leader_removes_member(leader, admin, conn):
    r = leader.post("/unit/1/members/2/remove", follow_redirects=False)
    assert r.status_code == 303
    assert repo.user_unit_ids(conn, 2) == []
    # leaders cannot remove leaders (here: themselves); admins can
    assert leader.post("/unit/1/members/5/remove").status_code == 400
    assert admin.post("/unit/1/members/5/remove", follow_redirects=False).status_code == 303


def test_admin_sets_leader_flag(admin, both_user, conn):
    assert both_user.get("/unit").status_code == 403
    r = admin.post(
        "/admin/users/4",
        data={"full_name": "Berta Beide", "unit_ids": ["1"], "leader_unit_ids": ["2"]},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert sorted(repo.user_unit_ids(conn, 4)) == [1, 2]  # leading implies membership
    assert repo.led_unit_ids(conn, 4) == [2]
    assert both_user.get("/unit").status_code == 200
    assert both_user.get("/trips/export.csv").status_code == 200


def test_migration_adds_leader_column(tmp_path):
    import sqlite3

    from fahrtenbuch import db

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


# --- members only see the latest trip per vehicle -------------------------------


def _two_trips(client, conn) -> tuple[int, int]:
    client.post("/v/1/start", data={**START, "destination": "Erste Fahrt"})
    first = repo.open_trip(conn, 1)["id"]
    client.post(
        "/v/1/end", data={"trip_id": str(first), "end_time": "2026-11-30T11:00", "end_km": "10010"}
    )
    client.post(
        "/v/1/start",
        data={
            **START,
            "start_time": "2026-11-30T12:00",
            "start_km": "10010",
            "destination": "Zweite Fahrt",
        },
    )
    return first, repo.open_trip(conn, 1)["id"]


def test_member_sees_only_latest_trip(driver, conn):
    first, second = _two_trips(driver, conn)
    page = driver.get("/").text
    assert "Zweite Fahrt" in page and "Erste Fahrt" not in page
    assert driver.get(f"/trips/{second}").status_code == 200
    assert driver.get(f"/trips/{first}").status_code == 404
    assert driver.get("/trips").status_code == 403


def test_leader_sees_all_trips_of_led_unit(driver, leader, admin, conn):
    first, second = _two_trips(driver, conn)
    page = leader.get("/trips").text
    assert "Erste Fahrt" in page and "Zweite Fahrt" in page
    assert leader.get(f"/trips/{first}").status_code == 200
    assert admin.get(f"/trips/{first}").status_code == 200
    # dashboard shows the latest trip per vehicle for everyone
    assert "Erste Fahrt" not in leader.get("/").text


def test_leader_is_plain_member_in_other_unit(south_user, leader, conn):
    south_user.post("/v/2/start", data={**START, "start_km": "5000", "destination": "Süd 1"})
    first = repo.open_trip(conn, 2)["id"]
    south_user.post(
        "/v/2/end", data={"trip_id": str(first), "end_time": "2026-11-30T11:00", "end_km": "5010"}
    )
    south_user.post(
        "/v/2/start",
        data={
            **START,
            "start_time": "2026-11-30T12:00",
            "start_km": "5010",
            "destination": "Süd 2",
        },
    )
    assert leader.get(f"/trips/{first}").status_code == 404
    assert "Süd 2" in leader.get("/").text


def test_latest_trips_one_per_vehicle(driver, south_user, conn):
    _two_trips(driver, conn)
    south_user.post("/v/2/start", data={**START, "start_km": "5000", "destination": "Süd-Ziel"})
    rows = repo.latest_trips(conn)
    assert sorted(r["vehicle_id"] for r in rows) == [1, 2]
    assert repo.latest_trips(conn, unit_ids=[2])[0]["destination"] == "Süd-Ziel"
