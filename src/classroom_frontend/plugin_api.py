"""Öffentliche Hilnfunktionen für Classroom-Plugins.

Anmeldung, Seitenbau, Navigation und Routenregistrierung gehören zur
``Erweiterung``-Instanz. Diese Fassade kapselt zusätzlich die fachlichen Helper,
die Plugins bisher aus internen Frontend-Modulen importiert haben. Die Implementierung
bleibt dadurch austauschbar, ohne dass Plugins private Modulnamen kennen müssen.
"""

from __future__ import annotations


def kurse(lehrkraft: int):
    """Kurse aller registrierten Quellen für eine Lehrkraft."""
    from .erweiterungspunkte import kurse as implementierung
    return implementierung(lehrkraft)


def zuordnungen(db, owner: int):
    """Zugeordnete Lerngruppen je Ansicht."""
    from .lerngruppen import zuordnungen as implementierung
    return implementierung(db, owner)


def gruppenfeld(liste, vorauswahl="", db=None):
    """Auswahlfeld für Lerngruppen einschließlich optionaler Zuweisung."""
    from .lerngruppen import gruppenfeld as implementierung
    return implementierung(liste, vorauswahl, db)


def verknuepfungen(db, view, liste):
    """HTML für die Lerngruppenverknüpfung einer Ansicht."""
    from .lerngruppen import verknuepfungen as implementierung
    return implementierung(db, view, liste)


def zuweisung(db, liste):
    """HTML-Felder für die Zuweisung an Lerngruppen."""
    from .lerngruppen import zuweisung as implementierung
    return implementierung(db, liste)


def bereich(scope: str):
    """Anzeigename eines Katalog- oder Kurs-Scopes."""
    from .unterricht import bereich as implementierung
    return implementierung(scope)


def zuletzt_besucht(db, owner: int):
    """Zuletzt geöffnete Ansichten einer Lehrkraft."""
    from .unterricht import zuletzt_besucht as implementierung
    return implementierung(db, owner)


def auftragsfelder(title: str):
    """Gemeinsame Eingabefelder für einen Auftrag."""
    from .unterricht import auftragsfelder as implementierung
    return implementierung(title)


def stufe(title: str):
    """Numerische Übungsstufe aus einem Entry-Titel."""
    from .unterricht import stufe as implementierung
    return implementierung(title)


def zugang(view):
    """Verständlicher Veröffentlichungsstatus einer Ansicht."""
    from .unterricht import zugang as implementierung
    return implementierung(view)


def anker(wert: str):
    """Stabiler HTML-Anker für eine Übungsposition."""
    from .unterricht import _anker as implementierung
    return implementierung(wert)


def eintrag(entry: dict):
    """HTML-Darstellung eines Gliederungseintrags."""
    from .unterricht import _eintrag as implementierung
    return implementierung(entry)


def positionswert(position: dict):
    """Kanonischer Auswahlwert einer Auftragsposition."""
    from .classroom_katalog import _wert as implementierung
    return implementierung(position)


def dauer(db, lehrer_id: int, auftraege, sichtbar):
    """Median der gemessenen Bearbeitungszeiten je sichtbarer Position."""
    from .classroom_katalog import _dauer as implementierung
    return implementierung(db, lehrer_id, auftraege, sichtbar)


def appkatalog(webroot: str):
    """Öffentlichen App-Katalog eines Webroots über den Core-Reader lesen."""
    from classroom_core.catalog import app_catalog_reader
    data = app_catalog_reader(webroot).read()
    return data if isinstance(data, dict) else {}


def app_position(karten: dict, teile: list[str]):
    """Eine App-/Modus-/Stufenreferenz gegen den Katalog auflösen."""
    from .classroom_katalog import _app_position as implementierung
    return implementierung(karten, teile)


def aktivitaeten(settings, view):
    """Sichtbare H5P-Aktivitäten einer ausgewählten Kursversion."""
    from .h5p_aktivitaeten import aktivitaeten as implementierung
    return implementierung(settings, view)


def settings_from_env():
    """Classroom-Einstellungen aus der Prozessumgebung lesen."""
    from .main import settings_from_env as implementierung
    return implementierung()


def diagnose_stand(db, gid: int):
    """Neueste Diagnoseergebnisse einer Lerngruppe."""
    from .diagnose_seiten import stand as implementierung
    return implementierung(db, gid)


def cockpit_aufgaben(db, gid: int, mid: int | None = None):
    """Aufträge einer Lerngruppe für Cockpit und Plugin-Ansichten."""
    from .cockpit import aufgaben as implementierung
    return implementierung(db, gid, mid)


def cockpit_fortschritt(auftrag: dict):
    """Kompakter Fortschrittstext für einen Cockpit-Auftrag."""
    from .cockpit import fortschritt as implementierung
    return implementierung(auftrag)


__all__ = [
    "aktivitaeten", "anker", "app_position", "appkatalog", "auftragsfelder",
    "bereich", "cockpit_aufgaben", "cockpit_fortschritt", "dauer", "diagnose_stand",
    "eintrag", "gruppenfeld", "kurse", "positionswert", "settings_from_env", "stufe",
    "zuletzt_besucht", "zugang", "zuordnungen", "zuweisung", "verknuepfungen",
]
