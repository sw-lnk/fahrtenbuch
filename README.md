# Fahrtenbuch

Elektronisches Fahrtenbuch für Feuerwehrfahrzeuge. Es ersetzt das handschriftliche Fahrtenbuch im Fahrzeug: QR-Code am Fahrzeug scannen, Fahrt starten, nach der Rückkehr km-Stand eintragen, fertig.

- **Fürs Handy gebaut**: eine Spalte, große Schaltflächen, Ziffernblock für km-Stände, Plausibilitätsprüfung der Eingaben.
- **Einheiten und Rollen**: Jeder sieht nur die Fahrzeuge seiner Einheit. Einheitsführer verwalten ihre Mitglieder, Admins alles.
- **Führerscheinklassen**: LKW (Klasse C) starten nur Fahrer mit passendem Führerschein.
- **Nachvollziehbar**: Fahrten werden nie gelöscht, jede Korrektur wird mit Begründung protokolliert.
- **Auswertung**: Fahrtenübersicht und CSV-Export für LibreOffice.
- **Selbst betrieben**: Python, [NiceGUI](https://nicegui.io), FastAPI und SQLite. Läuft als systemd-Dienst, z. B. in einem Proxmox-LXC. Keine Daten an externe Dienste.

## Funktionen
- **Fahrt starten und beenden** je Fahrzeug. Erfasst werden Beginn, Ende, Fahrtziel, Grund, km-Stand bei Start und Ende sowie der Fahrer.
- **Einheiten** (z. B. Löschzug, Löschgruppe): Jedes Fahrzeug gehört zu einer Einheit, ein Benutzer kann mehreren Einheiten angehören.
  - Benutzer sehen nur Fahrzeuge und Fahrten ihrer Einheiten, auch in Liste und Export.
  - Als Fahrer wählbar sind die Mitglieder der Einheit des Fahrzeugs.
  - Admins sehen alles. Fahrzeuge ohne Einheit sehen nur Admins.
- **Führerscheinklasse** je Fahrzeug und je Benutzer: Klasse B (PKW) oder Klasse C (LKW), Vorgabe B. Klasse C darf auch Fahrzeuge der Klasse B fahren.
  - Mitglieder können nur Fahrten auf Fahrzeugen starten, die ihre Klasse abdeckt. Andere Fahrzeuge sind sichtbar, aber gesperrt („Nur mit Führerschein Klasse C“).
  - Als Fahrer wählbar sind nur Mitglieder mit passender Klasse. Admins können Fahrten für passende Fahrer eintragen.
  - Eine laufende Fahrt kann jedes Mitglied der Einheit beenden.
  - Die Klasse setzt der Admin (Verwaltung, `--license C` in der Kommandozeile).
- **Rollen**:
  - **Mitglied** sieht die Fahrzeuge seiner Einheiten, je Fahrzeug nur die letzte Fahrt, und erfasst Fahrten.
  - **Einheitsführer** (je Einheit, vom Admin vergeben) hat die Seite „Meine Einheit“. Dort legt er Benutzer für seine Einheit an, schaltet bestehende Benutzer per Benutzername frei und entfernt Mitglieder aus der Einheit. Außerdem sieht er die Fahrtenübersicht seiner Einheiten und exportiert sie als CSV.
  - **Admin** sieht und verwaltet alles: Einheiten, Fahrzeuge, Benutzer, Rollen, Passwörter, Korrekturen.
- **QR-Code je Fahrzeug** zum Ausdrucken. Scannen öffnet direkt die Seite des Fahrzeugs.
- **Plausibilitätsprüfungen**:
  - Ein Start-km, der vom letzten Stand abweicht, muss bestätigt werden.
  - Der End-km darf nicht kleiner als der Start-km sein.
  - Es kann je Fahrzeug nur eine Fahrt gleichzeitig laufen.
- **Keine Löschung**: Admins können korrigieren, jede Änderung wird mit altem und neuem Wert, Bearbeiter und Begründung protokolliert.
- **Fahrtenübersicht und CSV-Export** (Semikolon, UTF-8) für LibreOffice, filterbar nach Fahrzeug und Zeitraum. Nur für Admins (alles) und Einheitsführer (nur geführte Einheiten).
- **Anmeldung** mit Benutzername und Passwort:
  - Passwörter werden mit scrypt gehasht.
  - Nach 5 Fehlversuchen wird der Login für 5 Minuten gesperrt.
  - Die Anmeldung gilt 30 Tage.

## Lokal starten
```bash
uv sync
uv run fahrtenbuch-admin add-unit "Löschzug Musterstadt"
uv run fahrtenbuch-admin create-user admin "Vorname Nachname" --admin
uv run fahrtenbuch-admin create-user fuehrer "Erika Beispiel" --lead "Löschzug Musterstadt" --license C
uv run fahrtenbuch-admin create-user mmuster "Max Muster" --unit "Löschzug Musterstadt"
uv run fahrtenbuch-admin add-vehicle "HLF 20" --plate "WES-XX 123" --initial-km 12345 --unit "Löschzug Musterstadt" --license C
FB_COOKIE_SECURE=0 uv run uvicorn --factory fahrtenbuch.main:create_app --reload
```
Danach http://127.0.0.1:8000 öffnen.

## Konfiguration (Umgebungsvariablen)
| Variable | Standard | Bedeutung |
|---|---|---|
| `FB_DATA_DIR` | `data` | Datenbank |
| `FB_COOKIE_SECURE` | `1` | Cookie nur über HTTPS senden; lokal `0` |
| `FB_TIMEZONE` | `Europe/Berlin` | Zeitzone |
| `FB_SESSION_DAYS` | `30` | Dauer der Anmeldung |
| `FB_BASE_URL` | – | Öffentliche Adresse für die QR-Codes, z. B. `https://fahrtenbuch.example.de` |
| `FB_HOST` / `FB_PORT` | `127.0.0.1` / `8000` | Nur im Dienst: Adresse und Port für uvicorn |
| `FB_FORWARDED_ALLOW_IPS` | `127.0.0.1` | Nur im Dienst: Adresse(n) des Reverse Proxys, deren `X-Forwarded-For` gilt |
| `FB_INITIAL_ADMIN` | – | Legt bei leerer Datenbank ein Admin-Konto an, Passwort steht einmal im Log |
| `FB_MAX_BODY_BYTES` | `1000000` | Größte erlaubte Anfrage |
| `FB_OPERATOR_NAME` | – | Betreiber im Seitenfuß, z. B. `Freiwillige Feuerwehr Musterstadt` |
| `FB_OPERATOR_ADDRESS` | – | Anschrift des Betreibers (eine Zeile) |
| `FB_OPERATOR_CONTACT` | – | E-Mail (wird zum Mail-Link) oder Telefonnummer |
| `FB_OPERATOR_URL` | – | Hauptseite der Organisation, muss mit `https://` oder `http://` beginnen |

## Aufbau
- `service.py`: Rechte (Einheiten, Rollen) und Prüfungen, unabhängig von der Oberfläche.
- `pages.py`: NiceGUI-Seiten. Jede Aktion lädt den Benutzer erneut aus der Sitzung, ein deaktivierter Benutzer kann also auch aus einem offenen Tab nichts mehr speichern.
- `main.py`: App-Factory mit den reinen HTTP-Endpunkten: Anmelden und Abmelden (setzen das httponly-Cookie), CSV-Export, `/healthz`, Sicherheits-Header.
- `repo.py`, `db.py`, `auth.py`: Datenbank, Sitzungen, Passwörter.

## Betrieb im Internet
Die App läuft in einem Proxmox-LXC (Debian 13) als systemd-Dienst mit uvicorn. Anleitung: [`deploy/ANLEITUNG.md`](deploy/ANLEITUNG.md).
```bash
apt install -y git python3-venv
git clone <repo-url> /opt/fahrtenbuch && cd /opt/fahrtenbuch
install -m 600 deploy/env.example .env && nano .env
systemctl enable --now /opt/fahrtenbuch/deploy/fahrtenbuch.service
journalctl -u fahrtenbuch | grep "Erstes Admin"     # start password of the first admin
```
- Beim ersten Start und nach Änderungen an `deploy/requirements.txt` baut der Dienst die Python-Umgebung selbst, mit `pip --require-hashes`. Update: `git pull` und `systemctl restart fahrtenbuch`.
- **Abhängigkeiten geändert?** Dann `deploy/requirements.txt` neu erzeugen und mit committen: `uv export --frozen --no-dev --no-emit-project -o deploy/requirements.txt`. Ein Test schlägt sonst fehl.
- **Genau ein Worker**: Login-Sperre und Seitenzustand von NiceGUI liegen im Speicher des Prozesses.
- `FB_FORWARDED_ALLOW_IPS` nur auf die Adresse des Reverse Proxys setzen, sonst lässt sich die Login-Sperre mit gefälschter IP umgehen.
- Der Dienst läuft als `DynamicUser` mit starker systemd-Härtung und darf nur `/var/lib/fahrtenbuch` und `/var/cache/fahrtenbuch` beschreiben.
- HTTPS macht ein vorgeschalteter Reverse Proxy, der **WebSockets** durchreichen muss (`/_nicegui_ws/`).
- Datensicherung über Proxmox-Backups des Containers.

## Entwicklung
```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
