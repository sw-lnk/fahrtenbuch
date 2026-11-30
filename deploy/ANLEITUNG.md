# Anleitung: Fahrtenbuch im Internet betreiben

Stand: 30.11.2026

Diese Anleitung beschreibt den Betrieb mit Docker und Caddy auf einem eigenen Server. Für einen Proxmox-LXC hinter einem Reverse Proxy (z. B. NetBird) gilt [`lxc/ANLEITUNG.md`](lxc/ANLEITUNG.md).

> **Hinweis:** Dockerfile, `docker-compose.yml` und Caddyfile wurden noch nicht auf einem echten Server getestet. Den ersten Durchlauf deshalb mit Testdaten machen und Abschnitt 7 (Abnahme) vollständig abarbeiten.

## 1. Aufbau

```
Handy ──HTTPS──▶ Caddy (Port 80/443, Zertifikat von Let's Encrypt)
                   │
                   ▼ intern, Port 8000
                 App (FastAPI/uvicorn) ──▶ SQLite in Volume "fahrtenbuch-data" (/data)
```

- **Caddy** holt und erneuert das HTTPS-Zertifikat automatisch und leitet HTTP auf HTTPS um.
- **App** ist nur über Caddy erreichbar, nicht direkt aus dem Internet.
- **Daten** liegen im Docker-Volume `fahrtenbuch-data` als `/data/fahrtenbuch.sqlite3`. Ein Neubau des Containers löscht sie nicht.
- Schemaänderungen (`MIGRATIONS` in `db.py`) laufen beim Start der App automatisch.

## 2. Voraussetzungen

| Was | Empfehlung |
|---|---|
| Server | vServer mit Debian 12/13 oder Ubuntu 24.04, 1 vCPU, 1 GB RAM, 10 GB Platte reichen |
| Standort | Rechenzentrum in Deutschland/EU. Mit dem Anbieter einen Vertrag zur Auftragsverarbeitung (AVV) schließen, denn Fahrernamen sind personenbezogene Daten |
| Domain | z. B. `fahrtenbuch.<eure-domain>.de`, mit A-Eintrag (IPv4) und ggf. AAAA-Eintrag (IPv6) auf den Server |
| Ports | 22 (SSH), 80 und 443 aus dem Internet erreichbar |
| Zugang | SSH mit Schlüssel, nicht mit Passwort |

Den DNS-Eintrag **vor** dem ersten Start setzen, sonst kann Caddy kein Zertifikat holen. Prüfen mit:
```bash
dig +short fahrtenbuch.example.de   # must print the server IP
```

## 3. Server vorbereiten

Als `root` bzw. mit `sudo`:
```bash
apt update && apt full-upgrade -y
apt install -y unattended-upgrades ufw git
dpkg-reconfigure -plow unattended-upgrades     # automatic security updates

# own user for operation (if not present yet)
adduser fbadmin
usermod -aG sudo fbadmin

# firewall
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
```

SSH-Anmeldung per Passwort abschalten, sobald die Anmeldung mit Schlüssel funktioniert (`PasswordAuthentication no` in `/etc/ssh/sshd_config`, dann `systemctl restart ssh`).

### Docker installieren
Nach der offiziellen Anleitung für die jeweilige Distribution: <https://docs.docker.com/engine/install/> (Abschnitt „Install using the apt repository“). Danach:
```bash
sudo usermod -aG docker fbadmin   # log out and in again afterwards
docker version
docker compose version            # compose plugin v2 required
```

Hinweis: Docker trägt seine Portfreigaben an `ufw` vorbei ein. Das ist hier unkritisch, weil nur Caddy Ports veröffentlicht (80/443) und die App keine.

## 4. Code auf den Server bringen

Variante A, mit Git-Remote (z. B. privates Repository):
```bash
git clone <repo-url> ~/fahrtenbuch
```

Variante B, ohne Remote, vom Notebook aus (nur versionierte Dateien, also ohne `data/`, `.venv/` und `.env`):
```bash
cd ~/cowork/projekte/fahrtenbuch
git archive --format=tar HEAD | ssh fbadmin@<server> 'mkdir -p ~/fahrtenbuch && tar -x -C ~/fahrtenbuch'
```

`data/` mit den lokalen Daten nicht mitkopieren. Wer die lokale Datenbank übernehmen will, nutzt Abschnitt 9 (Wiederherstellung).

## 5. Konfigurieren

```bash
cd ~/fahrtenbuch/deploy
cp .env.example .env
nano .env        # DOMAIN=fahrtenbuch.<eure-domain>.de
```

`DOMAIN` wird an zwei Stellen verwendet: Caddy holt dafür das Zertifikat, und die App bildet daraus `FB_BASE_URL` für die QR-Codes. Weitere Einstellungen (`FB_TIMEZONE`, `FB_SESSION_DAYS`) haben passende Standardwerte; bei Bedarf in `docker-compose.yml` unter `app.environment` ergänzen. `FB_COOKIE_SECURE` bleibt auf dem Standard `1`.

## 6. Starten und einrichten

```bash
cd ~/fahrtenbuch/deploy
docker compose up -d --build
docker compose ps                  # both services "running"
docker compose logs -f caddy       # wait for "certificate obtained successfully", then Ctrl+C
```

Erste Einheit, ersten Admin und Fahrzeuge anlegen. Das Passwort wird interaktiv abgefragt:
```bash
docker compose exec app fahrtenbuch-admin add-unit "Löschzug Hamminkeln"
docker compose exec app fahrtenbuch-admin create-user admin "Vorname Nachname" --admin
docker compose exec app fahrtenbuch-admin add-vehicle "HLF 20" --plate "WES-XX 123" --initial-km 12345 --unit "Löschzug Hamminkeln"
```
Alles Weitere (Benutzer, Einheitsführer, Fahrzeuge) geht danach über die Verwaltung im Browser.

## 7. Abnahme (beim ersten Mal vollständig prüfen)

- [ ] `https://<DOMAIN>` öffnet die Anmeldung, das Schloss im Browser zeigt ein gültiges Zertifikat.
- [ ] `http://<DOMAIN>` leitet auf `https://` um.
- [ ] Die App ist nicht direkt erreichbar: `curl -m 5 http://<server-ip>:8000` läuft in einen Fehler.
- [ ] Anmeldung als Admin klappt; nach 5 falschen Passwörtern greift die Sperre.
- [ ] Zeitzone stimmt: Beim Start einer Fahrt wird die aktuelle deutsche Uhrzeit vorgeschlagen. Kurzprüfung:
  ```bash
  docker compose exec app python -c "from zoneinfo import ZoneInfo; from datetime import datetime; print(datetime.now(ZoneInfo('Europe/Berlin')))"
  ```
  Bricht das mit `ZoneInfoNotFoundError` ab, fehlen im Image die Zeitzonendaten. Abhilfe: `uv add tzdata` im Projekt, committen, neu bauen.
- [ ] Ein ausgedruckter QR-Code führt am Handy auf `https://<DOMAIN>/v/<id>`.
- [ ] Fahrt am Handy starten und beenden, als Mitglied einer anderen Einheit das Fahrzeug **nicht** sehen (404).
- [ ] CSV-Export als Admin herunterladen und in LibreOffice öffnen (Trennzeichen Semikolon, UTF-8).
- [ ] Nach `sudo reboot` läuft alles wieder von selbst (`restart: unless-stopped`).
- [ ] Eine Datensicherung erstellen und auf einem Testserver oder lokal wiederherstellen (Abschnitte 8 und 9).

## 8. Datensicherung

`fahrtenbuch-admin backup` nutzt die Online-Backup-Funktion von SQLite. Sie liefert auch im laufenden Betrieb eine konsistente Kopie und prüft sie anschließend (`PRAGMA integrity_check`).

```bash
mkdir -p ~/backups && chmod 700 ~/backups
cd ~/fahrtenbuch/deploy
docker compose exec -T app fahrtenbuch-admin backup /tmp/backup.sqlite3
docker compose exec -T app cat /tmp/backup.sqlite3 > ~/backups/fahrtenbuch-$(date +%F).sqlite3
docker compose exec -T app rm /tmp/backup.sqlite3
```

Die übertragene Datei lässt sich auf dem Server zusätzlich prüfen (muss `ok` ausgeben):
```bash
python3 -c "import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute('PRAGMA integrity_check').fetchone()[0])" ~/backups/fahrtenbuch-$(date +%F).sqlite3
```

**Automatisch:** Die drei Befehle in ein Skript `~/backup-fahrtenbuch.sh` schreiben (mit `set -euo pipefail` und `cd ~/fahrtenbuch/deploy` am Anfang), ausführbar machen und per `crontab -e` täglich starten. Alte Sicherungen nach der festgelegten Frist löschen:
```
30 2 * * * $HOME/backup-fahrtenbuch.sh && find $HOME/backups -name 'fahrtenbuch-*.sqlite3' -mtime +30 -delete
```

**Außer Haus:** Eine Sicherung auf demselben Server schützt nicht vor dessen Ausfall. Die Dateien zusätzlich verschlüsselt an einen zweiten Ort kopieren (z. B. `gpg --symmetric` und dann per `scp`/`rsync` auf einen Rechner der Wehr). Die Aufbewahrungsdauer der Sicherungen muss zur Löschfrist passen, die mit dem Datenschutzbeauftragten noch festzulegen ist.

## 9. Wiederherstellung

```bash
cd ~/fahrtenbuch/deploy
docker compose stop app
docker compose run --rm --no-deps -T app sh -c \
  'rm -f /data/fahrtenbuch.sqlite3-wal /data/fahrtenbuch.sqlite3-shm && cat > /data/fahrtenbuch.sqlite3' \
  < ~/backups/fahrtenbuch-JJJJ-MM-TT.sqlite3
docker compose start app
```

Die Datei wird per `cat` hineingeschrieben, damit sie dem App-Benutzer im Container gehört. Die alten `-wal`/`-shm`-Dateien müssen weg, sonst passen sie nicht zur zurückgespielten Datenbank. Auf dieselbe Weise lässt sich auch eine lokale Datenbank aus `data/` übernehmen (vorher lokal mit dem Befehl aus Abschnitt 8 eine konsistente Kopie ziehen).

## 10. Aktualisieren

```bash
cd ~/fahrtenbuch/deploy
~/backup-fahrtenbuch.sh                       # backup first
git pull                                      # or variant B from section 4 again
docker compose build --pull app               # also fetches security updates of the base image
docker compose pull caddy
docker compose up -d
docker compose logs --tail=50 app
```

Neue Spalten aus `MIGRATIONS` werden beim Start automatisch angelegt. Danach kurz anmelden und eine Fahrzeugseite öffnen.

## 11. Fehlersuche

| Symptom | Ursache / Prüfung |
|---|---|
| Kein Zertifikat, Browser meldet Fehler | DNS zeigt nicht auf den Server oder Port 80/443 ist zu. `docker compose logs caddy` lesen. Nach mehreren Fehlversuchen sperrt Let's Encrypt die Domain für eine Weile, also erst die Ursache beheben, dann neu starten. |
| `502 Bad Gateway` | App läuft nicht: `docker compose ps`, `docker compose logs app` |
| Anmeldung „hält“ nicht | Seite wird über `http://` statt `https://` aufgerufen; das Cookie wird nur über HTTPS gesendet. |
| QR-Code zeigt falsche Adresse | `DOMAIN` in `.env` prüfen, dann `docker compose up -d` |
| Admin-Passwort vergessen | `docker compose exec app fahrtenbuch-admin set-password admin` |

Nützliche Befehle:
```bash
docker compose logs -f app       # live log
docker compose restart app
docker compose down              # stops; volumes (data!) remain
```
**Nie** `docker compose down -v` ausführen: Das löscht die Volumes und damit die Datenbank und die Zertifikate.
