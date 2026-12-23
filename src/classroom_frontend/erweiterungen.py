"""Optionale Plugins im selben Prozess, gefunden über die Entry-Point-Gruppe ``classroom.plugins``.

Geladen wird nur, was ``OM_PLUGINS`` nennt (kommagetrennt). Ohne die Variable entstehen
keine Routen, Tabellen oder Menüeinträge. Ein Plugin ist eine Funktion
``register(app, erweiterung)``; sie nutzt nur die hier exportierten Namen.
"""
import os
from importlib.metadata import entry_points

from fastapi import Request
from fastapi.responses import HTMLResponse

from .classroom_ansichten import MENUE
from .classroom_konten import _cr_page, _cr_require

GRUPPE = "classroom.plugins"


class Erweiterung:
    def __init__(self, app):
        self.app = app
        MENUE.clear()
        self.menue = MENUE   # Menüschlüssel -> Ziel, ersetzt den Kerneintrag
        self.start = []      # fn(db), sobald die Classroom-Datenbank offen ist
        self.portal = []     # fn(db, person) -> HTML für den Schülerbereich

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
    namen = {n.strip() for n in os.environ.get("OM_PLUGINS", "").split(",") if n.strip()}
    if not namen:
        return erweiterung
    gefunden = {ep.name: ep for ep in entry_points(group=GRUPPE)}
    if fehlend := namen - gefunden.keys():
        raise RuntimeError("Unbekannte Plugins in OM_PLUGINS: " + ", ".join(sorted(fehlend)))
    for name in sorted(namen):
        gefunden[name].load()(app, erweiterung)
    return erweiterung
