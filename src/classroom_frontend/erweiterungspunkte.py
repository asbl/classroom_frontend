"""Stellen, an denen Plugins den Kern ergänzen. Ohne Importe aus dem Paket, damit jedes Modul sie lesen kann.

Gefüllt werden sie nur über ``erweiterungen.Erweiterung``. Der Kern fragt hier nach und
importiert selbst keine Plugin-Module (``tests/test_erweiterungen.py`` prüft das).
"""

from typing import NamedTuple

MENUE = {}         # Menüschlüssel -> Ziel oder fn() -> Ziel; ein leeres Ziel blendet den Punkt aus
ANSICHTSARTEN = {}  # zusätzliche Art neben "material" -> (Übersichtsseite, Detailbereich)
GRUPPENLINKS = []  # (Pfad unterhalb der Lerngruppe, Beschriftung)
KURSQUELLEN = []   # fn(lehrkraft) -> [Kurs], ergänzt die Seite „Meine Kurse“
DIAGNOSE = []      # fn(db, gruppe oder None) -> (Karten, Abschnitt) für „Diagnose & Förderung“


class Kurs(NamedTuple):
    """Kurs aus einem weiteren Plugin. ``slug`` ordnet ihn dem Katalogkurs zu (``x`` zu ``kurs-x``)."""
    slug: str
    titel: str
    umfang: str
    stand: str
    url: str


def leeren() -> None:
    MENUE.clear()
    ANSICHTSARTEN.clear()
    GRUPPENLINKS.clear()
    KURSQUELLEN.clear()
    DIAGNOSE.clear()


def menueziel(schluessel: str, standard: str = "") -> str:
    ziel = MENUE.get(schluessel, standard)
    return ziel() if callable(ziel) else ziel


def arten() -> tuple[str, ...]:
    """Aktive Ansichtsarten. Gespeicherte Ansichten anderer Arten bleiben in der Datenbank, aber unsichtbar."""
    return ("material", *ANSICHTSARTEN)


def kurse(lehrkraft: int) -> dict[str, Kurs]:
    """Kurse aller Quellen nach Kennung ohne das Präfix der Katalogbereiche."""
    return {kurs.slug.removeprefix("kurs-"): kurs for quelle in KURSQUELLEN for kurs in quelle(lehrkraft)}
