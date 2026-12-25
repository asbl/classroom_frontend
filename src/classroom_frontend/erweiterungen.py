"""Plugins im selben Prozess über die Entry-Point-Gruppe ``classroom.plugins``.

Ein Plugin ist eine Funktion ``register(app, host)``; ``host`` ist die ``Erweiterung`` unten.
Die drei bisherigen Standard-Plugins sind nach der Installation ihrer Pakete ohne weitere
Angabe aktiv. Andere Pakete lädt ``OM_PLUGINS`` nur bei ausdrücklicher Nennung. Ein
vorangestelltes Minus schaltet ein Standard-Plugin ab, zum Beispiel ``kurse,-live-spiele``.
Abgeschaltet heißt: keine Routen, keine Menüpunkte, keine Hintergrunddienste. Gespeicherte
Daten und ihre Löschfristen bleiben im Core.

Entfernte Dienste (Protokoll ``classroom.plugin/1``) bindet dagegen der Marketplace an.
"""
import os
from dataclasses import dataclass
from importlib.metadata import entry_points

from fastapi import Request
from fastapi.responses import HTMLResponse

from . import bereichskonten
from . import erweiterungspunkte as punkte
from .classroom_konten import _cr_page, _cr_require

GRUPPE = "classroom.plugins"
# Name -> (Titel, Beschreibung, wo zu finden, Zielseite). Der Code liegt in eigenen Paketen.
STANDARD = {
    "kursplanung": ("Kursplanung",
                    "Kursansichten aus dem Katalog, Kursdashboard und Abgleich mit dem Kursraum",
                    "Meine Kurse", "/classroom/kurse"),
    "lernstand": ("Lernstand 5 Mathematik",
                  "Erhebungen, Fördergruppen und Förderberichte je Lerngruppe",
                  "Lerngruppe → Lernstand 5 Mathematik", "/classroom/gruppen"),
    "live-spiele": ("Live-Spiele", "Beitritt und Raumstart für Spiele am Beamer",
                    "Menü → Live-Spiele", "/classroom/spiele"),
}


@dataclass(frozen=True)
class Plugin:
    name: str
    titel: str
    beschreibung: str
    aktiv: bool
    standard: bool = False
    installiert: bool = True
    herkunft: str = ""    # Paketname
    version: str = ""
    repository: str = ""
    ort: str = ""
    ziel: str = ""


def _repository(paket) -> str:
    """HTTPS-Adresse aus den Paket-Metadaten (Project-URL „Repository“)."""
    metadaten = getattr(paket, "metadata", None)
    for zeile in (metadaten.get_all("Project-URL") or []) if metadaten else []:
        name, _, url = (teil.strip() for teil in zeile.partition(","))
        if name.lower() in ("repository", "source") and url.startswith("https://"):
            return url
    return ""


def _extern(eintrag, aktiv: bool, *, standard: bool = False, metadaten=None) -> Plugin:
    paket = eintrag.dist
    titel, beschreibung, ort, ziel = metadaten or (eintrag.name, "", "", "")
    return Plugin(eintrag.name, titel, beschreibung, aktiv, standard=standard,
                  herkunft=getattr(paket, "name", ""), version=getattr(paket, "version", ""),
                  repository=_repository(paket), ort=ort, ziel=ziel)


class Erweiterung:
    Kurs = punkte.Kurs

    def __init__(self, app):
        self.app = app
        punkte.leeren()
        self.menue = punkte.MENUE                 # Menüschlüssel -> Ziel oder fn() -> Ziel
        self.ansichtsarten = punkte.ANSICHTSARTEN  # Art -> (Übersichtsseite, Detailbereich)
        self.gruppenlinks = punkte.GRUPPENLINKS   # (Pfad unterhalb der Lerngruppe, Beschriftung)
        self.kursquellen = punkte.KURSQUELLEN     # fn(lehrkraft) -> [self.Kurs] für „Meine Kurse“
        self.diagnose = punkte.DIAGNOSE          # fn(db, gruppe) -> (Karten, Abschnitt)
        self.start = []        # fn(db), sobald die Classroom-Datenbank offen ist
        self.lebensdauer = []  # fn(app) -> asynchroner Kontext, offen solange der Server läuft
        self.portal = []       # fn(db, person) -> HTML für den Schülerbereich
        self.abmelden = []     # fn(antwort) beim Abmelden der Lehrkraft
        self.plugins = []      # Plugin-Einträge für die Marketplace-Seite

    def lehrkraft(self, request: Request):
        """Antwort für nicht angemeldete Lehrkräfte, sonst None; setzt request.state.lehrer_id."""
        return _cr_require(request, self.app)

    def benutzer(self, request: Request) -> str:
        """Angemeldeter Benutzername oder leerer String, ohne eine Anmeldung zu erzwingen."""
        from .classroom_konten import _cr_user
        return _cr_user(request, self.app) or ""

    def seite(self, request: Request, titel: str, body: str, status: int = 200,
              headers: dict[str, str] | None = None):
        """Classroom-Seite mit optionalem Status und zusätzlichen Headern antworten."""
        return HTMLResponse(_cr_page(titel, body, request, self.app), status, headers=headers)

    def navigation(self, aktiv: str = "", auftrag_count: int | None = None, *,
                   katalog: bool = False, views: bool = True) -> str:
        """Gemeinsame Classroom-Navigation für Plugin-Seiten."""
        from .classroom_ansichten import seitenwechsel
        return seitenwechsel(aktiv, auftrag_count, katalog=katalog, views=views)

    def ansichten(self, kind: str) -> None:
        """Verwaltung und öffentliche Routen für eine Plugin-Ansichtsart registrieren."""
        from .classroom_ansichten import register_ansichten
        register_ansichten(self.app, kind)

    def registriere_bereich(self, recht: str, titel: str, startseite: str) -> None:
        """Einen Bereich für getrennt authentifizierte Bereichskonten anmelden."""
        bereichskonten.BEREICHE[recht] = (titel, startseite)

    def bereichskonto(self, request: Request, recht: str | None = None):
        """Angemeldetes Bereichskonto, optional auf ein Recht beschränkt."""
        return bereichskonten.konto(request, self.app, recht)

    def bereich_verlangen(self, request: Request, recht: str):
        """Zugriff für Lehrkräfte oder ein passendes Bereichskonto prüfen."""
        return bereichskonten.verlangen(request, self.app, recht)

    async def launch(self, request: Request, plugin_id: str, optionen: dict | None = None):
        """Launch über den generischen Marketplace, ohne dessen private Routenfunktion zu importieren."""
        from .classroom_plugins import start_post
        return await start_post(request, self.app, plugin_id, optionen=optionen)

    def schueler(self, request: Request):
        """(Mitglied, Gruppe, Kürzel, Lehrkraft) der Portalsitzung oder None."""
        from .schuelerportal import _session
        return _session(self.app.state.db, request)[1]

    def sitzungskennung(self, request: Request) -> str:
        """Prüfsumme der Portalsitzung, um sie auf der Player-Domain ohne Cookie wiederzufinden."""
        from .schuelerportal import _session
        kennung, person = _session(self.app.state.db, request)
        return kennung if person else ""

    def schueler_mit_kennung(self, kennung: str):
        """Wie `schueler`, für eine zuvor gemerkte `sitzungskennung`. Endet mit Abmelden, Sperre oder Ablauf."""
        from .schuelerportal import person_zu
        return person_zu(self.app.state.db, kennung)

    def schueler_seite(self, body: str, status: int = 200):
        from .schuelerportal import seite
        return seite(body, status)

    def gruppen(self, owner: int):
        from .lerngruppen import gruppen
        return gruppen(self.app.state.db, owner)


def laden(app) -> Erweiterung:
    bereichskonten.BEREICHE.clear()
    erweiterung = app.state.erweiterung = Erweiterung(app)
    angaben = {n.strip() for n in os.environ.get("OM_PLUGINS", "").split(",") if n.strip()}
    aus = {n[1:] for n in angaben if n.startswith("-")}
    an = {n for n in angaben if not n.startswith("-")}
    if doppelt := an & aus:
        raise RuntimeError("OM_PLUGINS nennt Plugins an und aus: " + ", ".join(sorted(doppelt)))
    extern = {ep.name: ep for ep in entry_points(group=GRUPPE)}
    if fehlend := (an - extern.keys()) | (aus - STANDARD.keys()):
        raise RuntimeError("Unbekannte oder nicht installierte Plugins in OM_PLUGINS: "
                           + ", ".join(sorted(fehlend)))
    for name, metadaten in STANDARD.items():
        eintrag = extern.get(name)
        if eintrag is None:
            titel, beschreibung, ort, ziel = metadaten
            erweiterung.plugins.append(Plugin(
                name, titel, beschreibung, False, standard=True, installiert=False, ort=ort, ziel=ziel))
            continue
        aktiv = name not in aus
        if aktiv:
            eintrag.load()(app, erweiterung)
        erweiterung.plugins.append(_extern(eintrag, aktiv, standard=True, metadaten=metadaten))
    # Andere externe Plugins zuletzt: Sie dürfen Menüziele der Standard-Plugins ersetzen.
    for name in sorted(an - STANDARD.keys()):
        extern[name].load()(app, erweiterung)
        erweiterung.plugins.append(_extern(extern[name], True))
    # Installiert, aber nicht eingeschaltet: nur Metadaten lesen, nichts importieren.
    erweiterung.plugins.extend(
        _extern(extern[name], False) for name in sorted(extern.keys() - an - STANDARD.keys()))
    return erweiterung
