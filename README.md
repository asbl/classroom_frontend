# classroom_frontend

Eigenständige FastAPI-Webanwendung mit Lehrkraft-Katalog, Aufträgen, Beitrittscodes,
Fortschrittsmatrix und einer mitgelieferten Rechenübung. Python ab 3.12. Apache-2.0.
Kein Zugriff auf fremde Lerndaten oder Unterrichtsbestände erforderlich.

## Lernstatistik

Frontend und Core gemeinsam aktualisieren. Beim Start legt die Migration die Runden- und
Feedbacktabellen an. Die Auftragsansicht zeigt die letzte Runde, zusätzlich die Auswertung
aller seit dem Update erfassten Runden, die Übungsmatrix und freiwilliges Feedback.
Nur die letzte Stimme je Teilnahme und Position zählt. Kommentare bleiben im Auftrag.
Die Auftragslöschung entfernt auch Runden und Bewertungen. Für maschinelle Auswertung
`TEACHER_API_TOKEN` setzen (ohne Token deaktiviert): `GET /lehrkraft/api/statistik`
mit Bearer-Token liefert nur Aggregate, keine Namen, Kommentare oder Freitexttitel.

## Lokaler Start mit zwei benachbarten Checkouts

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e /pfad/zu/classroom_core
python -m pip install -e '.[test]'
python -m pytest
```

Für eine neue, leere Installation unter Linux in derselben Shell:

```sh
umask 077
export OM_PRODUCT=classroom OM_BASE_URL=http://localhost:8000
export OM_DATA_DIR="$PWD/data/classroom"
export CODE_PEPPER_FILE="$PWD/secrets/code_pepper"
export PUBLISH_KEY_FILE="$PWD/secrets/publish_key"
export TEACHER_PASSWORD_HASH_FILE="$PWD/secrets/teacher_password_hash"
mkdir secrets && python -m classroom_frontend.bootstrap
python -m classroom_core.instances init "$PWD/initial"
mkdir data && mv -T initial/classroom "$OM_DATA_DIR"
python -m classroom_frontend.admin
python -m uvicorn classroom_frontend.main:create_app --factory --no-access-log
```

`bootstrap` erzeugt lokale Schlüssel und fragt nach einem eigenen Passwort für
das Code-Dashboard `/lehrkraft/`. `admin` legt einmalig den ersten Classroom-Admin
für `/classroom/login` an. Keine Standardkonten. Bei späteren Starts nur die
Umgebungsvariablen setzen und Uvicorn starten. Zur Anmeldung `localhost` verwenden
(Secure-Cookies), produktiv ausschließlich HTTPS. `/` ist der Schülerzugang,
`/classroom` der Katalog. Zum Test anmelden, Addition wählen, Auftrag erstellen,
im zweiten Browserfenster mit Code und Pseudonym beitreten und drei Aufgaben lösen.

Eigene Inhalte: `OM_WEBROOT` auf einen **rein öffentlichen** Ordner mit
`klasse-katalog/katalog.json` und `klasse-katalog/apps/` setzen, siehe `demo/`.
Nur vertrauenswürdige eigene Inhalte einsetzen: Übungen laufen im selben Origin.
Keine Datenbanken, Sicherungen oder Schlüssel dort ablegen. Nach neuen Ordnern neu starten.

Für einen Server beide Pakete aus geprüften Quellen installieren. Einen Worker
pro Instanz verwenden, Daten und Schlüssel dauerhaft getrennt sichern. Vor den
Dienst einen HTTPS-Proxy mit Anfragelimits und überschriebenem X-Real-IP schalten
und in der Instanz `OM_TRUST_PROXY=1` setzen — nur dann vertraut die App dem Header
für Rate-Limits (sonst zählt die direkte Peer-Adresse). Login und Beitritt sind
per Rate-Limit gebremst, Schreibzugriffe im Cookie-Bereich (/classroom) zusätzlich
per Origin-Check (CSRF) geschützt, Logout nur per POST. Keine Tokens oder Codes in Logs.
Nicht mit einer existierenden Datenbank neu initialisieren. Für Bestände nur eine
geprüfte Classroom-Instanz mit ihren bisherigen Schlüsseln einbinden.
