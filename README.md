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

## Meine Ansichten und Meine Kurse

Bei `OM_PRODUCT=classroom` erscheinen „Meine Ansichten“ und „Meine Kurse“ neben „Meine Aufträge“.
Admins vergeben unter „Freigaben verwalten“ je Benutzername und Materialsammlung oder Kurs ein Recht.
Die Rechte bauen aufeinander auf.

- **Lesen** erlaubt die Vorschau der aktiven Version und eigener vorhandener Ansichten.
- **Verwalten** erlaubt zusätzlich eigene Entwürfe, Umbenennen, Versionswahl,
  Wiederherstellen einer früheren Version und Löschen.
- **Veröffentlichen** erlaubt zusätzlich die anonyme Gliederung unter `/classroom/ansicht/<uuid>`
  beziehungsweise `/classroom/kurs/<uuid>`.

Admins können alle Bereiche verwenden. Die Verwaltung einer Ansicht bleibt ihrem Eigentümer vorbehalten.
Neue und aus Schema 8 übernommene Ansichten sind Entwürfe. Bisherige numerische Links verfallen.
Nach der Veröffentlichung werden Namens- und Versionswechsel direkt unter demselben Link sichtbar.
Zurückziehen sperrt den Link, ohne seine UUID zu löschen; Löschen entfernt die Ansicht und ihren Link.
Eine erneute Veröffentlichung verwendet dieselbe UUID und damit dieselbe Domainbindung wieder.
Erst Löschen und Neuanlegen erzeugt einen neuen Veröffentlichungslink.

Die Versionswahl gilt ausschließlich für die jeweilige Ansicht. Die öffentliche Gliederung enthält keine
Datei-Downloads, Lösungen, verborgenen Kapitel oder Paketinhalte. Kurseditor und Lerngruppen
sind nicht Teil dieses MVP.

### Zeitstrahl für Material

Die Detailseite einer Materialansicht zeigt den Zeitstrahl direkt. Über „Als Schüler ansehen“ öffnet die Lehrkraft auch private Entwürfe im Layout von Online-Material.
Die öffentliche Ansicht verwendet denselben Renderer. Die Stunden stehen nach Datum absteigend
und lassen sich ohne JavaScript aufklappen. Für Dokumente erscheinen die bisherigen Platzhalter
für fehlende Vorschaubilder. Persönliche Fortschritte, Lerncodes und Dateizugriffe bleiben außen vor.

Die CSS-Quelle liegt in `online-material/webroot/zeitstrahl.css`. Bei Änderungen mit benachbarten
Checkouts `python3 src/classroom_frontend/zeitstrahl_css.py` ausführen und das erzeugte Paket-Asset mit aufnehmen.
`python3 src/classroom_frontend/zeitstrahl_css.py --check` prüft die Übereinstimmung. Zur Laufzeit genügt das
Frontend-Paket ohne Verbindung zur Material-Domain.

## Lokaler Start mit zwei benachbarten Checkouts

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e /pfad/zu/classroom_core
python -m pip install -e '.[test]'
python -m pytest
```

Der optionale Integrationstest startet beide Referenzdienste auf lokalen
Loopback-Ports mit Testdaten. Er prüft Installation, Status, Raumstart als
Lehrkraft, einmalige Ticketnutzung und Entfernung. Ohne die beiden Verzeichnisse
überspringt pytest diesen Test. Die Pfade müssen auf vertrauenswürdige lokale
Quellordner mit `app.py` bzw. `server.py` zeigen.

```sh
DUNGEONMASTER_DIR=/pfad/zu/dungeonmaster \
LIVESPIELE_DIR=/pfad/zu/spiele-fernsteuerung \
python -m pytest tests/test_plugins_page.py -k beide_referenzdienste
```

## Live-Spiele

Für den Marketplace den Spiele-Dienst mit eigenem `FERN_PLUGIN_TOKEN` und
`FERN_PLUGIN_BASE_URL` (öffentliche HTTPS-Adresse einschließlich Basispfad)
betreiben. Als Admin das Manifest unter
`<Basis-URL>/.well-known/classroom-plugin.json` mit diesem Token installieren.
Das Formular unter `/classroom/spiele` übergibt dann Spiel, Raum, Gruppenanzahl
und Kandidatenmodus an das Plugin `lernspiele`. Erst die erfolgreiche Reservierung
liefert das einmalige Ticket. Bei einem Fehler erfolgt kein zweiter Startversuch
über den alten Broker. Ohne installiertes Launch-Plugin bleibt der bisherige
Broker verfügbar, wenn seine drei Einstellungen gesetzt sind.

## Neue Installation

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

## Rückmeldungen

`/classroom/rueckmeldungen` sammelt, wo es Probleme gibt und wohin die Arbeit fließt.

- **Lernende** tippen nach einer Übungsrunde auf „Passt“, „Zu schwer“, „Erklärung unklar“ oder
  „Technik kaputt“. Ein Kommentar ist freiwillig.
- **Lehrkräfte** nutzen „Problem melden“ im Seitenkopf. Die aktuelle Seite wird als Bezug übernommen.
  Antworten erscheinen bei den eigenen Meldungen.
- **Eltern** beantworten über einen befristeten Link drei Fragen ohne Konto. Jede Lehrkraft erzeugt und
  widerruft ihre Links selbst. Vor dem ersten Einsatz mit der Schule abstimmen.
- **Administration** sieht zusätzlich Prüfanlässe aus Bewertungen und Fehlerquoten, vergibt Status, Bereich
  und Aufwand und kann eine Antwort als „Verbessert“ auf Material- und Elternseite zeigen.

Ein Prüfanlass erscheint ab 15 Aufgaben mit 20 % Fehlern, ab drei Stimmen mit einem Drittel „nicht hilfreich“
oder bei jeder Technikmeldung. Die Schwellen stehen in `classroom_core/rueckmeldungen.py`.
Core und Frontend gemeinsam aktualisieren und vorher die Datenbank sichern. Die Tabellen kommen ohne neue
Schema-Nummer hinzu.
