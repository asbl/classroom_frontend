# classroom_frontend

Eigenständige FastAPI-Webanwendung mit Lehrkraft-Katalog, Aufträgen, Beitrittscodes,
Fortschrittsmatrix und einer mitgelieferten Rechenübung. Python ab 3.12. Apache-2.0.
Kein Zugriff auf fremde Lerndaten oder Unterrichtsbestände erforderlich.

## Unterricht mit Classroom

Schüler öffnen `/classroom.html` oder scannen den QR-Code und wählen bei offenen Aufträgen ein Kürzel.
Bei erneutem Beitritt mit demselben Code und Kürzel erscheint der bisherige Fortschritt.
Bei Gruppenaufträgen weist der persönliche Code das Kürzel zu. Moodle bleibt ein eigener Zugangsweg.
Ungesendete Ergebnisse bleiben bei verfügbarem Sitzungsspeicher im aktuellen Tab.
Bei Verbindungsproblemen den Tab offen lassen und die Übertragung erneut versuchen.

`/classroom` öffnet den Katalog. Seine Suche findet auch Folien, Dokumente und eigene Kurse.
Bei Arbeitsblättern mit veröffentlichter Quelle (`quelle`) und Renderpaket (`renderpaket`) legt
„Kopie bearbeiten“ eine private Fassung an. Der Editor kommt aus dem Paket `material-editor` der
Materialwerkstatt, mit denselben Shortcuts und Tastenkürzeln. Vorschau, Druck und PDF verwenden
den separaten `material-renderer`-Dienst und damit dieselbe Engine wie die Materialwerkstatt;
Bausteine wie `[Modell …]`, Formeln, Tabellen und eingebettete Bilder werden gerendert. Classroom
selbst führt dabei keinen QMD- oder Paketcode aus. Die eigenen Kopien stehen im Zahnrad-Menü unter
„Meine Arbeitsblätter“. Für den Dienst sind `OM_RENDERER_URL` und `OM_RENDERER_TOKEN` beziehungsweise
`OM_RENDERER_TOKEN_FILE` zu setzen; ältere Kopien ohne Renderpaket bleiben als QMD lesbar, benötigen
für die Online-Ausgabe aber eine neue Kopie nach der nächsten Klassenveröffentlichung.
Die „Übersicht“ mit den eigenen Aufträgen steht für angemeldete Lehrkräfte in der Titelleiste. Ein optionales Klassenkürzel
steht als sichtbarer Zusatz im Titel, etwa `[6a] Brüche`. Damit kann die Lehrkraft ihre
Aufträge filtern. Der Titelzusatz allein beschränkt den Zugang nicht.
Favoriten werden je Lehrkraft serverseitig gespeichert. Ältere Browserfavoriten bleiben
lokal und werden nicht automatisch übernommen. Bei Material und Kursen erscheinen zuletzt
geöffnete Ansichten zuerst. Die Suche auf der Übersicht findet Übungen, eigene Ansichten,
Gruppennamen, Stunden und Aufträge. Die Zeitangabe einer Übung erscheint ab
drei Messwerten und zeigt den Median der letzten Runden je Teilnahme und Position
aus eigenen Aufträgen. Beim Duplizieren werden Übungen im aktuellen Katalog geprüft.
Die Kopie erhält beim Anlegen einen eigenen Code und startet ohne bisherige Teilnahmen.

Für den QR-Code muss `OM_BASE_URL` auf die für die Klasse erreichbare Classroom-Adresse
zeigen. Nach Anlegen oder Erneuern den Code sichern oder die Präsentation offen lassen.
Der Server speichert nur den Hash. Der QR-Code übernimmt den Code über das URL-Fragment.
Die Präsentation fragt ausschließlich die Zahl der Beitritte ab. Bei reinem Moodle-Zugang
wird kein QR-Code angeboten.

In der Auftragsansicht werden Live-Matrix und Fehlerliste alle zehn Sekunden aktualisiert.
Die Auswertung zeigt den Stand beim Laden. In der Verwaltung lassen sich Ergebnisse
exportieren, Aufträge kopieren, Codes erneuern und Aufträge löschen.

## Lerngruppen und persönliche Codes

Core und Frontend gemeinsam aktualisieren. Vor dem ersten Start die Classroom-Datenbank
sichern. Der neue Core migriert auf Schema 15. Ältere Core-Versionen können diese
Datenbank nicht öffnen.

1. Unter `/classroom/gruppen` eine eigene Lerngruppe anlegen. Kürzel ohne Klarnamen
   zeilenweise eintragen oder zunächst die Kursraum-Teilnehmer importieren.
2. Persönliche Codes einzeln ausgeben. Die Karten sind nur bei der Erstellung zu sehen.
   Bei Verlust den Code erneuern. Sperren und Erneuern entwerten bisherige Gruppensitzungen.
3. Material und Kurse zuordnen. Beim Erstellen eines Auftrags die Lerngruppe ausdrücklich
   wählen oder „Neuer Gruppenauftrag“ in der Gruppe nutzen. Der gemeinsame QR-Code
   enthält den Auftragscode. Jedes Mitglied gibt zusätzlich seinen persönlichen Code ein.
4. Die Live-Matrix zeigt auch Mitglieder ohne Beitritt. Die Auftragsfrist löscht nur
   den jeweiligen Auftrag. Gruppen, Mitglieder und importierte Ergebnisse bleiben bis
   zur gezielten Löschung erhalten. Das Löschen eines Mitglieds entfernt seine Daten
   in den Gruppenaufträgen und seine Importe. Das Lösen der Kurszuordnung oder Löschen
   der Ansicht entfernt die zugehörigen Importe. Vor dem Löschen einer Gruppe alle
   gebundenen Aufträge löschen oder deren automatische Löschung abwarten.

## Unterricht planen und wiederverwenden

Unter „Lerngruppen“ die Klasse öffnen. Das Cockpit zeigt offene Zuweisungen,
Abgaben, zuletzt vergebene Aufträge und geplante Stunden. Ein Klick auf das Kürzel
öffnet den individuellen Stand mit den Übungsrunden der letzten sechs Wochen und häufigen Fehlern. Die Vorschau zeigt dieselbe Auswahl wie der persönliche
Schülerbereich und bietet keine Abgabe oder Übungsstarts im Namen des Mitglieds.
H5P-Zahlen zählen nur passende importierte Ergebnisse. Ein fehlender Stand sagt nichts
darüber aus, ob eine Aufgabe bearbeitet wurde. Der Übungsstatus ist selbst änderbar.

1. Materialansichten und Kurse einzeln oder gesammelt zuordnen. Öffentliche Ansichten
   erscheinen auf der Schülerstartseite. Geschützte Inhalte behalten ihre eigenen Zugänge.
2. Im Katalog oder direkt aus einer passenden Unterrichtseinheit eine Gruppe auswählen.
   Für unterschiedliche Schwierigkeitsgrade jeweils passende Übungen auswählen und einen
   eigenen Auftrag anlegen. Unter „Teilgruppe auswählen“ die gewünschten Kürzel markieren.
   Ohne Auswahl gilt der Auftrag auch für künftig hinzukommende Mitglieder.
   Basis, Standard und Erweiterung sind private Kennzeichnungen für die Lehrkraft.
   Sie verändern die Übungen nicht. Die Frist kennzeichnet verspätete Arbeit.
   Erst das automatische Löschdatum beendet den Zugang.
3. „Stunde planen“ öffnet bis zu acht Phasen mit Titel, Dauer und wahlweise Material,
   Kurs, Auftrag oder Link zu Live-Spielen. Die Spielrunde startet die Lehrkraft separat.
   Nur die Lehrkraft sieht die Notizen. Titel sind für die Gruppe bzw. Vertretung bestimmt.
   Nach der Freigabe erscheint der Ablauf am ausgewählten Unterrichtstag.
   Bearbeiten speichert die Stunde wieder als Entwurf. Die Freigabe einer Stunde allein
   gibt keine privaten Ansichten oder Aufträge frei.
4. Über das Browsermenü den Stunden- oder Wochenplan drucken. Der Wochenplan enthält
   auch Entwürfe und ist für die Lehrkraft bestimmt. Der optionale Vertretungslink ist
   24 Stunden gültig. Wer ihn besitzt, sieht Zeiten, Phasentitel und öffentliche Links.
   Er lässt sich sofort sperren. Keine vertraulichen Angaben in die Titel schreiben.
5. Einzelne Stunden für einen anderen Tag oder gesammelt für eine andere Klasse kopieren.
   Das Ergebnis sind Entwürfe. Die Sammelkopie behält die Termine zur Nachbearbeitung.
   Gruppenfremde Aufträge und fehlende Quellen werden zu Textphasen. Teilnehmer, Abgaben
   und Lernstände werden nicht übertragen. Archivierte Stunden können als Entwurf
   wiederhergestellt werden. Beim Archivieren einer Gruppe werden die Gruppenzugänge
   gesperrt und Vertretungslinks widerrufen. Aufbewahrungsfristen laufen weiter.

## Persönlicher Zugang und Rückmeldungen

Über „Mein Unterricht“ auf der Startseite oder direkt unter `/classroom/mein` melden
sich Gruppenmitglieder mit ihrem persönlichen Code an. Dieser gilt bis zum Sperren
oder Erneuern. Die Sitzung läuft höchstens acht Stunden. Auf geteilten Geräten im
Portal abmelden. „Auftrag verlassen“ beendet nur die einzelne Übungsansicht.
Das Abmelden entwertet auch die aus dieser Portalsitzung gestarteten Aufträge.

Jeder Gruppenauftrag erscheint dort für alle zugewiesenen Mitglieder, auch ohne
Auftragscode. Eine gesonderte Freigabe gibt es nicht. Wer einen Auftrag nicht mehr
sehen soll, wird über die Teilgruppe ausgenommen oder der Auftrag wird gelöscht.
Ältere, nicht freigegebene Gruppenaufträge gibt der Start der Anwendung frei.

### Text und Dateien abgeben

Im Katalog oder in der Material- bzw. Kursansicht die Lerngruppe wählen und
den Abgabeauftrag eintragen. Mit „Datei als
Antwort erlauben“ können die zugewiesenen Mitglieder Text, eine Datei oder beides
zusammen verbindlich abgeben. Bestehende Textaufgaben bleiben reine Textaufgaben.
Unter „Abgaben & Feedback“ kann die Lehrkraft die Anlage herunterladen und
individuell antworten. Die persönliche Schülerseite bietet den Download der
eigenen Abgabe, solange der Auftrag gültig ist.

- Maximal **5 MiB** pro Abgabe, eine Datei, zusätzlich bis zu 6000 Zeichen Text.
- Zulässig sind PDF, PNG, JPG/JPEG sowie UTF-8-Dateien mit den Endungen TXT, MD,
  CSV, PY, JAVA, JS, HTML, CSS und JSON. Dateinamen mit einem Buchstaben, einer
  Ziffer, Minus oder Unterstrich beginnen. Keine Pfade oder personenbezogenen
  Angaben in Namen, Inhalten und Metadaten verwenden.
- Classroom prüft Größe, Dateinamen und je nach Format Textkodierung oder
  Dateikennung. Danach prüft ClamAV die Datei vor dem Speichern. Auch nach
  einer Freigabe fremde Dateien mit Vorsicht öffnen.
  Der Browser bekommt einen Download ohne Inline-Vorschau. Quellcode, CSV und
  JSON erhalten beim Download zusätzlich die Endung `.txt`.
- Die Anlage liegt in der Classroom-Datenbank. Abgabe, Datei und Rückmeldung
  werden mit Auftrag oder Mitglied gelöscht. Archivierung und Zurückziehen
  einer Freigabe lassen die Daten bestehen. Speicherplatz und Sicherungen
  entsprechend dimensionieren.
- Ein vorgeschalteter Proxy muss den Upload einschließlich Formulardaten zulassen,
  etwa mit `client_max_body_size 6m` für `/classroom/mein/abgabe/` bei nginx.
  Auch bei größeren Proxygrenzen bleibt das Dateilimit der Anwendung bestehen.

#### Virenprüfung einrichten

Für Dateiantworten muss ein ClamAV-Dienst mit regelmäßig über FreshClam
aktualisierten Signaturen erreichbar sein. Standard ist der Unix-Socket
`/run/clamav/clamd.ctl`. Einen anderen Pfad über `OM_CLAMD_SOCKET` setzen und
dem Anwendungsprozess Zugriff geben. Alternativ hat `OM_CLAMD_HOST` Vorrang
und verwendet TCP-Port 3310. Nur in einem vertrauenswürdigen privaten Netz
verwenden, da clamd die Verbindung weder verschlüsselt noch authentifiziert.
`StreamMaxLength` und `MaxFileSize` oberhalb von 5 MiB konfigurieren und
`AlertExceedsMax yes` für überschrittene Scanlimits aktivieren.

Classroom überträgt den Dateiinhalt ohne Dateinamen per INSTREAM. Pro
Anwendungsprozess laufen höchstens vier Prüfungen gleichzeitig. Nach 20 Sekunden
einschließlich Wartezeit, bei Dienstfehlern oder bei einem Fund wird die gesamte
Abgabe einschließlich Begleittext verworfen. Die Aufgabe bleibt offen.
Eine erneute Abgabe oder eine reine Textantwort ist möglich. Bereits vorhandene
Dateien werden nicht nachträglich geprüft.

## H5P-Lernstände aus einer Sicherung übernehmen

Voraussetzung ist das installierte Paket `classroom-kursplanung`. Die Administration verwendet eine freigegebene, konsistente SQLite-Sicherung des
Kursraums und die Umgebung der Classroom-Instanz. Zuerst eine eigene Kursansicht
mit Verwaltungsrecht mit der Zielgruppe verbinden. Gruppen-, Ansichts- und Mitglieds-IDs
stehen in der Gruppenansicht. Die Quellgruppe in der Sicherung und die Zuordnung zur
Lehrkraft vorab prüfen. Dieselbe Quellkennung für alle Sicherungen einer Instanz verwenden.

```sh
python -m classroom_kursplanung.kursraum_import \
  --datenbank /pfad/zur/kursraum-kopie.sqlite3 --quelle kursraum-schule \
  --quellgruppe 7 --lehrkraft beispiel --gruppe 3 --ansicht 12
```

Der Standard ist ein **Probelauf** auf einer Arbeitsspeicherkopie des Ziels. Die Quelle
wird immer schreibgeschützt geöffnet. Die Ausgabe zählt neue Teilnehmer, übernommene,
unveränderte, ältere und unpassende Ergebnisse. Nur nach Prüfung und Sicherung des Ziels
denselben Aufruf mit `--uebernehmen` ausführen. Fehler rollen den Import zurück.

Neue aktive Teilnehmer erhalten noch keinen persönlichen Classroom-Code. Bei vorhandenen
Mitgliedern eine JSON-Datei mit Quell-ID und Zielmitglieds-ID übergeben, beispielsweise
`--zuordnung ids.json` mit `{"42": 17}`. Gleiche Kürzel allein genügen nicht. Widersprüche
brechen den Import ab. Erstcodes in der Gruppe ausgeben. Gesperrte Personen bleiben gesperrt.

Nur sichtbare, veröffentlichte H5P-Aktivitäten mit übereinstimmender Kurskennung,
Aktivitäts-ID und Paket-Prüfsumme liefern Ergebnisse. Übernommen werden Lösungsstatus,
Abschluss, Punkte, Maximalpunkte, Versuche und Zeitstempel. Antworten, Entwürfe,
Player-Zustände, Zugangscodes und Sitzungen bleiben im Kursraum. Ein erneuter Import
aktualisiert neuere Stände. Fehlende Einträge werden nicht gelöscht. Gelöschte Mitglieder
können beim erneuten Import aus einer alten Sicherung wieder angelegt werden.

## Automatischer Kursraum-Abgleich

Nach dem ersten bestätigten Import steht die Import-ID in der Lerngruppe unter
„H5P-Lernstände“. Die Administration gibt pro Quellkennung die lesbare SQLite-Datei
und die gewünschten **Import-IDs** frei. Das sind weder Quellgruppen- noch
Ansichts-IDs. Beispiel für die Umgebung des Classroom-Dienstes:

```sh
export OM_H5P_SYNC='{"kursraum-schule":{"datenbank":"/srv/freigaben/kursraum.sqlite3","importe":[1,4]}}'
export OM_H5P_SYNC_SEKUNDEN=300
```

Die Datei muss im Dateisystem des Dienstes verfügbar sein. Für getrennte Systeme
eine regelmäßig aktualisierte, konsistente SQLite-Sicherung atomar bereitstellen.
Eine statische Kopie liefert nur ihren gespeicherten Stand. Beim direkten Zugriff
auf eine lokale SQLite-Datenbank im WAL-Modus müssen auch die zugehörigen
WAL- und SHM-Dateien zugänglich sein. Keine laufende Datenbank einzeln kopieren.
Classroom öffnet die Quelle ausschließlich lesend. Der Abgleich überträgt Daten
nur vom Kursraum nach Classroom.

Nach dem Neustart prüft der Dienst fällige Importe und wiederholt den Abgleich
standardmäßig alle fünf Minuten. Das Intervall lässt sich zwischen 30 und 86400
Sekunden wählen. Mehrere Worker teilen die Laufreservierung über die Datenbank.
Ohne `OM_H5P_SYNC` bleibt der automatische Abgleich aus. Nach Änderungen den
Dienst neu starten. Ungültige Konfiguration deaktiviert die Automatik und erzeugt
einen Logeintrag.

Nur bereits zugeordnete, aktive Quellpersonen werden berücksichtigt. Neue oder
in Classroom entfernte Personen werden übersprungen. Neue Mitglieder über
einen geprüften manuellen Import zuordnen. Archivierte Gruppen werden ausgesetzt.
Das Lösen der Kurszuordnung entfernt Import und Abgleichstatus. Für eine neue
Zuordnung die neue Import-ID ausdrücklich freigeben. Ältere Stände überschreiben
keine neueren. Bei widersprüchlichen Zeitstempeln, ersetzten Gruppen oder
fehlenden Rechten bleibt der letzte erfolgreiche Stand erhalten. Den letzten
Versuch, Fehler und übersprungene Einträge zeigt die Gruppenansicht in UTC.
Nach einem Fehler versucht es der Dienst im nächsten Intervall erneut.

## Lernstatistik

Frontend und Core gemeinsam aktualisieren. Beim Start legt die Migration die Runden- und
Feedbacktabellen an. Die Auftragsansicht zeigt die letzte Runde, zusätzlich die Auswertung
aller seit dem Update erfassten Runden, die Übungsmatrix und freiwilliges Feedback.
Nur die letzte Stimme je Teilnahme und Position zählt. Kommentare bleiben im Auftrag.
Die Auftragslöschung entfernt auch Runden und Bewertungen. Für maschinelle Auswertung
`TEACHER_API_TOKEN` setzen (ohne Token deaktiviert): `GET /lehrkraft/api/statistik`
mit Bearer-Token liefert nur Aggregate, keine Namen, Kommentare oder Freitexttitel.

## Material und Kurse im Unterricht

Die Übersicht zeigt eigene Materialansichten und Kurse mit aktuellem Leserecht.
Unter „Lerngruppen“ können Lehrkräfte ihre Materialansichten und Kurse serverseitig
zuordnen. Der Filter der Übersicht gilt im aktuellen Tab und umfasst auch gleichlautende
Titelzusätze. Frühere lokale Zuordnungen werden nicht automatisch übernommen.
Materialcodes, Kursraum-Konten und Freigaben bleiben getrennt.

„Unterrichten“ öffnet bei Material den durchsuchbaren Zeitstrahl und bei Kursen die Kapitel.
Die erste Stunde ist aufgeklappt. Der Haken neben der Aufgabennummer wählt alle
zuweisbaren Stufen dieser Nummer. Für einzelne Varianten die Nummer aufklappen.
Die Schülervorschau zeigt die gespeicherte Ansicht ohne Downloads. Beim Wechsel
bleiben geöffnete Stunden, Nummern und die bisherige Auftragsauswahl erhalten.
Die Suche filtert nur die Planung.
Markierte Übungen lassen sich direkt als Auftrag vergeben. Die Auswahl berücksichtigt
die gespeicherten Materialfilter und die aktuell verfügbare Version. Bestehende Aufträge
mit derselben Klasse, Stundenkennung und demselben Set sind mit ihrer Auswertung verlinkt.
Bei einem direkt hier angelegten Auftrag führt ein Link zur ursprünglichen Ansicht zurück,
solange die Lehrkraft Leserechte hat. Für Folien und Lesefassungen gelten die Links aus
dem aktiven Klassenkatalog. Dateien und Lösungen werden nicht in einen Auftrag kopiert.

Kursaktivitäten benötigen für die direkte Übernahme eine eindeutige Referenz auf eine
verfügbare Classroom-Lernapp. Bei mehreren passenden Einsätzen, H5P oder einer älteren
Version lässt sich ein Begleitauftrag im Katalog zusammenstellen. Dabei wird der Titel
des Kapitels übernommen. Für den direkten Wechsel zur externen Kursdurchführung
`OM_KURSRAUM_URL` auf die HTTPS-Basisadresse des eigenen Kursraums setzen.
Die Lehrkraft öffnet dort `/course/<Kurskennung>`. Die H5P-Aufgaben laufen weiterhin im Kursraum.
Die Lehrkraft kann importierte Ergebnisse in der zugeordneten Lerngruppe einsehen.

Im Materialeditor sind eine Suche und Sammeländerungen für Treffer verfügbar.
„Entwurf in diesem Tab sichern“ speichert Filter und Einzelauswahl im Sitzungsspeicher
für diese Ansicht, Revision und Inhaltsversion. „Auswahl speichern“ übernimmt die
Einstellungen in die Ansicht, bei veröffentlichten Ansichten mit sofortiger Wirkung.
Der Versionsvergleich zeigt die sichtbaren Titel und ihre Zuordnung, keine Dateidifferenzen.
Veröffentlichte Ansichten bieten einen Link und einen QR-Code auf Basis von `OM_BASE_URL`.

### Freigaben

Bei `OM_PRODUCT=classroom` erscheinen „Material“ und „Meine Kurse“ neben „Meine Aufträge“.
Admins vergeben unter „Freigaben verwalten“ je Benutzername und Materialsammlung oder Kurs ein Recht.
Bei Kursen heißt der Bereich „Freigaben für Lehrkräfte“ und bietet die veröffentlichten Kurse zur Auswahl an.
Die Rechte bauen aufeinander auf.

„Meine Kurse“ zeigt eigene Kurse mit Lerngruppen und Bearbeitungsstand laufender Aufträge, zuletzt geöffnete zuerst.
Darunter stehen weitere freigegebene Kurse zum Anlegen. Namen und Kapitelzahl stammen aus der veröffentlichten Kursfassung.

- **Lesen** erlaubt die Gliederungsvorschau der aktiven Version und eigener vorhandener Ansichten.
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
Datei-Downloads, Lösungen, verborgenen Kapitel oder Paketinhalte. Bei eingeschaltetem
Lernzugang können berechtigte Schüler im Materialzeitstrahl mit Klassen- oder Einzelcode
zusätzlich die für sie freigegebenen PDFs und Übungen öffnen.

### Zeitstrahl für Material

Über „Als Schüler ansehen“ öffnet die Lehrkraft auch private Entwürfe im Layout von Online-Material.
Die öffentliche Ansicht verwendet denselben Renderer. Die Stunden stehen nach Datum absteigend
und lassen sich ohne JavaScript aufklappen. Für Dokumente erscheinen die bisherigen Platzhalter
für fehlende Vorschaubilder. Persönliche Fortschritte, Lerncodes und Dateizugriffe bleiben außen vor.

Die CSS-Quelle liegt in `online-material/webroot/zeitstrahl.css`. Bei Änderungen mit benachbarten
Checkouts `python3 src/classroom_frontend/zeitstrahl_css.py` ausführen und das erzeugte Paket-Asset mit aufnehmen.
`python3 src/classroom_frontend/zeitstrahl_css.py --check` prüft die Übereinstimmung. Zur Laufzeit genügt das
Frontend-Paket ohne Verbindung zur Material-Domain.

## Plugins

In-Process-Plugins und entfernte Dienste nutzen verschiedene Schnittstellen:
`src/classroom_frontend/erweiterungen.py` lädt Python-Pakete über die Entry-Point-Gruppe
`classroom.plugins`; der Marketplace bindet entfernte Dienste über `classroom.plugin/1` ein.
Aktive und installierte Pakete zeigt `/classroom/plugins`.

| Plugin | Paket beziehungsweise Repository | Inhalt |
| --- | --- | --- |
| `kursplanung` | `classroom-kursplanung` | Kursansichten, Kursdashboard, Abgleich mit dem Kursraum |
| `lernstand` | `classroom-lernstand5` | Erhebungen, Fördergruppen, Förderberichte, Lernstand-Build |
| `live-spiele` | `classroom-live-spiele` | Beitrittsseite und Raumstart |
| `lernspiele` (entfernt) | `spiele-fernsteuerung` | Spiel-Dienst über den Marketplace, zusätzlich Legacy-Broker |
| `dungeonmaster` (entfernt) | `dungeonmaster` | Dienst und Adapterpaket `dungeonmaster-classroom` |
| `kurse` | `h5p-courses` | H5P-Aufgaben im Classroom, erscheint mit unter „Meine Kurse“ |

Die Seite zeigt Herkunft und Repository aus den Paketmetadaten. Die drei Standard-Plugins
`kursplanung`, `lernstand` und `live-spiele` sind nach der Installation ihrer Pakete ohne
weitere Angabe aktiv; ohne Paket erscheint der Eintrag als nicht installiert. `OM_PLUGINS`
ist kommagetrennt, nennt zusätzliche Pakete und schaltet Standard-Plugins mit einem Minus ab:
`OM_PLUGINS=kurse,-live-spiele`. Unbekannte oder nicht installierte Namen verhindern den Start.
Ein abgeschaltetes Plugin hat keine Routen, Menüpunkte und Hintergrunddienste. Seine Daten
bleiben gespeichert und die Löschfristen im Core gelten weiter.

Der Kern importiert keine fachlichen Plugin-Module. `tests/test_erweiterungen.py` prüft diese
Grenze; die fachlichen Routen und Assets testen die jeweiligen Paket-Repositories.

## Lokaler Start mit zwei benachbarten Checkouts

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e /pfad/zu/classroom_core
python -m pip install -e '.[test]' \
  /pfad/zu/classroom-kursplanung /pfad/zu/classroom-lernstand5 \
  /pfad/zu/classroom-live-spiele /pfad/zu/dungeonmaster
python -m pytest
```

Der optionale Integrationstest startet beide Referenzdienste auf lokalen
Loopback-Ports mit Testdaten. Er prüft Installation, Status, Raumstart als
Lehrkraft, einmalige Ticketnutzung und Entfernung. Ohne die beiden Verzeichnisse
überspringt pytest diesen Test. Die Pfade müssen auf vertrauenswürdige lokale
Quellordner mit `app.py` bzw. `server.py` zeigen.

```sh
DUNGEONMASTER_DIR=/pfad/zu/dungeonmaster \
LIVESPIELE_DIR=/pfad/zu/spiele-fernsteuerung/mathematik/klasse-05/spiele-fernsteuerung \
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

## Diagnose & Förderung

Die Förderhefte-App liegt im Paket [`classroom-lernstand5`](https://github.com/asbl/classroom-lernstand5)
unter `lernstand-app/` und erscheint unter `/classroom/lernstand/`, sobald unter
`OM_LERNSTAND_APP` (Vorgabe `/app/lernstand`) ihr Build liegt.
`OM_LERNSTAND_MATERIAL` zeigt auf den Ordner mit dem Fördermaterial, schreibgeschützt und außerhalb
des öffentlichen Webroots. Classroom berechnet daraus Katalog und Gesamtdownload; geänderte Blätter
gelten ohne Neubau. Alle aktiven Lehrkräfte und Bereichskonten mit `lernstand` sehen diesen Bestand
einschließlich Lösungen.

Excel-Auswertung, Briefe und Förderhefte entstehen im Browser. Namen sind freiwillig und werden
weder übertragen noch gespeichert. Aus einer Lerngruppe führt **Förderhefte und Elternbriefe
erstellen** mit den gespeicherten Ergebnissen in die App.

### Bereichskonten

Admins legen unter **Lehrer-Zugänge → Bereichskonten** ein Konto an, das nur
die angekreuzten Bereiche öffnet (derzeit `lernstand`), etwa als gemeinsamen
Zugang eines Kollegiums. Es hat keine Lehrkraftrechte, keine Lerngruppen und
kann sein Passwort nicht selbst ändern; erneutes Speichern durch Admins setzt
ein neues Passwort und beendet offene Anmeldungen. Bereichskonten und ihre
Sitzungen liegen in eigenen Tabellen mit eigenem Cookie. Ein Plugin registriert seinen
Bereich in `bereichskonten.BEREICHE` und sichert seine Routen mit `verlangen` ab.

Die App verarbeitet Excel und erstellt Briefe und Förderhefte weiter im Browser.
Classroom speichert dabei keine Ergebnisse. Vor dem Verlassen der Seite die
gewünschten Dateien herunterladen. Auf gemeinsam genutzten Geräten anschließend
die App zurücksetzen, den Tab schließen und persönliche Downloads entfernen.

#### Fertigen Build vor dem Einsatz prüfen

Für den optionalen Abnahmetest eine lokale Kopie des vertrauenswürdigen Builds,
Playwright für Python, Chromium und `pdftotext` bereitstellen. Im Repository
`classroom-lernstand5` mit installierten Testabhängigkeiten ausführen

```sh
TEST_LERNSTAND_BUILD=$PWD/lernstand-app/dist python -m pytest -q tests/test_lernstand_build.py
```

Der Test verwendet eine temporäre Classroom-Instanz. Er prüft den Zugriff auf
das Komplettarchiv und erfundene Arbeitsblätter, füllt die vom Build erzeugte
Excel-Vorlage mit zwei erfundenen Einträgen aus und kontrolliert die Briefe
und Förderhefte auf Zuordnung, Punktwerte und Umfang. Danach prüft er das
Zurücksetzen der Ansicht. Ohne gesetzten Pfad überspringt pytest diesen Test.

### Ergebnisse in der Lerngruppe

Unter **Lerngruppen → Gruppe öffnen → Lernstand 5 Mathematik** können Lehrkräfte
auch ohne den optionalen Build Ergebnisse erfassen. Dafür den passenden Core sowie
die Pakete `classroom-frontend` und `classroom-lernstand5` gemeinsam installieren. Vor dem ersten Start die Datenbank sichern.

Der **Überblick** zeigt pro Bereich den letzten Test jedes Mitglieds. Ein Feld
steht für ein Kind. Die Reihenfolge ist je Balken unterschiedlich. Für die
Zuordnung **Kürzel anzeigen** wählen. Die Empfehlung nennt den Bereich mit
den meisten Kindern unterhalb der Schwelle. Bei Gleichstand erscheint der
erste dieser Bereiche. Für die drei Rechenarten zählen weniger als 3 von 4
Punkten, für Operationsverständnis 1a und 1b und für Zahlverständnis Stufe 1.
Kinder ohne Test bleiben außerhalb der Bezugszahl.

**Nächste Schritte** im Überblick bündelt die offenen Aufgaben. Die Listen
erscheinen, sobald mindestens ein Eintrag vorliegt.

- **Förderbedarf ohne Auftrag** zählt Kinder. Die Liste nennt pro Kind alle
  Bereiche des neuesten Tests mit Förderbedarf, für die kein zugehöriger
  aktiver oder gespeicherter Förderauftrag vorliegt. Ein neuer Ausgangstest
  beginnt eine neue Planung. Die persönliche Planung markiert bereits
  berücksichtigte Bereiche und lässt die Übungen dort zunächst abgewählt.
  Bei gesperrtem oder fehlendem Zugang führt der Link zur Zugangsverwaltung.
- **Aufträge mit offenen Übungen** zählt pro Kind jeden aktiven Förderauftrag
  mit unerledigten Übungen einmal. Die Liste zeigt den Stand des gesamten
  Auftrags und zuerst die Aufträge mit dem nächsten Enddatum.
- **Nachtests offen** zählt pro Kind jeden aktiven oder aufbewahrten Auftrag
  mit Ausgangstest und ohne Nachtest. Bei passenden Ergebnissen führt der
  Link zur Zuordnung im Einzelverlauf, sonst ab dem ersten möglichen Testtag
  zur Erfassung. Auch bewusst offengelassene Zuordnungen bleiben sichtbar.
  Der früheste Testtag ist keine pädagogische Frist.

Die Listen überschneiden sich. Ein Gruppenauftrag kann für mehrere Kinder
erscheinen. Reguläre Portalaufträge sowie bereits gelöschte Verläufe fließen
nicht in die Planung ein.

**Einzelverlauf** vergleicht die letzten beiden Tests eines Kürzels. Frühere
Ergebnisse und die Löschfunktion stehen unter **Alle Testtermine und Löschung**.
**Aktive Förderaufträge** zählt jeden aus Lernstand 5 vergebenen Auftrag einmal.
Aufklappen zeigt je Kürzel das ursprüngliche Testdatum und die Zahl erledigter
Übungen. Der Einzelverlauf zeigt die Aufträge der ausgewählten Person. Ein
Nachtest verändert den Bezug eines früheren Auftrags nicht. Wird der zugehörige
Test gelöscht, steht dort „Erhebung gelöscht“. Bei der Vergabe werden weder
Testpunkte noch Einstufungen in den Auftrag kopiert.

Der Vergleich zeigt Punkte, Einstufung und Punktdifferenz für die eindeutig
über die ausgewählten Lernapps zugeordneten Bereiche. Im **Einzelverlauf**
unter dem jeweiligen Auftrag den Nachtest auswählen und **Zuordnung speichern**
drücken. Seit Migration 21 gilt diese Einstellung pro Kind und Auftrag,
auch bei Gruppenaufträgen. Der Klassenüberblick übernimmt die Auswahl.

- **Automatisch · erster Test** ist die Voreinstellung. Classroom nimmt den
  ersten Test derselben Version nach Ausgangstest und Vergabetag (Schulzeit).
  Nachträge und Löschungen können den Vergleich ändern.
- **Datum festlegen** bindet einen der angebotenen Termine an diesen Auftrag.
  Ein später eingetragener früherer Test ändert die Zuordnung nicht.
- **Offen lassen** setzt den Vergleich aus, auch wenn bereits passende Tests
  vorliegen. Einen neuen Test über **Nachtest erfassen** eintragen und danach
  den Termin auswählen oder die Automatik wieder einschalten.

Beispiel für zwei parallele Aufträge eines Kindes mit Tests am 8. und 15. März.
Für Division den 8. März und für Multiplikation den 15. März festlegen.
Die Zahl der vorher geübten Aufgaben wird für jeden Termin neu berechnet.
Derselbe Test darf auch für mehrere Aufträge gelten.

**Vor Nachtest geübt** zählt jede Übung mit mindestens einer gespeicherten
Runde mit bearbeiteten Aufgaben ab Vergabe bis zum Vortag des Nachtests einmal.
Ohne Nachtest zählt der bisherige Zeitraum. Für den Testtag fehlt die Uhrzeit
des Tests. Manuell abgehakte Übungen zählen zum aktuellen Erledigungsstand,
belegen aber keine frühere Bearbeitung.

**Übungsergebnisse** im Klassenüberblick und im Einzelverlauf aufklappen.
Classroom zählt für jeden Kompetenzbereich die gespeicherten Runden mit
mindestens einem Versuch im selben Zeitraum wie **Vor Nachtest geübt**.
Mehrere Runden derselben Übung und Wiederholungen zählen mit.

- **Richtig** umfasst richtige Versuche mit und ohne Hilfe.
- **Lösungsquote** teilt die Summe richtiger Versuche durch alle Versuche.
  Bei 1 von 2 und 7 von 8 richtigen Versuchen ergeben sich insgesamt 80 %.
- **Selbstständig** zeigt die richtigen Versuche ohne Hilfe bezogen auf alle
  Versuche. Fehlt bei einer Runde die Angabe zur Hilfe, erscheint ein Strich.

Ohne passende Runden gibt es keine Quote. Die Ergebnisse beziehen sich auf
die jeweiligen Übungen und ihren Schwierigkeitsgrad. Beim Wechsel des
Nachtests berechnet Classroom die Werte bis zum neuen Stichtag neu.

Die Zuordnung beginnt mit Migration 17. Frühere Aufträge und reguläre
Portalaufträge stehen unter **Weitere aktive Portalaufträge**, auch wenn
sie gleich heißen. Abgelaufene Aufträge zählen nicht mit. Der Abschluss
einer Übung ist kein Nachweis für eine Verbesserung im Nachtest.

1. **＋ Erhebung** öffnen. Bei Bedarf ein einzelnes Kürzel wählen und
   **Anzeigen** drücken. Testdatum und Zuordnung prüfen.
2. Für mehrere Personen die ganze Gruppe anzeigen. In der Lernstand21-Vorlage
   auf dem Blatt **schriftliches Rechnen** ab Zeile 3 die Spalten C bis M kopieren und über **Mehrere Excel-Zeilen einfügen**
   in die Vorschau einfügen. Die Nummerierung beginnt im kopierten Bereich bei 1.
   Zeilen ohne Eingaben in allen fünf Punktspalten werden auch dann übersprungen,
   wenn die Formeln „Lücken“ oder „Stufe 1a“ anzeigen. Die Zeilennummern bleiben
   erhalten. Eine eingetragene Null zählt als Punktwert.
3. Jede Zeile anhand der Vorlage einem Kürzel zuordnen. Doppelte Zuordnungen
   und bereits ausgefüllte Kürzel sind gesperrt. **Ins Formular übernehmen**
   füllt die Punktefelder. **Abbrechen** verwirft die Vorschau.
4. Für eine einzelne Person genügt es, C bis M einer Zeile direkt in ein
   Punktefeld des Kürzels einzufügen. In beiden Fällen übernimmt der Browser
   aus C, E, G, J und M die fünf Punktzahlen (maximal 4, 4, 4, 14 und 14).
   Alternativ die Punkte einzeln eintragen. Abwesende vollständig leer lassen.
5. Datum und Zuordnung prüfen und **Ergebnisse speichern** wählen. Für die
   Zuordnung zählt die Mitglieds-ID. Die Reihenfolge der Excel-Zeilen spielt
   keine Rolle.

Erst beim Speichern werden die Punkte und das Datum zur Mitglieds-ID übertragen.
Die Excel-Datei und die übrigen Spalten bleiben lokal. Bei unvollständigen oder
doppelten Einträgen wird die komplette Eingabe abgelehnt. Pro Mitglied und Tag
ist eine Erhebung möglich. Zur Korrektur den jeweiligen Eintrag nach Bestätigung
löschen und neu erfassen. Die Punktänderung bezieht sich auf den vorherigen
Testtermin desselben Mitglieds. Übungsergebnisse fließen nicht ein.

Nur die zuständige Lehrkraft kann die Ergebnisse der aktiven Gruppe aufrufen.
Archivieren bewahrt die Daten bis zur Wiederherstellung oder Löschung auf.
Es gibt keine automatische Löschfrist. Beim Löschen des Mitglieds oder der
Gruppe entfallen die zugehörigen Ergebnisse.

### Förderbericht drucken oder als PDF speichern

Im **Einzelverlauf** ein Kürzel auswählen, die Auswahl mit **Anzeigen**
bestätigen und **Förderbericht öffnen** wählen. Der Link erscheint ab der
ersten Erhebung. Die Druckansicht zeigt die letzten beiden Tests, die
Einstufungen und Übungsziele aus dem letzten Test sowie aktive und noch
aufbewahrte Förderaufträge. Die Termine eines Auftrags können von den beiden
jüngsten Tests abweichen. Am Ende ist Platz für handschriftliche Vereinbarungen.

Über **Drucken / als PDF speichern** oder das Browsermenü den Druckdialog
öffnen. A4 im Hochformat wählen und die Kopf- und Fußzeilen des Browsers
ausschalten, damit die Webadresse nicht mitgedruckt wird. Classroom speichert
keine Berichtskopie. Ausdrucke und PDF-Dateien enthalten vertrauliche
Ergebnisse. Sie bleiben nach einer Löschung in Classroom separat erhalten.

### Fördervergleich nach Auftragsende

Ab Migration 20 können Lehrkräfte beim Vergeben eines persönlichen oder
gemeinsamen Förderauftrags **Übungsstand nach Auftragsende im Einzelverlauf
behalten** wählen. Das Feld ist standardmäßig leer. Bei einer Gruppe gilt die
Auswahl für alle ausgewählten Kinder.

Zusätzlich steht dann **Tageswerte je Bereich aufbewahren** zur Verfügung. Sie ist standardmäßig
ausgeschaltet. Mit dieser Option bleiben die Übungsergebnisse nach Auftragsende
so lange wie der Verlauf verfügbar. Classroom speichert dafür Summen je Schultag
und Bereich. Ohne diese Auswahl bleiben nur der bisherige Übungsstand und der
Testvergleich erhalten. Frühere Aufträge erhalten keine nachträgliche Freigabe.

Der aktive Auftrag zeigt den letzten Aufbewahrungstag und die Auswahl zu den
Tageswerten. Die automatische
Bereinigung übernimmt beim Start und danach alle sechs Stunden abgelaufene,
vorgemerkte Aufträge mit vorhandenem Ausgangstest in den **Einzelverlauf →
Abgeschlossene Förderaufträge**. Verlauf und alle anderen Ergebnisse bleiben
bis 30 Tage nach Ende des folgenden Schuljahres. Manuelles Löschen eines
Auftrags erzeugt keinen Eintrag.

Im Einzelverlauf den Bereich aufklappen, um Ausgangstest, Übungsstand und
Nachtest zu vergleichen. Auch später eingetragene Nachtests werden anhand
des Testdatums berücksichtigt. **Nur diesen Verlaufseintrag löschen** lässt
die Tests bestehen. Das Löschen des Ausgangstests entfernt alle zugehörigen
Verlaufseinträge. Die Nachtestauswahl bleibt beim Übergang in den Verlauf
erhalten und kann dort geändert werden. Wird ein festgelegter Nachtest
gelöscht, bleibt die Zuordnung offen, bis die Lehrkraft neu entscheidet.
Im Automatikmodus wird der nächste passende Test gesucht.

### Persönliche Förderung aus dem letzten Lernstand

In **Einzelverlauf → Persönliche Förderung planen** die Vorschläge für ein Kürzel öffnen.
Nur die neueste Erhebung dieser Person bietet den Link. Für jeden Bereich erscheinen
ein Übungsziel, bis zu zwei verfügbare Lernapps mit Vorschau und gegebenenfalls
die zur Teststufe passenden Arbeitsblätter aus dem eingebundenen Lernstand-Build.

Die Zuordnung ist ein fachlicher Vorschlag. Bei „Lücken“, 1a, 1b und 1 ist
jeweils die erste verfügbare Übung für noch offene Bereiche vorausgewählt. Alle anderen Stufen bieten
Übungen zur freien Auswahl. Die Nummer der App-Stufe folgt der jeweiligen App.
Vor der Vergabe Auswahl und Umfang prüfen. Bei einem neuen Test oder einer
geänderten Übung die Vorschläge erneut öffnen.

**Persönlichen Auftrag vergeben** legt einen Auftrag „Mathematik üben“ mit
der üblichen Gültigkeit für genau dieses Mitglied an. Der Zugang erfolgt über
den persönlichen Code auf der Schülerstartseite. Punktzahlen, Teststufen und
PDFs werden nicht in den Auftrag kopiert. Ein vergebener Auftrag bleibt bei
einer späteren Erhebung oder Löschung des Testergebnisses bestehen. Er kann
unter **Meine Aufträge** separat gelöscht werden.

Für persönliche und gemeinsame Förderaufträge prüft Classroom beim Speichern
erneut, ob alle ausgewählten Kinder einen aktiven Zugang haben. Eine Sperre
bricht die gesamte Vergabe ab. Nach dem Freischalten die Planung neu öffnen.

Seit Migration 19 erhält jedes Vergabeformular eine zufällige Vorgangs-ID.
Eine erneute Übermittlung desselben Formulars wird abgewiesen, solange der
Auftrag besteht. Für eine bewusste Wiederholung die Planung neu öffnen.
Classroom speichert pro Übung den gewählten Kompetenzbereich getrennt von den
Schülerdaten im Auftrag. Ändert sich der Förderplan, bleibt die Zuordnung
bestehen. Bei früheren Aufträgen wird sie weiterhin anhand der eindeutigen
App-Kombination aus dem aktuellen Plan ermittelt.

Die Zuordnungen in `classroom_lernstand5/foerderplaene.py` im Paket
`classroom-lernstand5` verwenden die App-Datei, den Modus und die Stufe aus
`klasse-katalog/katalog.json`.
Fehlende Kombinationen und fehlende Dateien werden ausgelassen. Der kleine
Demo-Katalog enthält keine der benötigten Apps. Für die Arbeitsblätter wird
der Katalog des Materialordners (`OM_LERNSTAND_MATERIAL`) verwendet. Nur Material mit passendem
Bereich und exakt passender Stufe wird angeboten. Die Testskala enthält keine
Stufe 1c. Das Gesamtarchiv mit Lösungen wird nicht als Arbeitsblatt angeboten.

### Fördergruppen für die Klasse

Unter **Lerngruppen → Gruppe öffnen → Lernstand 5 Mathematik → Fördergruppen** fasst Classroom pro Kompetenzbereich die Mitglieder mit
gleicher Teststufe zusammen. Pro Person zählt der jeweils letzte Test. Die
Testtermine können deshalb unterschiedlich sein. Ein Mitglied kann in jedem
Bereich einer anderen Fördergruppe angehören.

1. Bereich und Stufe öffnen. Die Liste zeigt Kürzel und Testdatum. Personen
   ohne Erhebung stehen oben separat. Inaktive Zugänge sind nicht auswählbar.
2. Vorausgewählt sind nur Kinder mit aktivem Zugang, für die zu diesem Test
   und Bereich noch kein aktiver oder aufbewahrter Förderauftrag vorliegt.
   **Auftrag aktiv** und **Im Förderverlauf** kennzeichnen persönliche und
   gemeinsame Aufträge. Bei einer neuen Erhebung beginnt die Auswahl neu.
3. Für eine Wiederholung das markierte Kürzel einzeln auswählen. **Nur offene
   auswählen** stellt die Vorauswahl wieder her. Mindestens eine Übung wählen.
   Arbeitsblätter bleiben im Lehrkraftbereich.
4. **Auftrag prüfen** zeigt die ausgewählten Kürzel und Übungen und nennt
   Kinder mit erneutem Auftrag separat. Mit **Auswahl ändern** zur Planung
   zurückkehren. Ohne JavaScript die Auswahl direkt im Formular prüfen und
   bestätigen.
5. **Gemeinsamen Auftrag vergeben** erstellt für diese Auswahl einen Auftrag
   mit persönlichem Portalzugang, zum Beispiel „[5a] Division üben“. Die
   Lehrkraft kann die Bearbeitung in der Auftragsmatrix verfolgen.

Die Planung bildet keine dauerhaften Gruppen. Ändert sich die Zusammensetzung
der gewählten Stufe, die bisherige Auftragszuordnung, ein Test oder eine Übung
vor der Vergabe, die Planung erneut öffnen. Bereits vergebene Aufträge behalten
ihre Zuordnung. Für eine weitere Stufe die Vergabe wiederholen.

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
