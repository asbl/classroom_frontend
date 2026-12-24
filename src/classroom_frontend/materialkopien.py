"""Eigene Fassungen veröffentlichter Präsentationen: anlegen, im Folienbetrachter bearbeiten, speichern.

Die Kopie ist ein vollständiges Excalidraw-Deck in der Datenbank. Spätere Veröffentlichungen ändern sie
nicht, und nichts fließt in die Materialwerkstatt zurück. Geöffnet wird sie wie andere Seiten aus
Releases über eine befristete, signierte Adresse; nur diese Adresse darf sie auch speichern.
"""

import json
import time
from datetime import datetime, timezone
from html import escape
from urllib.parse import quote

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse, Response

from classroom_core.catalog.release import ReleaseError, release_reader
from classroom_core.catalog.schema_v1 import KLASSE_RE
from classroom_core.view_releases import _selection, read_artifact

from .classroom_konten import _cr_page, _cr_require
from .release_seiten import (GUELTIG, KOPIE_DECK, _adresse, _berechtigt, _fehlt, _material, _ticket_lesen)

MAX_DECK = 20 * 1024 * 1024
BASIS = "/classroom/kopien"
# Relativ zu viewer/excalideck/index.html: beide liegen direkt unter dem Ticket.
_SEITE = f"viewer/excalideck/index.html?deck=../../{KOPIE_DECK}&save=../../speichern&entwurf="
_ZU_GROSS = f"Das Deck ist größer als {MAX_DECK // 1024 // 1024} MB."


def _jetzt() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _deck(daten: bytes) -> bytes:
    """Nur vollständige Excalidraw-Szenen speichern; sonst ließe sich die Kopie nicht mehr öffnen."""
    if len(daten) > MAX_DECK:
        raise ValueError(_ZU_GROSS)
    try:
        szene = json.loads(daten)
    except (ValueError, RecursionError):
        szene = None
    if not (isinstance(szene, dict) and szene.get("type") == "excalidraw" and isinstance(szene.get("elements"), list)):
        raise ValueError("Keine Excalidraw-Datei.")
    return daten


def _vorlagen(settings):
    """Alle veröffentlichten Präsentationen mit Deck: (Klasse, Stand, Einsatz, Manifesteintrag, Betrachter)."""
    reader = release_reader(settings.release_root)
    for scope in reader.scopes():
        if not KLASSE_RE.fullmatch(scope):
            continue
        stand = reader.store.state(scope)["current"]
        if not stand:
            continue
        *_, envelope = _selection(settings.release_root, scope, "material", stand, True)
        for p, eintrag in _material(envelope.catalog):
            summe = (envelope.catalog.version_of(p).props.get("hashes") or {}).get("viewer")
            if eintrag.get("kind") == "presentation" and eintrag.get("deck") and summe:
                yield scope, stand, p, eintrag, summe


def _vorlage(settings, klasse: str, deck: str):
    """(Titel, Deck, Betrachter) der freigegebenen Präsentation oder None."""
    for scope, stand, _, eintrag, summe in _vorlagen(settings):
        if scope == klasse and eintrag["deck"] == deck:
            _, directory, _, selected, _, _, envelope = _selection(
                settings.release_root, scope, "material", stand, True)
            href = f"{scope}/{deck}"
            titel = eintrag.get("titel") or eintrag.get("name") or "Präsentation"
            return titel, read_artifact(directory, selected, href, envelope.artifacts[href]), summe
    return None


def _seite(app, request, meldung: str = ""):
    db, lehrer = app.state.db, request.state.lehrer_id
    teile = ["<h1>Meine Folien</h1><p>Eigene Fassungen veröffentlichter Präsentationen. Neue Veröffentlichungen "
             "ändern sie nicht.</p>"]
    if meldung:
        teile.append(f'<p role="alert">{escape(meldung)}</p>')
    zeilen = db.execute("SELECT id,klasse,titel,geaendert FROM classroom_materialkopien WHERE lehrer=?"
                        " ORDER BY klasse,titel,id", (lehrer,)).fetchall()
    for kid, klasse, titel, geaendert in zeilen:
        teile.append(
            f'<section><h2>{escape(titel)}</h2><p class="kmeta">{escape(klasse)} · geändert {escape(geaendert[:10])}</p>'
            f'<p><a href="{BASIS}/{kid}/oeffnen" target="_blank" rel="noopener">Bearbeiten und präsentieren ↗</a> · '
            f'<a href="{BASIS}/{kid}/datei">Herunterladen</a></p>'
            f'<details><summary>Ersetzen oder löschen</summary>'
            f'<form method="post" action="{BASIS}/{kid}/datei" enctype="multipart/form-data">'
            f'<label>Deck-Datei (.excalidraw) <input type="file" name="datei" accept=".excalidraw" required></label> '
            f'<button type="submit">Fassung ersetzen</button></form>'
            f'<form method="post" action="{BASIS}/{kid}/loeschen"><label><input type="checkbox" required> '
            f'Endgültig löschen</label> <button type="submit">Löschen</button></form></details></section>')
    if not zeilen:
        teile.append("<p>Noch keine eigene Fassung.</p>")
    teile.append("<h2>Neue Kopie anlegen</h2>")
    try:
        vorlagen = sorted({(scope, e.get("titel") or e.get("name") or "Präsentation", e["deck"])
                           for scope, _, _, e, _ in _vorlagen(app.state.settings)})
    except (OSError, ReleaseError):
        vorlagen = []
    if not vorlagen:
        teile.append("<p>Zurzeit sind keine Präsentationen mit bearbeitbarem Deck veröffentlicht.</p>")
    else:
        teile.append("<ul>" + "".join(
            f'<li>{escape(scope)}: {escape(titel)} <form method="post" action="{BASIS}" class="inline">'
            f'<input type="hidden" name="klasse" value="{escape(scope)}">'
            f'<input type="hidden" name="deck" value="{escape(deck)}">'
            f'<button type="submit">Kopie anlegen</button></form></li>' for scope, titel, deck in vorlagen) + "</ul>")
    return Response(_cr_page("Meine Folien", "".join(teile), request, app), media_type="text/html; charset=utf-8",
                    status_code=400 if meldung else 200, headers={"Cache-Control": "no-store"})


def register_kopien(app) -> None:
    def abgelehnt(request):
        if app.state.settings.product != "classroom":
            return _fehlt()
        return _cr_require(request, app)

    def eigene(request, kid: int, spalten: str):
        # `spalten` stammt ausschließlich aus diesem Modul.
        return app.state.db.execute(f"SELECT {spalten} FROM classroom_materialkopien WHERE id=? AND lehrer=?",
                                    (kid, request.state.lehrer_id)).fetchone()

    def ersetzen(kid: int, lehrer: int, daten: bytes) -> bool:
        with app.state.db:
            return bool(app.state.db.execute(
                "UPDATE classroom_materialkopien SET inhalt=?, geaendert=? WHERE id=? AND lehrer=?",
                (daten, _jetzt(), kid, lehrer)).rowcount)

    @app.get(BASIS)
    def _liste(request: Request):
        return abgelehnt(request) or _seite(app, request)

    @app.post(BASIS)
    async def _anlegen(request: Request):
        if nein := abgelehnt(request):
            return nein
        form = await request.form()
        klasse, deck = str(form.get("klasse", "")), str(form.get("deck", ""))
        try:
            vorlage = await run_in_threadpool(_vorlage, app.state.settings, klasse, deck)
            if vorlage is None:
                return _seite(app, request, "Diese Präsentation ist nicht mehr veröffentlicht.")
            titel, daten, summe = vorlage
            _deck(daten)
        except ValueError as fehler:
            return _seite(app, request, str(fehler))
        except (OSError, ReleaseError):
            return _seite(app, request, "Die Vorlage lässt sich gerade nicht lesen.")
        jetzt = _jetzt()
        with app.state.db:
            app.state.db.execute(
                "INSERT INTO classroom_materialkopien(lehrer,klasse,titel,betrachter,inhalt,erstellt,geaendert)"
                " VALUES (?,?,?,?,?,?,?)", (request.state.lehrer_id, klasse, titel, summe, daten, jetzt, jetzt))
        return RedirectResponse(BASIS, status_code=303)

    @app.get(BASIS + "/{kid}/oeffnen")
    def _oeffnen(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        zeile = eigene(request, kid, "betrachter")
        if not zeile:
            return _fehlt()
        adresse = _adresse(app.state.settings, "/classroom/inhalt/", {
            "v": zeile[0], "m": kid, "u": request.state.lehrer_id, "e": int(time.time()) + GUELTIG}, f"{_SEITE}{kid}")
        if adresse is None:
            return _fehlt("Der Folienbetrachter fehlt. Bitte die Klasse erneut veröffentlichen "
                          "oder die Kopie herunterladen.")
        # _adresse kodiert nur den Pfad; die Abfrage enthält ausschließlich feste, sichere Zeichen.
        return RedirectResponse(adresse, status_code=303, headers={"Cache-Control": "no-store"})

    @app.get(BASIS + "/{kid}/datei")
    def _herunterladen(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        zeile = eigene(request, kid, "titel,inhalt")
        if not zeile:
            return _fehlt()
        return Response(zeile[1], media_type="application/json", headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(zeile[0], safe='')}.excalidraw"})

    @app.post(BASIS + "/{kid}/datei")
    async def _hochladen(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        if not eigene(request, kid, "1"):
            return _fehlt()
        datei = (await request.form()).get("datei")
        try:
            if not hasattr(datei, "read"):
                raise ValueError("Keine Datei ausgewählt.")
            daten = _deck(await datei.read(MAX_DECK + 1))
        except ValueError as fehler:
            return _seite(app, request, str(fehler))
        ersetzen(kid, request.state.lehrer_id, daten)
        return RedirectResponse(BASIS, status_code=303)

    @app.post(BASIS + "/{kid}/loeschen")
    def _loeschen(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        with app.state.db:
            app.state.db.execute("DELETE FROM classroom_materialkopien WHERE id=? AND lehrer=?",
                                 (kid, request.state.lehrer_id))
        return RedirectResponse(BASIS, status_code=303)

    @app.post("/classroom/inhalt/{ticket}/speichern")
    async def _speichern(request: Request, ticket: str):
        """Speichern aus dem Betrachter. Die Seite hat keine Sitzung; das Ticket nennt genau eine Kopie."""
        try:
            daten = _ticket_lesen(app.state.settings, ticket)
        except (ValueError, KeyError, TypeError):
            daten = None
        if app.state.settings.product != "classroom" or not daten or "m" not in daten \
                or not _berechtigt(app.state.db, daten):
            return _fehlt("Die Adresse ist abgelaufen. Bitte die Kopie neu öffnen.")
        koerper = bytearray()
        async for teil in request.stream():
            koerper += teil
            if len(koerper) > MAX_DECK:
                return JSONResponse({"detail": _ZU_GROSS}, status_code=413)
        try:
            deck = _deck(bytes(koerper))
        except ValueError as fehler:
            return JSONResponse({"detail": str(fehler)}, status_code=400)
        if not ersetzen(daten["m"], daten["u"], deck):
            return _fehlt()
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
