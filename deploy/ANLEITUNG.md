# Anleitung: Fahrtenbuch in einem Proxmox-LXC

Stand: 04.12.2026

Kurzfassung: Repository klonen, `.env` ausfüllen, Dienst starten. Den Rest erledigt [`fahrtenbuch.service`](fahrtenbuch.service): Beim ersten Start richtet der Dienst die Python-Umgebung ein, legt die Datenbank an und erzeugt das erste Admin-Konto. HTTPS übernimmt ein vorgeschalteter Reverse Proxy, z. B. der NetBird Reverse Proxy oder Nginx Proxy Manager.

```
Handy ──HTTPS──▶ Reverse Proxy ──HTTP, Port 8000──▶ LXC: uvicorn (fahrtenbuch.service)
```

| Pfad | Inhalt |
|---|---|
| `/opt/fahrtenbuch` | das geklonte Repository, für den Dienst nur lesbar |
| `/opt/fahrtenbuch/.env` | Einstellungen (nicht im Repository) |
| `/var/lib/fahrtenbuch` | Datenbank, nur für den Dienst lesbar |
| `/var/cache/fahrtenbuch` | Python-Umgebung, wird bei Bedarf neu gebaut |

**Sicherheit:**
- Der Dienst läuft als eigener, von systemd verwalteter Benutzer (`DynamicUser`) ohne Sonderrechte.
- Schreiben darf er nur in sein Daten- und sein Cache-Verzeichnis. Systemaufrufe sind gefiltert.
- Python-Pakete installiert pip nur, wenn ihre Prüfsumme zu `deploy/requirements.txt` passt. Die Liste ist aus `uv.lock` erzeugt.

> **Getestet** (04.12.2026, auf dem Notebook, als systemd-Benutzerdienst mit Pfaden im Testordner):
> - erster Start mit Paketinstallation (rund 25 s) und erstem Admin-Konto,
> - Neustart ohne Neuinstallation,
> - die ganze Oberfläche im Browser, mit Systemaufruf-Filter und Schreibschutz,
> - die Admin-Befehle direkt.
>
> **Ungetestet** (geht nur als root in einem echten System):
> - `DynamicUser`,
> - die Schutzoptionen, die Rechte entziehen (`CapabilityBoundingSet`, `ProtectClock`, `ProtectKernel*`, `PrivateDevices`),
> - der Aufruf der Admin-Befehle über `systemd-run`,
> - die NetBird-Einrichtung.
>
> Den ersten Durchlauf mit erfundenen Testdaten machen.

## 1. LXC anlegen
- Vorlage **Debian 13**, weil die App Python ≥ 3.12 braucht und Debian 13 Python 3.13 mitbringt.
- **Unprivilegiert**, Option **Nesting** an (bei neuen Containern Standard). Die Schutzoptionen des Dienstes brauchen Nesting.
- 1 vCPU, 512 MB RAM, 4 GB Platte, feste IP.
- Port 8000 nur für den Reverse Proxy freigeben (Proxmox-Firewall oder NetBird-Zugriffsregeln).

## 2. Installieren (im Container als root)
```bash
apt update && apt install -y git python3-venv unattended-upgrades
git clone <repo-url> /opt/fahrtenbuch
cd /opt/fahrtenbuch
install -m 600 deploy/env.example .env
nano .env
systemctl enable --now /opt/fahrtenbuch/deploy/fahrtenbuch.service
```
`unattended-upgrades` spielt die Sicherheitsupdates von Debian automatisch ein.

**Private Repositorys:** Ist das Repository auf GitHub privat, im Container einen Deploy-Key anlegen (`ssh-keygen -t ed25519`), den öffentlichen Schlüssel in GitHub unter Settings → Deploy keys nur lesend eintragen und per SSH klonen (`git clone git@github.com:<user>/<repo>.git /opt/fahrtenbuch`).

**In `.env` anpassen** (Erklärungen stehen in der Datei):
- `FB_BASE_URL`: die öffentliche HTTPS-Adresse (für die QR-Codes).
- `FB_HOST`: `0.0.0.0` oder besser nur die Adresse, über die der Proxy kommt (z. B. die NetBird-IP).
- `FB_FORWARDED_ALLOW_IPS`: bleibt vorerst `127.0.0.1` und wird in Abschnitt 4 eingetragen.
- `FB_INITIAL_ADMIN`: Benutzername des ersten Admin-Kontos.
- `FB_OPERATOR_NAME`, `FB_OPERATOR_ADDRESS`, `FB_OPERATOR_CONTACT`, `FB_OPERATOR_URL`: Betreiberangaben für den Seitenfuß. In der Vorlage auskommentiert, also einkommentieren und die echten Angaben eintragen. Ohne Angaben gibt es keinen Footer. Die URL muss mit `https://` oder `http://` beginnen, sonst startet der Dienst nicht.

Der erste Start dauert etwas länger, weil pip die Pakete installiert:
```bash
systemctl status fahrtenbuch
curl http://127.0.0.1:8000/healthz                  # → ok
journalctl -u fahrtenbuch | grep "Erstes Admin"      # Startpasswort des Admin-Kontos
```
Mit diesem Konto anmelden und unter „Mein Konto“ sofort ein eigenes Passwort setzen. Einheiten, Fahrzeuge und Benutzer legst du danach in der Weboberfläche unter „Verwaltung“ an.

## 3. Admin-Befehle (selten nötig)
Für Handsicherung und Passwort-Notfall gibt es die Kommandozeile. Sie läuft über `systemd-run` als derselbe Benutzer wie der Dienst, damit die Dateirechte stimmen. Einmalig den Kurzbefehl anlegen:
```bash
cat >> /root/.bashrc <<'EOF'
alias fahrtenbuch-admin='systemd-run --quiet --pty --wait --collect -p DynamicUser=yes -p User=fahrtenbuch -p StateDirectory=fahrtenbuch -p CacheDirectory=fahrtenbuch -p EnvironmentFile=/opt/fahrtenbuch/.env -p WorkingDirectory=/opt/fahrtenbuch -E FB_DATA_DIR=/var/lib/fahrtenbuch -E PYTHONPATH=/opt/fahrtenbuch/src /var/cache/fahrtenbuch/venv/bin/python -m fahrtenbuch.cli'
EOF
. /root/.bashrc
fahrtenbuch-admin --help
```
Beispiele: `fahrtenbuch-admin set-password admin` und `fahrtenbuch-admin backup /var/lib/fahrtenbuch/sicherung-$(date +%F).sqlite3`.

## 4. Reverse Proxy einrichten
**NetBird Reverse Proxy** ([Doku](https://docs.netbird.io/manage/reverse-proxy)): Am besten läuft der NetBird-Client im LXC. Der Container braucht dafür `/dev/net/tun`, auf dem Proxmox-Host in `/etc/pve/lxc/<ctid>.conf`:
```
lxc.cgroup2.devices.allow: c 10:200 rwm
lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
```
Danach im NetBird-Dashboard unter „Reverse Proxy“ einen Service anlegen: Domain, Ziel dieser Peer, Port `8000`, HTTP. Lauscht die App nur auf der NetBird-IP (`FB_HOST=<NetBird-IP>`), muss NetBird vor der App starten:
```bash
systemctl edit fahrtenbuch     # insert: [Unit] + After=netbird.service
```

**Andere Proxys** (Nginx Proxy Manager, Caddy, Traefik): Ziel `http://<lxc-ip>:8000`. `X-Forwarded-For` und `X-Forwarded-Proto` setzen alle drei von sich aus.

**WebSockets:** Die Oberfläche braucht je offener Seite eine WebSocket-Verbindung (`/_nicegui_ws/`). Caddy und Traefik reichen sie von sich aus durch, bei Nginx Proxy Manager „Websockets Support“ einschalten. NetBird unterstützt WebSockets seit v0.65.2, die Funktion ist dort noch Beta ([Release-Hinweis](https://forum.netbird.io/t/netbird-v0-65-2-released/544)).

**Proxy-Adresse eintragen (wichtig):** Davon hängt die Login-Sperre nach 5 Fehlversuchen ab. Die App übernimmt die Handy-IP aus `X-Forwarded-For` nur von Adressen in `FB_FORWARDED_ALLOW_IPS`. Steht dort mehr als der Proxy (z. B. `*` oder das ganze LAN), kann jeder, der Port 8000 erreicht, eine falsche IP vortäuschen und die Sperre umgehen.
1. Die öffentliche Adresse am Handy aufrufen.
2. `journalctl -u fahrtenbuch -n 20` zeigen. Die Adresse vor dem Doppelpunkt in `INFO: 100.92.x.y:12345 - "GET /login …"` ist der Proxy.
3. Genau diese Adresse in `.env` bei `FB_FORWARDED_ALLOW_IPS` eintragen (mehrere durch Komma, keine ganzen Netze), dann `systemctl restart fahrtenbuch`.
4. Noch einmal aufrufen. Im Log steht jetzt die öffentliche IP des Handys.

**Datenschutz:** Der Proxy entschlüsselt HTTPS und sieht Passwörter und Fahrernamen im Klartext. Beim gehosteten NetBird ist deshalb ein Vertrag zur Auftragsverarbeitung nötig, oder NetBird wird selbst betrieben. Das mit dem Datenschutzbeauftragten der Stadt klären.

**Nur im Heimnetz testen, ohne Proxy:** In `.env` `FB_COOKIE_SECURE=0` und `FB_BASE_URL=http://<lxc-ip>:8000` setzen. Vor dem Betrieb über den Proxy wieder auf `1` stellen.

## 5. Aktualisieren
```bash
fahrtenbuch-admin backup /var/lib/fahrtenbuch/vor-update-$(date +%F_%H%M).sqlite3
cd /opt/fahrtenbuch && git pull
systemctl daemon-reload && systemctl restart fahrtenbuch
```
- Haben sich die Abhängigkeiten geändert, baut der Dienst die Python-Umgebung beim Start neu.
- Datenbankänderungen laufen beim Start automatisch.
- `.env` bleibt unverändert. Neue Einstellungen stehen in `deploy/env.example`, nach einem Update kurz vergleichen: `diff deploy/env.example .env`.

## 6. Datensicherung
- **Proxmox sichert den Container**: Unter „Datacenter → Backup“ einen täglichen Job für den LXC anlegen, Modus „Snapshot“, Aufbewahrung passend zur Löschfrist (z. B. `keep-daily 7, keep-weekly 4`). SQLite übersteht eine Momentaufnahme im laufenden Betrieb. Die Sicherung zusätzlich an einen zweiten Ort kopieren (Proxmox Backup Server oder externes Laufwerk).
- **Von Hand**, z. B. vor einem Update: `fahrtenbuch-admin backup …` (Abschnitt 3). Die Kopie ist geprüft (Integritätstest).
- Die Aufbewahrungsdauer muss zur Löschfrist für Fahrten passen, die noch festzulegen ist.

**Wiederherstellen:** Am einfachsten den ganzen Container in Proxmox zurücksichern („Restore“). Für eine einzelne Datenbankdatei:
```bash
systemctl stop fahrtenbuch
cd /var/lib/fahrtenbuch && rm -f fahrtenbuch.sqlite3-wal fahrtenbuch.sqlite3-shm
cp <sicherung>.sqlite3 fahrtenbuch.sqlite3
systemctl start fahrtenbuch      # systemd fixes the file ownership on start
```

## 7. Abnahme
- [ ] `https://<domain>` zeigt die Anmeldung mit gültigem Zertifikat.
- [ ] Anmeldung mit dem Startpasswort aus dem Log klappt. Danach ist ein eigenes Passwort gesetzt.
- [ ] Im Log steht die echte IP des Handys, nicht die des Proxys (Abschnitt 4).
- [ ] Mit einem Gerät im LAN schickt `curl -H "X-Forwarded-For: 1.2.3.4" http://<lxc-ip>:8000/healthz` keine falsche IP durch. Ist Port 8000 im LAN gesperrt, umso besser.
- [ ] Am Handy eine Testfahrt starten und beenden. Die Schaltflächen reagieren sofort, die Seite lädt sich nicht ständig neu (WebSockets).
- [ ] Nach 5 falschen Passwörtern greift die Sperre.
- [ ] Die Uhrzeit beim Fahrtstart stimmt (deutsche Zeit).
- [ ] Der QR-Code führt auf `https://<domain>/v/<id>`.
- [ ] Ein Mitglied einer anderen Einheit sieht das Fahrzeug nicht.
- [ ] Der CSV-Export öffnet sich in LibreOffice.
- [ ] Der Seitenfuß zeigt die echten Betreiberangaben, nicht „Musterstadt“.
- [ ] `fahrtenbuch-admin backup /var/lib/fahrtenbuch/test.sqlite3` schreibt eine Sicherung.
- [ ] Nach einem Neustart des Containers läuft die App wieder.
- [ ] Ein Proxmox-Backup des Containers lässt sich testweise als neuer Container wiederherstellen.

## 8. Fehlersuche
| Symptom | Ursache / Prüfung |
|---|---|
| Dienst startet nicht, `status=226/NAMESPACE` | Nesting für den Container einschalten |
| `Failed to load environment files` | `/opt/fahrtenbuch/.env` fehlt (Abschnitt 2) |
| Erster Start bricht bei „Installing Python packages“ ab | Keine Internetverbindung zu pypi.org, oder `python3-venv` fehlt. `journalctl -u fahrtenbuch -n 50` |
| `Cannot assign requested address` | `FB_HOST` ist eine Adresse, die (noch) nicht existiert, etwa die NetBird-IP vor dem Start von NetBird (Abschnitt 4) |
| Seite lädt, Schaltflächen reagieren nicht oder Seite lädt ständig neu | Der Proxy reicht keine WebSockets durch. Im Browser unter „Netzwerk“ nach `/_nicegui_ws/` mit Status 101 suchen |
| Proxy meldet `502` | `systemctl status fahrtenbuch`, `ss -ltnp \| grep 8000` |
| Anmeldung hält nicht | Aufruf über `http://` mit `FB_COOKIE_SECURE=1`. Über den HTTPS-Proxy aufrufen |
| Im Log steht nur die Proxy-IP | `FB_FORWARDED_ALLOW_IPS` passt nicht zur Proxy-Adresse |
| Admin-Passwort vergessen | `fahrtenbuch-admin set-password admin` |
| Python-Umgebung defekt | `rm -rf /var/cache/fahrtenbuch/venv && systemctl restart fahrtenbuch` |

Log: `journalctl -u fahrtenbuch -f`
