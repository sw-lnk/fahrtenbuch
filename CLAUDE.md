# Projekt: Fahrtenbuch
- Ziel: Elektronisches Fahrtenbuch für die Fahrzeuge der Feuerwehr Hamminkeln. Es ersetzt das handschriftliche Fahrtenbuch. Erfasst werden je Fahrt: Beginn und Ende (Datum, Uhrzeit), Fahrtziel, Grund, km-Stand bei Start und Ende, Fahrer. Fahrzeuge sind Einheiten zugeordnet, Benutzer sehen nur die Fahrzeuge ihrer Einheiten.
- Fertig, wenn: Die Anwendung läuft im Internet erreichbar per HTTPS, Fahrer erfassen Fahrten am Handy, ein Admin verwaltet Benutzer und Fahrzeuge, der Export für LibreOffice funktioniert, und Datenschutz und Löschfrist sind geklärt.
- Code / Material liegt in: `projekte/fahrtenbuch/` (Paket in `src/fahrtenbuch/`, Tests in `tests/`, Betrieb in `deploy/`)
- Technik / Werkzeuge: Python ≥ 3.12, FastAPI, Jinja2, SQLite (sqlite3 ohne ORM), qrcode. Werkzeuge: uv, ruff, pytest.
- Befehle:
  - Start (lokal): `FB_COOKIE_SECURE=0 uv run uvicorn --factory fahrtenbuch.main:create_app --reload`
  - Admin anlegen: `uv run fahrtenbuch-admin create-user <name> "<Voller Name>" --admin`
  - Test: `uv run pytest` · Lint: `uv run ruff check . && uv run ruff format --check .`
- Besonderheiten und Verbote:
  - Fahrten werden nie gelöscht. Korrekturen nur durch einen Admin, mit Begründung, und protokolliert in `trip_changes`.
  - Kein Foto-Upload (am 30.11.2026 entfernt). Daten gehen nicht an externe Dienste.
  - Sichtbarkeit nach Einheiten: Nicht-Admins sehen nur Fahrzeuge und Fahrten ihrer Einheiten. Fremde Fahrzeuge und Fahrten antworten mit 404. Neue Routen müssen `visible_units`/`can_see_unit` beachten.
  - Rollen: Admin (`users.is_admin`), Einheitsführer je Einheit (`user_units.is_leader`), Mitglied. Führer dürfen nur in ihren Einheiten Benutzer anlegen, freischalten und entfernen, aber keine Rollen, Passwörter oder Admin-Funktionen. Fahrtenübersicht und CSV-Export nur über `overview_units`. Mitglieder sehen je Fahrzeug nur die letzte Fahrt (`can_view_trip`, `repo.latest_trips`).
  - Schemaänderungen für bestehende Datenbanken über `MIGRATIONS` in `db.py`.
  - Fahrernamen sind personenbezogene Daten. Für Tests nur erfundene Daten verwenden.
  - `data/` enthält Echtdaten und gehört nicht ins Repository.

Aktueller Stand: siehe `STATUS.md` (vor Arbeitsbeginn lesen).
