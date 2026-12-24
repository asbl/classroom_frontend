"""Plugins im selben Prozess: mitgelieferte und externe über eine gemeinsame Schnittstelle.

Ein Plugin ist eine Funktion ``register(app, host)``; ``host`` ist die ``Erweiterung`` unten.
Mitgelieferte Plugins sind ohne weitere Angabe aktiv. Externe Pakete melden sich über die
Entry-Point-Gruppe ``classroom.plugins`` an und laden erst, wenn ``OM_PLUGINS`` sie nennt.
``OM_PLUGINS`` ist kommagetrennt; ein vorangestelltes Minus schaltet ein mitgeliefertes
Plugin ab, zum Beispiel ``kurse,-live-spiele``. Abgeschaltet heißt: keine Routen, keine
Menüpunkte, keine Hintergrunddienste. Gespeicherte Daten und ihre Löschfristen bleiben im Core.

Entfernte Dienste (Protokoll ``classroom.plugin/1``) bindet dagegen der Marketplace an.
"""
import os
from dataclasses import dataclass
from importlib import import_module
from importlib.metadata import entry_points

from fastapi import Request
from fastapi.responses import HTMLResponse

from . import erweiterungspunkte as punkte
from .classroom_konten import _cr_page, _cr_require

GRUPPE = "classroom.plugins"
# Name -> (Modul, Titel, Beschreibung)
MITGELIEFERT = {
    "kursplanung": ("kursplanung", "Kursplanung",
                    "Kursansichten aus dem Katalog, Kursdashboard und Abgleich mit dem Kursraum"),
    "lernstand": ("lernstand", "Lernstand 5 Mathematik",
                  "Erhebungen, Fördergruppen und Förderberichte je Lerngruppe"),
    "live-spiele": ("live_spiele", "Live-Spiele", "Beitritt und Raumstart für Spiele am Beamer"),
}


@dataclass(frozen=True)
class Plugin:
    name: str
    titel: str
    beschreibung: str
    aktiv: bool


class Erweiterung:
    Kurs = punkte.Kurs

    def __init__(self, app):
        self.app = app
        punkte.leeren()
        self.menue = punkte.MENUE                 # Menüschlüssel -> Ziel oder fn() -> Ziel
        self.ansichtsarten = punkte.ANSICHTSARTEN  # Art -> (Übersichtsseite, Detailbereich)
        self.gruppenlinks = punkte.GRUPPENLINKS   # (Pfad unterhalb der Lerngruppe, Beschriftung)
        self.kursquellen = punkte.KURSQUELLEN     # fn(lehrkraft) -> [self.Kurs] für „Meine Kurse“
        self.start = []        # fn(db), sobald die Classroom-Datenbank offen ist
        self.lebensdauer = []  # fn(app) -> asynchroner Kontext, offen solange der Server läuft
        self.portal = []       # fn(db, person) -> HTML für den Schülerbereich
        self.abmelden = []     # fn(antwort) beim Abmelden der Lehrkraft
        self.plugins = []      # Plugin-Einträge für die Marketplace-Seite

    def lehrkraft(self, request: Request):
        """Antwort für nicht angemeldete Lehrkräfte, sonst None; setzt request.state.lehrer_id."""
        return _cr_require(request, self.app)

    def seite(self, request: Request, titel: str, body: str, status: int = 200):
        return HTMLResponse(_cr_page(titel, body, request, self.app), status)

    def schueler(self, request: Request):
        """(Mitglied, Gruppe, Kürzel, Lehrkraft) der Portalsitzung oder None."""
        from .schuelerportal import _session
        return _session(self.app.state.db, request)[1]

    def schueler_seite(self, body: str, status: int = 200):
        from .schuelerportal import seite
        return seite(body, status)

    def gruppen(self, owner: int):
        from .lerngruppen import gruppen
        return gruppen(self.app.state.db, owner)


def laden(app) -> Erweiterung:
    erweiterung = app.state.erweiterung = Erweiterung(app)
    angaben = {n.strip() for n in os.environ.get("OM_PLUGINS", "").split(",") if n.strip()}
    aus = {n[1:] for n in angaben if n.startswith("-")}
    an = {n for n in angaben if not n.startswith("-")}
    if doppelt := an & aus:
        raise RuntimeError("OM_PLUGINS nennt Plugins an und aus: " + ", ".join(sorted(doppelt)))
    extern = {ep.name: ep for ep in entry_points(group=GRUPPE) if ep.name not in MITGELIEFERT}
    if fehlend := (an - extern.keys() - MITGELIEFERT.keys()) | (aus - MITGELIEFERT.keys()):
        raise RuntimeError("Unbekannte Plugins in OM_PLUGINS: " + ", ".join(sorted(fehlend)))
    for name, (modul, titel, beschreibung) in MITGELIEFERT.items():
        if name not in aus:
            import_module(f".plugins.{modul}", __package__).register(app, erweiterung)
        erweiterung.plugins.append(Plugin(name, titel, beschreibung, name not in aus))
    # Externe zuletzt: Sie dürfen Menüziele der mitgelieferten Plugins ersetzen.
    for name in sorted(an - MITGELIEFERT.keys()):
        extern[name].load()(app, erweiterung)
        paket = extern[name].dist
        erweiterung.plugins.append(Plugin(name, name, f"Paket {paket.name} {paket.version}" if paket else "", True))
    return erweiterung
