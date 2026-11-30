# Status: Fahrtenbuch
Zuletzt aktualisiert: 30.11.2026

## Stand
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
- 50 Tests grün, ruff ohne Befund. Die Migration wurde an einer Kopie der lokalen `data/`-Datenbank geprüft: Daten bleiben erhalten.

## Entscheidungen
- 30.11.2026: Anmeldung mit Benutzername und Passwort, je Fahrer ein eigenes Konto.
- 30.11.2026: FastAPI, SQLite ohne ORM, serverseitiges HTML.
- 30.11.2026: Foto-Upload entfernt (auf Wunsch von Swen).
- 30.11.2026: Einheiten. Ein Fahrzeug gehört zu genau einer Einheit (Annahme), Admins sehen alles.
- 30.11.2026: Einheitsführer ist eine Rolle je Einheit.
  - Freischalten bestehender Benutzer per Benutzername statt Auswahlliste: Datensparsamkeit, Führer sehen keine Namensliste der ganzen Wehr.
  - Führer dürfen keine Passwörter fremder Benutzer setzen (Schutz vor Kontoübernahme).
- 30.11.2026: Mitglieder sehen nur die letzte Fahrt je Fahrzeug. Die Übersicht ist für Führer (geführte Einheiten) und Admins. In Einheiten, in denen ein Führer nur Mitglied ist, gilt für ihn die Mitgliederregel.
- Fahrten werden nicht gelöscht. Korrekturen werden in `trip_changes` protokolliert.

## Offene Punkte
- Prüfen, ob die Annahme „ein Fahrzeug, eine Einheit“ passt (z. B. gemeinsam genutzte Fahrzeuge).
- Einheiten können nicht gelöscht werden, nur umbenannt.
- Vergisst ein neuer Benutzer sein Startpasswort, kann es nur ein Admin zurücksetzen. Prüfen, ob Führer das für Mitglieder ihrer Einheit dürfen sollen.
- Änderungen an Fahrzeug- und Benutzerdaten werden nicht protokolliert.
- **Deployment ungeprüft**: Dockerfile, Compose und Caddy sind nicht getestet, weil Docker fehlt. Das Hosting ist noch offen.
- Datenschutz: Abstimmung mit dem Datenschutzbeauftragten der Stadt, Löschfrist für Fahrten festlegen, Datenschutzhinweis für die Fahrer.
- Datensicherung einrichten.
- Alte Datenbanken behalten die ungenutzten Spalten `start_photo`/`end_photo`. Das ist harmlos.
- Ideen: ODS-Export, Einsatznummer als Feld, Wartungs- und TÜV-Hinweise.

## Nächster Schritt
Einheiten und Zuordnungen anlegen und mit echten Fahrzeugen testen. Danach über das Hosting entscheiden.
