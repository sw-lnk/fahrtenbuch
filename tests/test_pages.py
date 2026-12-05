"""NiceGUI pages, driven by NiceGUI's simulated browser (no real browser needed)."""

from __future__ import annotations

import asyncio

from nicegui import ui

from fahrtenbuch import repo, service

from .test_service import NOW, START


def button(user, text: str):
    return user.find(kind=ui.button, content=text)


async def settle() -> None:
    await asyncio.sleep(0.05)


async def test_requires_login(ui_user):
    user = await ui_user()
    r = await user.http_client.get("/v/1", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/v/1"
    await user.open("/login?next=/v/1&error=invalid")
    await user.should_see("Benutzername oder Passwort falsch.")
    await user.should_see(kind=ui.button, content="Anmelden")


async def test_dashboard_shows_own_vehicles(ui_user):
    user = await ui_user("fahrer")
    await user.open("/")
    await user.should_see("HLF 20")
    await user.should_not_see("TLF 3000")
    await user.should_not_see("MTF")
    await user.should_not_see("Verwaltung")
    await user.should_not_see("Alle Fahrten und Export")


async def test_start_trip_with_confirmation(ui_user, conn):
    user = await ui_user("fahrer")
    await user.open("/v/1")
    user.find("km-Stand Start").clear().type("10100")
    user.find("Fahrtziel").type("Wache Nord")
    user.find(kind=ui.chip, content="Übung").click()
    button(user, "Fahrt starten").click()
    await user.should_see("fehlen")  # plausibility dialog
    assert repo.open_trip(conn, 1) is None
    button(user, "Angaben sind richtig").click()
    await user.should_see("Fahrt gestartet. Gute Fahrt!")
    trip = repo.open_trip(conn, 1)
    assert (trip["start_km"], trip["reason"], trip["driver_name"]) == (10100, "Übung", "Max Muster")


async def test_start_trip_missing_field(ui_user, conn):
    user = await ui_user("fahrer")
    await user.open("/v/1")
    button(user, "Fahrt starten").click()
    await user.should_see("Bitte „Fahrtziel“ angeben.")
    assert repo.open_trip(conn, 1) is None


async def test_end_trip(ui_user, conn, users):
    trip_id = service.start_trip(conn, users("fahrer"), 1, START, now=NOW)
    user = await ui_user("beide")
    await user.open("/v/1")
    await user.should_see("Fahrt läuft")
    user.find("km-Stand Ende").type("10.042")
    button(user, "Fahrt beenden").click()
    await user.should_see("Fahrt beendet und gespeichert.")
    trip = repo.get_trip(conn, trip_id)
    assert trip["distance"] == 42 and trip["closed_by_name"] == "Berta Beide"


async def test_foreign_vehicle_and_trip_404(ui_user, conn, users):
    trip_id = service.start_trip(conn, users("sued"), 2, {**START, "start_km": "5000"}, now=NOW)
    user = await ui_user("fahrer")
    for path in ("/v/2", "/v/3", f"/trips/{trip_id}"):
        r = await user.http_client.get(path)
        assert r.status_code == 404, path
        assert "XX-FW 2" not in r.text


async def test_role_pages_forbidden(ui_user):
    user = await ui_user("fahrer")
    for path in ("/trips", "/unit", "/admin", "/admin/users/2", "/admin/vehicles/1/qr"):
        assert (await user.http_client.get(path)).status_code == 403, path
    leader = await ui_user("fuehrer")
    assert (await leader.http_client.get("/admin")).status_code == 403
    assert (await leader.http_client.get("/trips")).status_code == 200


async def test_trips_overview_and_detail(ui_user, conn, users):
    trip_id = service.start_trip(conn, users("fahrer"), 1, START, now=NOW)
    user = await ui_user("fuehrer")
    await user.open("/trips")
    await user.should_see("Wache Nord")
    await user.should_see("1 Fahrt, zusammen 0 km")
    user.find("von").type("2026-12-01")
    button(user, "Anzeigen").click()
    await user.should_see("Keine Fahrten gefunden.")
    await user.open(f"/trips/{trip_id}")
    await user.should_see("Max Muster")
    await user.should_not_see("Fahrt korrigieren")  # admins only


async def test_admin_corrects_trip(ui_user, conn, users):
    trip_id = service.start_trip(conn, users("fahrer"), 1, START, now=NOW)
    user = await ui_user("admin")
    await user.open(f"/trips/{trip_id}")
    user.find(kind=ui.input, content="Fahrtziel").clear().type("Wache Süd")
    user.find("Begründung der Korrektur").type("Tippfehler")
    button(user, "Korrektur speichern").click()
    await user.should_see("Korrektur gespeichert.")
    await user.should_see("Grund: Tippfehler")
    assert repo.get_trip(conn, trip_id)["destination"] == "Wache Süd"


async def test_deactivated_user_cannot_save_from_open_page(ui_user, conn, users):
    user = await ui_user("fahrer")
    await user.open("/v/1")
    service.toggle_user(conn, users("admin"), 2)  # admin deactivates meanwhile
    user.find("Fahrtziel").type("Wache Nord")
    user.find("Grund der Fahrt").type("Übung")
    button(user, "Fahrt starten").click()
    await settle()
    assert repo.open_trip(conn, 1) is None
    assert user.back_history[-1] == "/login"


async def test_password_change(ui_user, conn):
    user = await ui_user("fahrer")
    await user.open("/account")
    user.find("Aktuelles Passwort").type("geheim-12345")
    user.find("Neues Passwort").type("neues-passwort-1")
    user.find("Neues Passwort wiederholen").type("anders")
    button(user, "Passwort ändern").click()
    await user.should_see("Die neuen Passwörter stimmen nicht überein.")
    user.find("Neues Passwort wiederholen").clear().type("neues-passwort-1")
    button(user, "Passwort ändern").click()
    await user.should_see("Passwort geändert. Andere Geräte wurden abgemeldet.")
    await user.open("/")  # current session stays valid
    await user.should_see("HLF 20")


async def test_leader_unit_page(ui_user, conn):
    user = await ui_user("fuehrer")
    await user.open("/unit")
    await user.should_see("Einheit Nord")
    await user.should_not_see("Einheit Süd")
    user.find(marker="unlock_username").type("sued")
    button(user, "Freischalten").click()
    await user.should_see("Benutzer wurde für die Einheit freigeschaltet.")
    assert sorted(repo.user_unit_ids(conn, 3)) == [1, 2]
    await user.should_see("Sven Süd")


async def test_admin_creates_unit_and_vehicle(ui_user, conn):
    user = await ui_user("admin")
    await user.open("/admin")
    user.find("Name der Einheit").type("LG Ost")
    button(user, "Einheit anlegen").click()
    await user.should_see("Gespeichert.")
    assert repo.get_unit_by_name(conn, "LG Ost") is not None
    await user.open("/admin?tab=vehicles")
    user.find("Funkrufname / Bezeichnung").type("ELW 1")
    user.find("aktueller km-Stand").type("500")
    button(user, "Fahrzeug anlegen").click()
    await user.should_see("Gespeichert.")
    assert [v["call_sign"] for v in repo.list_vehicles(conn) if v["call_sign"] == "ELW 1"]


async def test_admin_edits_user_units(ui_user, conn):
    user = await ui_user("admin")
    await user.open("/admin/users/4")
    boxes = user.find(kind=ui.checkbox).elements
    leader_box = next(b for b in boxes if b.props.get("aria-label") == "Einheitsführer Einheit Süd")
    leader_box.set_value(True)
    button(user, "Speichern").click()
    await user.should_see("Gespeichert.")
    assert repo.led_unit_ids(conn, 4) == [2]


async def test_admin_qr_page(ui_user):
    user = await ui_user("admin")
    await user.open("/admin/vehicles/1/qr")
    await user.should_see("http://test/v/1")
    await user.should_see(kind=ui.html)


async def test_no_footer_without_operator(ui_user):
    user = await ui_user("fahrer")
    await user.open("/")
    await user.should_not_see("Betreiber")
