"""HTML-Lesefassungen, Folien und Excalidraw-Decks aus Releases ausliefern.

Die angemeldete Lehrkraft öffnet `/classroom/seite/<klasse>?seite=<url>` und wird auf eine
befristete, signierte Adresse unter `/classroom/inhalt/<ticket>/` weitergeleitet. Schüler erhalten
eine solche Adresse aus ihrer Materialansicht, dann nur für die eine angeklickte Seite. Darunter liegen
die Dateien wie im Klassenpaket, damit relative Verweise gelten. Die Seiten kommen aus
Klassenpaketen und erhalten deshalb keine Sitzung: Das Ticket in der Adresse ist der Zugang,
und die CSP beschränkt jede Seite auf genau diese Adresse.
"""

import base64
import hashlib
import hmac
import json
import mimetypes
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response

from classroom_core.catalog.manifest_v1 import placement_v1
from classroom_core.catalog.release import ReleaseError, release_reader
from classroom_core.catalog.schema_v1 import KLASSE_RE, betrachter_summe
from classroom_core.view_releases import select_release_details
from classroom_core.view_store import public_view

from .classroom_konten import _cr_require

GUELTIG = 12 * 60 * 60
GUELTIG_LERNEN = 4 * 60 * 60
_BETRACHTER = "viewer/excalideck/"
KOPIE_DECK = "kopie.excalidraw"
# Quelltexte gehören nicht dazu: Keine Seite verweist darauf.
_ROLLEN = ("url", "deck", "script", "pdf", "html", "thumb")
_TYPEN = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".json": "application/json", ".excalidraw": "application/json",
          ".wasm": "application/wasm", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".pdf": "application/pdf"}


def betrachter_sichern(klassenordner: Path, data_dir: Path) -> None:
    """Den geprüften Betrachter eines Klassenpakets einmal je Prüfsumme ablegen."""
    if not (klassenordner / _BETRACHTER).is_dir():
        return
    summe = betrachter_summe(klassenordner)
    ablage = data_dir / "betrachter"
    ziel = ablage / summe
    if ziel.is_dir():
        return
    ablage.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ablage) as tmp:
        neu = Path(tmp) / summe
        shutil.copytree(klassenordner / _BETRACHTER, neu / _BETRACHTER)
        try:
            neu.rename(ziel)
        except OSError:
            if not ziel.is_dir():   # sonst war ein paralleler Upload schneller
                raise


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode()


def _signatur(settings, nutzlast: str) -> str:
    schluessel = hmac.new(settings.code_pepper.encode(), b"classroom-inhalt", hashlib.sha256).digest()
    return _b64(hmac.new(schluessel, nutzlast.encode(), hashlib.sha256).digest())


def _ticket(settings, daten: dict) -> str:
    nutzlast = _b64(json.dumps(daten, separators=(",", ":")).encode())
    return f"{nutzlast}.{_signatur(settings, nutzlast)}"


def _ticket_lesen(settings, ticket: str) -> dict | None:
    nutzlast, _, signatur = ticket.partition(".")
    if not signatur or not hmac.compare_digest(signatur.encode(), _signatur(settings, nutzlast).encode()):
        return None
    daten = json.loads(base64.urlsafe_b64decode(nutzlast + "=" * (-len(nutzlast) % 4)))
    return daten if daten["e"] >= time.time() else None


def _material(catalog):
    """Öffentliche Materialeinsätze sichtbarer Abschnitte ohne Lösungen und Lizenzsperren."""
    for _, section, p in catalog.placement_refs():
        item = catalog.items[p.material_id]
        if (section.hidden or item.visibility != "public" or item.kind == "loesung"
                or item.category not in ("material", "support")):
            continue
        eintrag = placement_v1(catalog, section.slug, p)
        if not eintrag.get("lizenz_gesperrt") and eintrag.get("online") is not False:
            yield p, eintrag


def _ziel(settings, scope: str, seite: str):
    """(Release, Betrachter-Prüfsumme) der freigegebenen Seite im aktiven Stand."""
    stand = release_reader(settings.release_root).store.state(scope)["current"]
    if not stand:
        return None
    selection = select_release_details(settings.release_root, scope, "material", stand, preview=True)
    for p, eintrag in _material(selection.catalog):
        if eintrag.get("url") == seite and eintrag.get("kind") in ("presentation", "qmd"):
            summen = selection.catalog.version_of(p).props.get("hashes") or {}
            return stand, summen.get("viewer") if eintrag.get("deck") else None
    return None


def _datei(settings, db, daten: dict, pfad: str) -> bytes | None:
    if pfad.startswith(_BETRACHTER):
        if not daten.get("v"):
            return None
        wurzel = (settings.data_dir / "betrachter" / daten["v"]).resolve()
        datei = (wurzel / pfad).resolve()
        if not datei.is_relative_to(wurzel / _BETRACHTER) or not datei.is_file():
            return None
        return datei.read_bytes()
    if "m" in daten:   # eigene Kopie: außer dem Betrachter nur das eigene Deck
        if pfad != KOPIE_DECK:
            return None
        zeile = db.execute("SELECT inhalt FROM classroom_materialkopien WHERE id=? AND lehrer=?",
                           (daten["m"], daten["u"])).fetchone()
        return zeile[0] if zeile else None
    selection = select_release_details(
        settings.release_root, daten["s"], "material", daten["r"], preview=True)
    href = f"{daten['s']}/{pfad}"
    # Schülertickets nennen einen Einsatz (`k`) und öffnen nur dessen Dateien.
    erlaubt = {file.href for p, _ in _material(selection.catalog)
               if daten.get("k") in (None, hashlib.sha256(p.placement_id.encode()).hexdigest())
               for file in selection.catalog.version_of(p).files if file.role in _ROLLEN}
    if href not in erlaubt:
        return None
    return selection.read_artifact(href)


def _csp(basis: str, pfad: str) -> str:
    ende = "base-uri 'none'; form-action 'none'; frame-src 'none'; frame-ancestors 'none'"
    if pfad.startswith(_BETRACHTER):
        # Der Betrachter lädt Module, Schriften und das Deck nach: eigene Herkunft, aber nur dieser Pfad.
        return ("sandbox allow-scripts allow-same-origin allow-downloads; default-src 'none'; "
                f"script-src {basis} 'wasm-unsafe-eval'; style-src {basis} 'unsafe-inline'; "
                f"img-src {basis} data: blob:; font-src {basis} data:; connect-src {basis} data: blob:; "
                f"worker-src blob:; {ende}")
    # Lesefassungen und Folien laufen ohne eigene Herkunft.
    return ("sandbox allow-scripts allow-downloads; default-src 'none'; "
            f"script-src {basis}; style-src 'unsafe-inline' data:; img-src {basis} data:; "
            f"media-src {basis} data:; font-src data:; {ende}")


def _basis(settings, request: Request, prefix: str, ticket: str) -> str:
    host = request.headers.get("host", "").lower()
    herkunft = next((url for url in settings.base_urls if urlsplit(url).netloc.lower() == host), settings.base_urls[0])
    teile = urlsplit(herkunft)
    return f"{teile.scheme}://{teile.netloc}{prefix}{ticket}/"


def _fehlt(text="Seite nicht verfügbar."):
    return Response(text, status_code=404, media_type="text/plain; charset=utf-8",
                    headers={"Cache-Control": "no-store"})


def _adresse(settings, prefix: str, daten: dict, seite: str) -> str | None:
    """Adresse einer Seite unter einem neuen Ticket; None, wenn der Betrachter fehlt."""
    teile = urlsplit(seite)
    if teile.path.startswith(_BETRACHTER) and not (
            daten["v"] and (settings.data_dir / "betrachter" / daten["v"]).is_dir()):
        return None
    adresse = f"{prefix}{_ticket(settings, daten)}/{quote(teile.path)}"
    return adresse + ("?" + teile.query if teile.query else "")


def lernadresse(settings, prefix: str, view, code_id: int, ziel: dict) -> str | None:
    """Adresse für die in `learning_content` geprüfte Seite einer Schüleransicht."""
    return _adresse(settings, prefix, {
        "s": view.scope, "r": ziel["release"], "v": ziel["betrachter"], "k": ziel["einsatz"],
        "c": code_id, "p": view.public_id, "n": view.revision, "e": int(time.time()) + GUELTIG_LERNEN,
    }, ziel["seite"])


def lehrer_adresse(settings, scope: str, release_id: str, betrachter: str | None,
                   lehrer_id: int, seite: str, prefix: str = "/classroom/inhalt/") -> str | None:
    """Ticket-Adresse für eine angemeldete Lehrkraft (auch für den Marketplace-Launch)."""
    return _adresse(settings, prefix, {
        "s": scope, "r": release_id, "v": betrachter, "u": lehrer_id,
        "e": int(time.time()) + GUELTIG,
    }, seite)


def _berechtigt(db, daten: dict) -> bool:
    """Gesperrte Konten und Codes, geänderte oder zurückgezogene Ansichten schließen offene Adressen."""
    if "c" not in daten:
        konto = db.execute("SELECT aktiv FROM classroom_lehrer WHERE id=?", (daten["u"],)).fetchone()
        return bool(konto and konto[0])
    code = db.execute("SELECT revoked, expires FROM codes WHERE id=?", (daten["c"],)).fetchone()
    view = public_view(db, "material", daten["p"])
    return bool(code and not code[0] and code[1] >= date.today().isoformat()
                and view and view.revision == daten["n"] and view.rules.learning)


async def inhalt(app, request: Request, prefix: str, ticket: str, pfad: str, settings_fuer_herkunft=None):
    settings = app.state.settings
    if settings.product != "classroom":
        return _fehlt()
    try:
        daten = _ticket_lesen(settings, ticket)
    except (ValueError, KeyError, TypeError):
        daten = None
    if daten is None or ".." in PurePosixPath(pfad).parts or not _berechtigt(app.state.db, daten):
        return _fehlt()
    try:
        data = await run_in_threadpool(_datei, settings, app.state.db, daten, pfad)
    except (OSError, ValueError, ReleaseError):
        return _fehlt()
    if data is None:
        return _fehlt()
    typ = _TYPEN.get(PurePosixPath(pfad).suffix.lower()) or mimetypes.guess_type(pfad)[0] or "application/octet-stream"
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
               "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin"}
    if typ.startswith("text/html"):
        basis = _basis(settings_fuer_herkunft or settings, request, prefix, ticket)
        headers["Content-Security-Policy"] = _csp(basis, pfad)
    elif typ != "application/pdf":
        # Seiten ohne eigene Herkunft dürfen ihre Skripte trotzdem laden.
        headers["Cross-Origin-Resource-Policy"] = "cross-origin"
    return Response(data, media_type=typ, headers=headers)


def register_seiten(app) -> None:
    @app.get("/classroom/seite/{scope}")
    async def _oeffnen(request: Request, scope: str, seite: str = ""):
        settings = app.state.settings
        if settings.product != "classroom" or not KLASSE_RE.fullmatch(scope):
            return _fehlt()
        abgelehnt = _cr_require(request, app)
        if abgelehnt:
            return abgelehnt
        try:
            ziel = await run_in_threadpool(_ziel, settings, scope, seite)
        except (OSError, ReleaseError):
            return _fehlt()
        if ziel is None:
            return _fehlt()
        stand, betrachter = ziel
        adresse = _adresse(settings, "/classroom/inhalt/", {
            "s": scope, "r": stand, "v": betrachter, "u": request.state.lehrer_id,
            "e": int(time.time()) + GUELTIG}, seite)
        if adresse is None:
            return _fehlt("Der Folienbetrachter zu diesem Deck fehlt. Bitte die Klasse erneut veröffentlichen.")
        return RedirectResponse(adresse, status_code=303, headers={"Cache-Control": "no-store"})

    @app.get("/classroom/inhalt/{ticket}/{pfad:path}")
    async def _inhalt(request: Request, ticket: str, pfad: str):
        return await inhalt(app, request, "/classroom/inhalt/", ticket, pfad)
