# Anleitung: Fahrtenbuch in einem Proxmox-LXC hinter einem Reverse Proxy

Stand: 30.11.2026

Die App läuft ohne Docker direkt im LXC als systemd-Dienst. HTTPS übernimmt ein vorgeschalteter Reverse Proxy, z. B. der NetBird Reverse Proxy, Nginx Proxy Manager oder Caddy auf einem anderen Rechner.

> **Getestet:** App-Start mit `fahrtenbuch-serve`, Auswertung der Proxy-Header, Sicherung, `uv sync` des Installationsskripts (lokal).
> **Ungetestet:** `install.sh` als Ganzes, die systemd-Units in einem echten LXC, die Einrichtung in NetBird. Den ersten Durchlauf mit erfundenen Testdaten machen.

## 1. Aufbau

```
Handy ──HTTPS──▶ Reverse Proxy (z. B. NetBird) ──HTTP, Port 8000──▶ LXC: fahrtenbuch-serve
                 hält das Zertifikat                                 Daten: /var/lib/fahrtenbuch
```

| Pfad | Inhalt |
|---|---|
| `/opt/fahrtenbuch` | Programm und Python-Umgebung (gehört root, nur lesbar für den Dienst) |
| `/var/lib/fahrtenbuch` | Datenbank `fahrtenbuch.sqlite3` |
| `/var/backups/fahrtenbuch` | tägliche Sicherungen, 30 Tage |
| `/etc/fahrtenbuch/fahrtenbuch.env` | Einstellungen |

Der Dienst läuft als eigener Benutzer `fahrtenbuch`. Datenbankmigrationen laufen beim Start automatisch.

### Warum `FB_FORWARDED_ALLOW_IPS` wichtig ist
Der Proxy teilt der App in `X-Forwarded-For` mit, welche IP das Handy hat. Davon hängt die Login-Sperre nach 5 Fehlversuchen ab. Die App glaubt diesen Header **nur**, wenn die Anfrage von einer Adresse aus `FB_FORWARDED_ALLOW_IPS` kommt. Steht dort zu viel (z. B. `*` oder das ganze LAN), kann jeder, der Port 8000 erreicht, eine falsche IP vortäuschen und die Sperre umgehen.

## 2. LXC anlegen

- Vorlage Debian 12 oder 13, **unprivilegiert**, Option **Nesting** an (bei neuen Containern ist sie in Proxmox Standard). Nesting brauchen die Schutzoptionen des systemd-Dienstes.
- 1 vCPU, 512 MB bis 1 GB RAM, 8 GB Platte.
- Feste IP (statisch oder DHCP-Reservierung).
- Firewall: Port 8000 nur für den Proxy freigeben, entweder mit der Proxmox-Firewall auf dem Container oder, bei NetBird, über die Zugriffsregeln (siehe Abschnitt 5).

## 3. Installieren

Code in den Container bringen. Ohne Git-Remote geht das vom Notebook aus:
```bash
cd ~/cowork/projekte/fahrtenbuch
git archive --format=tar HEAD | ssh root@<lxc-ip> 'mkdir -p /root/fahrtenbuch-src && tar -x -C /root/fahrtenbuch-src'
```
Achtung: `git archive` nimmt nur **committete** Dateien. Vorher committen oder den Arbeitsstand ohne Echtdaten kopieren:
```bash
tar -C ~/cowork/projekte/fahrtenbuch --exclude=./data --exclude=./.venv --exclude=./.git --exclude=./deploy/.env -cf - . \
  | ssh root@<lxc-ip> 'mkdir -p /root/fahrtenbuch-src && tar -xf - -C /root/fahrtenbuch-src'
```
Den Quellordner **nicht** nach `/opt/fahrtenbuch` kopieren. Das ist der Programmordner, den das Skript selbst befüllt. Es bricht in diesem Fall ab.

Im Container als root:
```bash
bash /root/fahrtenbuch-src/deploy/lxc/install.sh
```
Das Skript:
- installiert `curl` und [uv](https://docs.astral.sh/uv/) nach `/usr/local/bin`,
- legt den Benutzer und die Verzeichnisse an,
- baut die Python-Umgebung. Ist das System-Python älter als 3.12 (Debian 12 hat 3.11), lädt uv ein passendes Python nach `/opt/fahrtenbuch/python`.
- richtet den Dienst und den Sicherungs-Timer ein.

Beim ersten Lauf legt es `/etc/fahrtenbuch/fahrtenbuch.env` an und startet die App noch **nicht**.

## 4. Konfigurieren und starten

```bash
nano /etc/fahrtenbuch/fahrtenbuch.env
```
Zunächst nur `FB_BASE_URL` auf die spätere öffentliche Adresse setzen. `FB_FORWARDED_ALLOW_IPS` bleibt vorerst `127.0.0.1` und wird in Abschnitt 5 ermittelt.

```bash
systemctl start fahrtenbuch
systemctl status fahrtenbuch
curl http://127.0.0.1:8000/healthz         # → ok

fahrtenbuch-admin add-unit "Testeinheit"
fahrtenbuch-admin create-user admin "Test Admin" --admin
```
`fahrtenbuch-admin` ist ein Hilfsbefehl. Er liest die Einstellungen und läuft als Benutzer `fahrtenbuch`, damit die Dateirechte stimmen.

## 5. Reverse Proxy einrichten

### NetBird Reverse Proxy
Dokumentation: <https://docs.netbird.io/manage/reverse-proxy>

Es gibt zwei Wege, wie der Proxy den LXC erreicht:

**a) NetBird-Client im LXC (empfohlen).** Der Container braucht dafür `/dev/net/tun`. Auf dem Proxmox-Host in `/etc/pve/lxc/<ctid>.conf` ergänzen und den Container neu starten:
```
lxc.cgroup2.devices.allow: c 10:200 rwm
lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
```
Dann im LXC den NetBird-Client installieren und mit einem Setup-Key verbinden (siehe NetBird-Doku). Im Dashboard unter „Reverse Proxy“ einen Service anlegen: eure Domain, Ziel dieser Peer, Port `8000`, HTTP.

Am saubersten ist es, wenn die App nur auf der NetBird-Adresse lauscht: `FB_HOST=<NetBird-IP des LXC>`. In `/etc/systemd/system/fahrtenbuch.service` dann die Zeile `After=netbird.service` einkommentieren und `systemctl daemon-reload` ausführen.

**b) Routing-Peer im LAN.** Der LXC bleibt ohne NetBird, und ein anderer Peer im Heimnetz leitet weiter. Die Anfrage kommt dann von der LAN-Adresse dieses Routing-Peers. Das ist weniger streng, weil jede Verbindung über diesen Peer dieselbe Absenderadresse hat.

**Vertrauenswürdige Adresse ermitteln** (gilt für beide Wege):
1. Mit `FB_FORWARDED_ALLOW_IPS=127.0.0.1` die öffentliche Adresse am Handy aufrufen.
2. `journalctl -u fahrtenbuch -n 20` zeigen. Die Zeilen sehen aus wie `INFO: 100.92.x.y:12345 - "GET /login ..."`. Die Adresse vor dem Doppelpunkt ist der Proxy.
3. Genau diese Adresse eintragen (`FB_FORWARDED_ALLOW_IPS=100.92.x.y`) und `systemctl restart fahrtenbuch` ausführen.
4. Noch einmal aufrufen. Im Log steht jetzt die öffentliche IP des Handys.

Ändert sich die Proxy-Adresse (z. B. bei mehreren Proxy-Knoten), mehrere Adressen durch Komma trennen. NetBird rät ausdrücklich davon ab, ganze Subnetze einzutragen ([Backend Service Configuration](https://docs.netbird.io/manage/reverse-proxy/service-configuration)).

**Datenschutz:** Der Proxy entschlüsselt HTTPS und sieht damit Passwörter und Fahrernamen im Klartext. Beim gehosteten NetBird ist deshalb ein Vertrag zur Auftragsverarbeitung nötig, oder ihr betreibt NetBird selbst. Das mit dem Datenschutzbeauftragten der Stadt klären.

Die Zugangsbeschränkung des NetBird-Proxys (SSO, PIN, Passwort) ist optional. Die App hat eine eigene Anmeldung. Eine zusätzliche PIN würde jedoch Angriffe auf die Anmeldeseite abhalten.

### Anderer Reverse Proxy (Nginx Proxy Manager, Caddy, Traefik)
- Ziel: `http://<lxc-ip>:8000`
- Der Proxy muss `X-Forwarded-For` und `X-Forwarded-Proto` setzen. NPM und Caddy tun das von sich aus.
- `FB_FORWARDED_ALLOW_IPS` = die IP des Proxy-Rechners, ermittelt wie oben.
- Gesundheitsprüfung: `GET /healthz` antwortet ohne Anmeldung mit `ok`.

Das Größenlimit (1 MB) und HSTS setzt die App selbst. Der Proxy muss das nicht übernehmen.

### Nur im Heimnetz testen, ohne Proxy
In der Env-Datei `FB_COOKIE_SECURE=0` und `FB_BASE_URL=http://<lxc-ip>:8000` setzen, dann `http://<lxc-ip>:8000` aufrufen. Ohne diese Einstellung hält die Anmeldung über HTTP nicht. Vor dem Betrieb über den Proxy wieder auf `1` stellen.

## 6. Abnahme

- [ ] `https://<domain>` zeigt die Anmeldung mit gültigem Zertifikat.
- [ ] Im Log steht die echte IP des Handys, nicht die des Proxys (Abschnitt 5).
- [ ] Mit einem Gerät im LAN schickt `curl -H "X-Forwarded-For: 1.2.3.4" http://<lxc-ip>:8000/healthz` keine falsche IP durch. Im Log steht die echte LAN-Adresse. Ist Port 8000 im LAN gesperrt, umso besser.
- [ ] Nach 5 falschen Passwörtern greift die Sperre.
- [ ] Die Uhrzeit beim Fahrtstart stimmt (deutsche Zeit).
- [ ] Der QR-Code führt auf `https://<domain>/v/<id>`.
- [ ] Fahrt am Handy starten und beenden. Ein Mitglied einer anderen Einheit sieht das Fahrzeug nicht.
- [ ] Der CSV-Export öffnet sich in LibreOffice.
- [ ] Nach einem Neustart des Containers läuft die App wieder.
- [ ] `systemctl start fahrtenbuch-backup` legt eine Datei in `/var/backups/fahrtenbuch` an.

## 7. Datensicherung

- **Täglich 02:30** schreibt der Timer eine geprüfte Kopie nach `/var/backups/fahrtenbuch` und löscht Kopien, die älter als 30 Tage sind. Status: `systemctl list-timers fahrtenbuch-backup`.
- Von Hand: `fahrtenbuch-admin backup /var/backups/fahrtenbuch/manuell.sqlite3`
- **Außer Haus:** Den Container mit Proxmox Backup (vzdump/PBS) sichern. Die Kopien in `/var/backups/fahrtenbuch` sind darin enthalten und in sich konsistent. Diese Sicherung zusätzlich an einem zweiten Ort aufbewahren.
- Die Aufbewahrungsdauer muss zur Löschfrist passen, die noch festzulegen ist. Die 30 Tage stehen in `deploy/lxc/fahrtenbuch-backup.service`.

### Wiederherstellen
```bash
systemctl stop fahrtenbuch
cd /var/lib/fahrtenbuch
rm -f fahrtenbuch.sqlite3-wal fahrtenbuch.sqlite3-shm
install -o fahrtenbuch -g fahrtenbuch -m 640 /var/backups/fahrtenbuch/<datei>.sqlite3 fahrtenbuch.sqlite3
systemctl start fahrtenbuch
```

## 8. Aktualisieren

Neuen Stand wie in Abschnitt 3 in den Container kopieren und das Skript erneut ausführen:
```bash
bash /root/fahrtenbuch-src/deploy/lxc/install.sh
```
Das Skript sichert vorher die Datenbank (`fahrtenbuch-vor-update-…`), ersetzt das Programm und startet den Dienst neu. Die Env-Datei bleibt unverändert. Geänderte Unit-Dateien werden übernommen.

Sicherheitsupdates des Containers: `apt install unattended-upgrades`.

## 9. Fehlersuche

| Symptom | Ursache / Prüfung |
|---|---|
| Dienst startet nicht, `status=226/NAMESPACE` | Nesting für den Container einschalten oder die Schutzoptionen in der Unit auskommentieren |
| Dienst startet nicht, `Address already in use` / `Cannot assign requested address` | `FB_HOST` ist eine Adresse, die (noch) nicht existiert, etwa die NetBird-IP vor dem Start von NetBird. Siehe `After=netbird.service` |
| Proxy meldet `502` | `systemctl status fahrtenbuch`; lauscht die App auf der richtigen Adresse? `ss -ltnp \| grep 8000` |
| Anmeldung hält nicht | Aufruf über `http://` mit `FB_COOKIE_SECURE=1`. Über den HTTPS-Proxy aufrufen oder für den LAN-Test `0` setzen |
| Im Log steht nur die Proxy-IP | `FB_FORWARDED_ALLOW_IPS` passt nicht zur Proxy-Adresse |
| Admin-Passwort vergessen | `fahrtenbuch-admin set-password admin` |

Log: `journalctl -u fahrtenbuch -f`
