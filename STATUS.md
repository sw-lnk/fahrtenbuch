# Status: Fahrtenbuch
Zuletzt aktualisiert: 05.12.2026

## Stand
- **Betreiber-Footer (05.12.2026)**: Jede Seite (auch Login und Fehlerseiten) zeigt unten den Betreiber: Name, Anschrift, Kontakt (E-Mail als Mail-Link oder Telefon) und einen Link zur Hauptseite der Organisation (öffnet in neuem Tab).
  - Einstellungen in der `.env`: `FB_OPERATOR_NAME`, `FB_OPERATOR_ADDRESS`, `FB_OPERATOR_CONTACT`, `FB_OPERATOR_URL`, Vorlage mit Platzhaltern in `deploy/env.example`. Leere Werte werden weggelassen, ohne Angaben gibt es keinen Footer. Eine URL ohne `https://`/`http://` verhindert den Start (Schutz vor `javascript:`-Links).
  - Platzhalter in `deploy/env.example` auskommentiert, damit ohne eigene Angaben kein Musterstadt-Footer live geht. `deploy/ANLEITUNG.md` nennt die Variablen (Abschnitt 2) und prüft den Footer bei der Abnahme.
  - Beim Drucken (QR-Code) ausgeblendet. Login-Seite nutzt jetzt `with frame(...)` wie alle anderen Seiten.
  - 102 Tests grün, ruff ohne Befund. Im Headless-Chromium bei 390 px und 1280 px Breite angesehen.
- **Führerscheinklasse (05.12.2026)**: Fahrzeuge und Benutzer haben eine Klasse B (PKW) oder C (LKW), Vorgabe B. C umfasst B.
  - Mitglieder starten nur Fahrten auf Fahrzeugen, die ihre Klasse abdeckt. Andere Fahrzeuge erscheinen auf der Startseite gesperrt, die Fahrzeugseite zeigt einen Hinweis statt des Formulars. Die Prüfung liegt in `service.start_trip`, nicht nur in der Oberfläche.
  - Fahrerauswahl zeigt nur Fahrer mit passender Klasse. Admins dürfen Fahrten für passende Fahrer eintragen, auch ohne eigene Klasse C.
  - Laufende Fahrten kann weiter jedes Mitglied der Einheit beenden.
  - Einstellbar in der Verwaltung (Fahrzeug anlegen/bearbeiten, Benutzer anlegen/bearbeiten), sichtbar unter „Mein Konto“, CLI `--license B|C` bei `create-user` und `add-vehicle`.
  - Migration (zwei Spalten `license_class`) an einer Kopie der lokalen `data/`-Datenbank geprüft: Daten bleiben erhalten, alles steht auf B.
  - 99 Tests grün (13 neu in `tests/test_license.py`), ruff ohne Befund. Nicht im echten Browser geprüft, nur im simulierten.
- **Sicherheitsprüfung und Fixes (04.12.2026)**: Code-Review ohne kritischen Befund. Behoben:
  - Passwortprüfung (scrypt) läuft in Worker-Threads, höchstens 2 gleichzeitig, über 32 wartende Anmeldungen werden abgewiesen. Vorher blockierten Anmeldefluten die ganze App (20 Versuche: 1,45 s Verzögerung für alle, jetzt 40 Versuche: 0,04 s).
  - Zusätzliche Login-Sperre je IP über alle Benutzernamen (20 Fehlversuche in 15 Minuten), Speicher der Sperre begrenzt (10.000 Einträge).
  - CSV-Export entschärft Zellen, die mit `= + - @` beginnen (Formel-Injektion in LibreOffice).
  - POST-Anfragen von fremden Seiten werden mit 403 abgelehnt (`Origin`/`Sec-Fetch-Site`). Erlaubt sind der Host der Anfrage und der Host von `FB_BASE_URL`.
  - Offen, bewusst nicht geändert: NiceGUI-WebSocket nimmt jede Herkunft an (durch `SameSite=Lax` und geheime Seitenkennung abgesichert), keine Content-Security-Policy, Größenlimit nur bei angegebener Länge.
- **pip-audit (05.12.2026)**: `deploy/requirements.txt` (52 Pakete) und alle Gruppen aus `uv.lock` geprüft, keine bekannten Schwachstellen. Aufruf ohne venv: `uvx pip-audit -r deploy/requirements.txt --disable-pip --no-deps`.
- **Deployment per git clone (04.12.2026)**: Im LXC `git clone` nach `/opt/fahrtenbuch`, `.env` aus `deploy/env.example` anlegen, Dienst aktivieren.
  - `deploy/`: `fahrtenbuch.service`, `env.example`, `requirements.txt` (aus `uv.lock`, mit Prüfsummen), `ANLEITUNG.md`.
  - Der Dienst baut beim ersten Start und bei geänderter `requirements.txt` das venv unter `/var/cache/fahrtenbuch` selbst (`pip --require-hashes`). Die App läuft direkt aus `src/` (PYTHONPATH), kein Paketbau.
  - `DynamicUser`, Repository und System nur lesbar, Datenbank in `/var/lib/fahrtenbuch`. Härtung wie zuvor.
  - Neu: `FB_INITIAL_ADMIN` legt bei leerer Datenbank ein Admin-Konto mit Zufallspasswort an, das Passwort steht einmal im Journal.
  - Ein Test prüft, dass `deploy/requirements.txt` zu `uv.lock` passt.
  - Getestet auf dem Notebook als systemd-Benutzerdienst (Pfade im Testordner): erster Start mit Paketinstallation (~23 s), erstes Admin-Konto, Neustart ohne Neuinstallation, ganze Oberfläche im Browser unter Systemaufruf-Filter, Admin-Befehle. Ungetestet (nur als root möglich): `DynamicUser`, die rechte-entziehenden Schutzoptionen, der `systemd-run`-Alias, echter LXC, NetBird.
  - Davor am selben Tag: Docker-Variante, `install.sh`, Backup-Timer entfernt; Datensicherung über Proxmox-Backups.
- **Weboberfläche auf NiceGUI umgebaut (04.12.2026)**, fürs Handy optimiert:
  - Eine Spalte, Menü zum Ausklappen (auf dem Desktop Links in der Kopfzeile), Fahrzeuge und Fahrten als antippbare Karten statt Tabellen.
  - Große Schaltflächen, Ziffernblock für km, Datum und Uhrzeit über die native Auswahl, Schnellwahl für den Fahrtgrund (Einsatz, Übung …).
  - Plausibilitätswarnungen als Dialog, Erfolgsmeldungen als Einblendung. Verwaltung mit Reitern (Einheiten, Fahrzeuge, Benutzer).
  - Fachlogik liegt jetzt in `service.py` (Rechte, Prüfungen), die Seiten in `pages.py`. Datenbank unverändert, keine Migration.
  - Login, Logout, CSV-Export und `/healthz` bleiben reines HTTP. Das Sitzungs-Cookie ist weiter httponly, die Login-Sperre unverändert.
  - Jede Aktion lädt den Benutzer neu aus der Sitzung: Wer deaktiviert wird, kann auch aus einem offenen Tab nichts mehr speichern.
  - Passwortwechsel meldet nur die *anderen* Geräte ab (`auth.delete_other_sessions`).
  - Jinja-Templates, `style.css` und die Abhängigkeit jinja2 sind entfernt. Neu: `nicegui>=4.1,<5`, dev `pytest-asyncio`.
  - Damals 75 Tests grün (Regeln auf der Service-Schicht, HTTP, Oberfläche mit NiceGUIs simuliertem Browser), ruff ohne Befund.
  - Im echten Chromium im Handy-Format (390×844) geprüft: Login über das Formular, Fahrt starten mit Plausibilitätsdialog, Fahrt beenden, Menü, Abmelden, Verwaltung, Fahrtenübersicht, QR-Code. Es werden keine externen Ressourcen geladen.
- Fahrten starten und beenden, Plausibilitätsprüfungen für km-Stände und Zeiten.
- Anmeldung mit Benutzer und Passwort, Sperre bei Fehlversuchen.
- **Einheiten**: Fahrzeug → eine Einheit, Benutzer → mehrere Einheiten.
  - Benutzer sehen nur Fahrzeuge und Fahrten ihrer Einheiten, auch in Liste, Detail und CSV.
  - Als Fahrer wählbar sind nur Mitglieder der Einheit des Fahrzeugs.
  - Admins sehen alles. Fahrzeuge ohne Einheit sehen nur Admins.
- **Rolle Einheitsführer** (je Einheit, vom Admin vergeben). Seite „Meine Einheit“:
  - Benutzer für die eigene Einheit anlegen.
  - Bestehende Benutzer per Benutzername freischalten.
  - Mitglieder entfernen, aber keine anderen Führer.
- **Fahrtenübersicht und CSV-Export** nur für Admins (alles) und Einheitsführer (nur geführte Einheiten). Mitglieder bekommen 403, der Menüpunkt ist ausgeblendet.
- **Mitglieder sehen je Fahrzeug nur die letzte Fahrt.** Die Startseite zeigt für alle „Letzte Fahrt je Fahrzeug“. Ältere Fahrten öffnen sich für Mitglieder nicht, auch nicht über die direkte Adresse.
- Verwaltung:
  - Einheiten anlegen und umbenennen.
  - Benutzer bearbeiten (Name, Admin, Einheiten mit Häkchen „Mitglied“ und „Einheitsführer“).
  - Fahrzeuge bearbeiten (inkl. Einheit).
  - QR-Code je Fahrzeug.
- Korrekturen nur durch Admins, mit Protokoll. CSV-Export mit Spalte Einheit.
- Adminbefehle in der Kommandozeile: `add-unit`, `create-user --unit/--lead`, `add-vehicle --unit`, `set-password`.
- Foto-Upload und OCR wurden komplett entfernt, ebenso die Abhängigkeiten Pillow und pytesseract.
- 56 Tests grün, ruff ohne Befund. Die Migration wurde an einer Kopie der lokalen `data/`-Datenbank geprüft: Daten bleiben erhalten.

## Entscheidungen
- 05.12.2026: Führerscheinklasse nur B oder C (auf Wunsch des Auftraggebers). Vorgabe B für Bestand. Mitglieder ohne passende Klasse können ein Fahrzeug nicht starten, auch nicht für Kollegen; Admins schon (für passende Fahrer). Beenden bleibt frei.
- 30.11.2026: Anmeldung mit Benutzername und Passwort, je Fahrer ein eigenes Konto.
- 30.11.2026: FastAPI, SQLite ohne ORM, serverseitiges HTML.
- 04.12.2026: Oberfläche mit NiceGUI (auf Wunsch des Auftraggebers). Login/Logout bleiben HTTP-Formulare, weil nur so das httponly-Cookie gesetzt werden kann.
- 30.11.2026: Foto-Upload entfernt (auf Wunsch des Auftraggebers).
- 30.11.2026: Einheiten. Ein Fahrzeug gehört zu genau einer Einheit (Annahme), Admins sehen alles.
- 30.11.2026: Einheitsführer ist eine Rolle je Einheit.
  - Freischalten bestehender Benutzer per Benutzername statt Auswahlliste: Datensparsamkeit, Führer sehen keine Namensliste der ganzen Wehr.
  - Führer dürfen keine Passwörter fremder Benutzer setzen (Schutz vor Kontoübernahme).
- 30.11.2026: Mitglieder sehen nur die letzte Fahrt je Fahrzeug. Die Übersicht ist für Führer (geführte Einheiten) und Admins. In Einheiten, in denen ein Führer nur Mitglied ist, gilt für ihn die Mitgliederregel.
- Fahrten werden nicht gelöscht. Korrekturen werden in `trip_changes` protokolliert.

## Offene Punkte
- Echte Betreiberangaben in die `.env` im LXC eintragen. Klären, ob der Footer reicht oder ein vollständiges Impressum und ein Datenschutzhinweis als eigene Seite nötig sind (Datenschutzbeauftragter).
- **Führerscheinklassen pflegen**: Nach dem Update stehen alle Fahrzeuge und Benutzer auf B. Bis zur Umstellung darf jeder die LKW fahren. Deshalb zuerst die C-Fahrer eintragen, dann die LKW auf C stellen.
- Führerscheinklasse: Einheitsführer können sie nicht setzen; von ihnen angelegte Benutzer haben Klasse B. Prüfen, ob Führer das dürfen sollen. Admin-Korrekturen von Fahrten prüfen die Klasse des Fahrers nicht (bewusst, Korrektur bildet die Wirklichkeit ab). Weitere Klassen (C1, CE, Feuerwehrführerschein) sind nicht abgebildet.
- **WebSockets im Betrieb prüfen**: NiceGUI braucht eine WebSocket-Verbindung je offener Seite. Der NetBird Reverse Proxy unterstützt das laut Doku seit v0.65.2 (Beta). Bei der Abnahme testen (in der Anleitung ergänzt).
- Nicht getestet mit echten Daten aus `data/` (bewusst nicht angefasst). Das Schema ist unverändert, daher wird kein Problem erwartet.
- Ältere iOS-Safari-Versionen: native Datums- und Zeitauswahl nicht an echten Geräten geprüft, nur in Chromium.
- NetBird Reverse Proxy: Der Proxy sieht den Datenverkehr im Klartext. Ein Vertrag zur Auftragsverarbeitung ist nötig, oder NetBird wird selbst betrieben. Mit dem Datenschutzbeauftragten klären.
- Prüfen, ob die Annahme „ein Fahrzeug, eine Einheit“ passt (z. B. gemeinsam genutzte Fahrzeuge).
- Einheiten können nicht gelöscht werden, nur umbenannt.
- Vergisst ein neuer Benutzer sein Startpasswort, kann es nur ein Admin zurücksetzen. Prüfen, ob Führer das für Mitglieder ihrer Einheit dürfen sollen.
- Änderungen an Fahrzeug- und Benutzerdaten werden nicht protokolliert.
- **Erster Durchlauf im echten LXC** nach `deploy/ANLEITUNG.md` mit erfundenen Testdaten, Abnahme-Checkliste (Abschnitt 7) abarbeiten. Ungetestet sind die Unit als System-Dienst (Härtung in einem unprivilegierten LXC mit Nesting) und die NetBird-Einrichtung.
- Datenschutz: Abstimmung mit dem Datenschutzbeauftragten der Stadt, Löschfrist für Fahrten festlegen, Datenschutzhinweis für die Fahrer.
- Datensicherung einrichten: Proxmox-Backup-Job für den LXC anlegen (siehe `deploy/ANLEITUNG.md`, Abschnitt 6).
- Alte Datenbanken behalten die ungenutzten Spalten `start_photo`/`end_photo`. Das ist harmlos.
- Ideen: ODS-Export, Einsatznummer als Feld, Wartungs- und TÜV-Hinweise.

## Nächster Schritt
Neue Oberfläche am eigenen Handy durchklicken (lokal: `FB_COOKIE_SECURE=0 uv run uvicorn --factory fahrtenbuch.main:create_app --host 0.0.0.0`, dann `http://<notebook-ip>:8000`). Repository auf GitHub legen (privat, Deploy-Key), dann den LXC nach `deploy/ANLEITUNG.md` aufsetzen, Proxmox-Backup-Job anlegen, Einheiten und Zuordnungen anlegen und mit echten Fahrzeugen testen.
