# Fahrtenbuch

Elektronisches Fahrtenbuch für Feuerwehrfahrzeuge. Es ist eine Webanwendung, die fürs Handy ausgelegt ist.

## Funktionen
- **Fahrt starten und beenden** je Fahrzeug. Erfasst werden Beginn, Ende, Fahrtziel, Grund, km-Stand bei Start und Ende sowie der Fahrer.
- **Einheiten** (z. B. Löschzug, Löschgruppe): Jedes Fahrzeug gehört zu einer Einheit, ein Benutzer kann mehreren Einheiten angehören.
  - Benutzer sehen nur Fahrzeuge und Fahrten ihrer Einheiten, auch in Liste und Export.
  - Als Fahrer wählbar sind die Mitglieder der Einheit des Fahrzeugs.
  - Admins sehen alles. Fahrzeuge ohne Einheit sehen nur Admins.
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
uv run fahrtenbuch-admin add-unit "LE Hamminkeln"
uv run fahrtenbuch-admin create-user admin "Vorname Nachname" --admin
uv run fahrtenbuch-admin create-user fuehrer "Erika Beispiel" --lead "Löschzug Hamminkeln"
uv run fahrtenbuch-admin create-user mmuster "Max Muster" --unit "Löschzug Hamminkeln"
uv run fahrtenbuch-admin add-vehicle "HLF 20" --plate "WES-XX 123" --initial-km 12345 --unit "Löschzug Hamminkeln"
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
| `FB_HOST` / `FB_PORT` | `127.0.0.1` / `8000` | Adresse und Port für `fahrtenbuch-serve` |
| `FB_FORWARDED_ALLOW_IPS` | `127.0.0.1` | Adressen des Reverse Proxys, deren `X-Forwarded-*`-Header gelten (Komma-Liste, Netze erlaubt). Nur den Proxy eintragen. |
| `FB_MAX_BODY_BYTES` | `1000000` | Größte erlaubte Anfrage |

## Betrieb im Internet
Der Produktionsstart ist `fahrtenbuch-serve` (uvicorn mit Auswertung der Proxy-Header). Die App sendet selbst HSTS, begrenzt Anfragen auf 1 MB und bietet `/healthz` für den Proxy. Zwei Betriebsarten:

- **Proxmox-LXC hinter einem Reverse Proxy** (z. B. NetBird Reverse Proxy), ohne Docker, als systemd-Dienst: [`deploy/lxc/ANLEITUNG.md`](deploy/lxc/ANLEITUNG.md)
- **Docker mit Caddy** auf einem eigenen Server: [`deploy/ANLEITUNG.md`](deploy/ANLEITUNG.md)

### Docker mit Caddy
In `deploy/` liegen ein Dockerfile und eine `docker-compose.yml` mit Caddy, der das HTTPS-Zertifikat automatisch von Let's Encrypt holt. Voraussetzungen sind ein Server mit Docker und ein DNS-Eintrag auf den Server.
```bash
cd deploy
cp .env.example .env    # set DOMAIN
docker compose up -d --build
docker compose exec app fahrtenbuch-admin create-user admin "Vorname Nachname" --admin
```
**Datensicherung**: Das Volume `fahrtenbuch-data` enthält die Datenbank und sollte regelmäßig gesichert werden. Eine geprüfte Kopie im laufenden Betrieb schreibt `fahrtenbuch-admin backup <zieldatei>`.

## Entwicklung
```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
