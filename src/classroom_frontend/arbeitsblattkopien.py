"""Eigene bearbeitbare Kopien von Arbeitsblättern (ohne Rückfluss in die Materialwerkstatt).

Die Kopie startet mit der portablen `.qmd`-Quelle und dem validierten Renderpaket aus dem
aktiven Release. Bearbeitet wird mit dem gemeinsamen `material-editor`-Bundle. Classroom
führt keinen QMD-, MDX- oder Paketcode aus (ADR 0001): Vorschau, Druck und PDF kommen vom
separaten, authentifizierten `material-renderer`-Dienst mit derselben Engine wie der Werkstatt.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from html import escape
from urllib.parse import quote

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

import material_editor
from classroom_core.catalog.release import ReleaseError, release_reader
from classroom_core.catalog.schema_v1 import KLASSE_RE
from classroom_core.view_releases import _selection, read_artifact

from .classroom_konten import _cr_page, _cr_require
from .release_seiten import _fehlt, _material
from .renderer_client import RendererError, render_document

BASIS = "/classroom/blaetter"
# Der Name passt auf die bestehende nginx-Regel für `/classroom-….js`.
BUNDLE = "/classroom-material-editor.js"
MAX_QMD = 512 * 1024      # auch als JSON unter der nginx-Vorgabe von 1 MiB
MAX_RENDERPAKET = 32 * 1024 * 1024
_CSP = ("default-src 'none'; script-src 'none'; img-src data:; font-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
_CSP_DRUCK = _CSP.replace("script-src 'none'", "script-src 'self'")


def _jetzt() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stand(inhalt: bytes) -> str:
    """Kennung der gespeicherten Fassung, damit ein zweiter Tab nichts unbemerkt überschreibt."""
    return hashlib.sha256(inhalt).hexdigest()


def kopierbar(eintrag: dict) -> bool:
    """Nur Blätter mit portabler Quelle und zugehörigem Renderpaket; Folien haben eigene Kopien."""
    quelle = eintrag.get("quelle")
    paket = eintrag.get("renderpaket")
    return (isinstance(quelle, str) and quelle.startswith("lehrkraft/") and quelle.endswith(".qmd")
            and isinstance(paket, str) and paket.startswith("lehrkraft/") and paket.endswith(".render.zip")
            and eintrag.get("kind") == "worksheet")


def _eintraege(settings, klasse: str):
    """(Auswahl, kopierbare Einträge) des aktiven Release."""
    stand = release_reader(settings.release_root).store.state(klasse)["current"]
    if not stand:
        return None, []
    auswahl = _selection(settings.release_root, klasse, "material", stand, True)
    return auswahl, [e for _, e in _material(auswahl[-1].catalog) if kopierbar(e)]


def _titel(eintrag: dict) -> str:
    return eintrag.get("titel") or eintrag.get("name") or "Arbeitsblatt"


def _vorlagen(settings) -> list[tuple[str, str, str]]:
    """(Klasse, Titel, Quelle) aller Arbeitsblätter, die sich kopieren lassen."""
    return sorted({(klasse, _titel(e), e["quelle"])
                   for klasse in release_reader(settings.release_root).scopes() if KLASSE_RE.fullmatch(klasse)
                   for e in _eintraege(settings, klasse)[1]})


def _vorlage(settings, klasse: str, quelle: str) -> tuple[str, bytes, bytes] | None:
    """(Titel, portabler QMD-Text, Renderpaket) aus dem aktiven Release."""
    auswahl, eintraege = _eintraege(settings, klasse)
    eintrag = next((e for e in eintraege if e["quelle"] == quelle), None)
    if eintrag is None:
        return None
    _, directory, _, selected, _, _, envelope = auswahl

    def lesen(pfad: str) -> bytes:
        href = f"{klasse}/{pfad}"
        return read_artifact(directory, selected, href, envelope.artifacts[href])

    daten = lesen(quelle)
    daten.decode("utf-8")      # eine fremd kodierte Datei nicht stillschweigend verändern
    paket = lesen(eintrag["renderpaket"])
    if len(paket) > MAX_RENDERPAKET:
        raise ValueError("Renderpaket ist zu groß.")
    return _titel(eintrag), daten, paket


def _dokument(html: str, kid: int, drucken: bool, warnungen: tuple[str, ...]) -> str:
    """Ergänzt nur Classroom-Werkzeuge; das Blatt-HTML kommt unverändert vom Renderer."""
    css = '<link rel="stylesheet" href="/classroom-blatt-print.css">'
    if "</head>" in html:
        html = html.replace("</head>", css + "</head>", 1)
    else:
        html = css + html
    hinweise = ""
    if warnungen:
        hinweise = ('<aside class="blatt-render-hinweise"><strong>Hinweise zum Online-Rendering:</strong><ul>'
                    + "".join(f"<li>{escape(wert)}</li>" for wert in warnungen) + "</ul></aside>")
    werkzeuge = ""
    if drucken:
        werkzeuge = (f'<nav class="blatt-print-werkzeuge" aria-label="Druckwerkzeuge">'
                     f'<button type="button" data-blatt-drucken>Drucken / als PDF</button> '
                     f'<a href="{BASIS}/{kid}/pdf">PDF herunterladen</a> '
                     f'<a href="{BASIS}/{kid}">Zurück zum Editor</a></nav>'
                     '<script src="/classroom-blatt-print.js"></script>')
    einschub = hinweise + werkzeuge
    if "</body>" in html:
        return html.replace("</body>", einschub + "</body>", 1)
    return html + einschub


def register_blaetter(app) -> None:
    @app.get(BUNDLE)
    def _bundle():
        return Response(material_editor.bundle_path().read_bytes(), media_type="text/javascript; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    def abgelehnt(request):
        if app.state.settings.product != "classroom":
            return _fehlt()
        return _cr_require(request, app)

    def eigene(request, kid: int, spalten: str):
        # `spalten` stammt ausschließlich aus diesem Modul.
        return app.state.db.execute(
            f"SELECT {spalten} FROM classroom_arbeitsblattkopien WHERE id=? AND lehrer=?",
            (kid, request.state.lehrer_id)).fetchone()

    def renderpaket(request, kid: int):
        return app.state.db.execute(
            "SELECT r.inhalt FROM classroom_arbeitsblatt_renderpakete r "
            "JOIN classroom_arbeitsblattkopien k ON k.id=r.kopie_id "
            "WHERE r.kopie_id=? AND k.lehrer=?", (kid, request.state.lehrer_id)).fetchone()

    def renderfehler(request, kid: int, fehler: RendererError):
        body = (f'<h1>Arbeitsblatt konnte nicht gerendert werden</h1><p role="alert">{escape(str(fehler))}</p>'
                f'<p><a href="{BASIS}/{kid}">Zurück zum Editor</a> · <a href="{BASIS}">Alle meine Arbeitsblätter</a></p>')
        return HTMLResponse(_cr_page("Renderfehler", body, request, app), status_code=fehler.status,
                            headers={"Cache-Control": "no-store", "Content-Security-Policy": _CSP})

    def liste(request, meldung: str = ""):
        db, lehrer = app.state.db, request.state.lehrer_id
        teile = ["<h1>Meine Arbeitsblätter</h1><p>Eigene Fassungen veröffentlichter Arbeitsblätter. "
                 "Neue Veröffentlichungen ändern sie nicht; Änderungen fließen nicht in die "
                 "Materialwerkstatt zurück.</p>"]
        if meldung:
            teile.append(f'<p role="alert">{escape(meldung)}</p>')
        zeilen = db.execute("SELECT id,klasse,titel,geaendert FROM classroom_arbeitsblattkopien"
                            " WHERE lehrer=? ORDER BY klasse,titel,id", (lehrer,)).fetchall()
        for kid, klasse, titel, geaendert in zeilen:
            teile.append(
                f'<section><h2>{escape(titel)}</h2><p class="kmeta">{escape(klasse)} · geändert '
                f'{escape(geaendert[:10])}</p><p><a href="{BASIS}/{kid}">Bearbeiten</a> · '
                f'<a href="{BASIS}/{kid}/drucken" target="_blank" rel="noopener">Drucken</a> · '
                f'<a href="{BASIS}/{kid}/pdf">PDF</a> · '
                f'<a href="{BASIS}/{kid}/datei">.qmd herunterladen</a></p>'
                f'<details><summary>Löschen</summary><form method="post" action="{BASIS}/{kid}/loeschen">'
                '<label><input type="checkbox" required> Endgültig löschen</label> '
                '<button type="submit">Löschen</button></form></details></section>')
        if not zeilen:
            teile.append("<p>Noch keine eigene Fassung.</p>")
        teile.append("<h2>Neue Kopie anlegen</h2>")
        try:
            vorlagen = _vorlagen(app.state.settings)
        except (OSError, ReleaseError):
            vorlagen = []
        if not vorlagen:
            teile.append("<p>Zurzeit sind keine Arbeitsblätter mit Quelle und Renderpaket veröffentlicht. "
                         "Die Materialwerkstatt liefert sie beim nächsten Veröffentlichen der Klasse mit.</p>")
        else:
            teile.append("<ul>" + "".join(
                f'<li>{escape(klasse)}: {escape(titel)} <form method="post" action="{BASIS}" class="inline">'
                f'<input type="hidden" name="klasse" value="{escape(klasse)}">'
                f'<input type="hidden" name="quelle" value="{escape(quelle)}">'
                '<button type="submit">Kopie anlegen</button></form></li>'
                for klasse, titel, quelle in vorlagen) + "</ul>")
        return HTMLResponse(_cr_page("Meine Arbeitsblätter", "".join(teile), request, app),
                            status_code=400 if meldung else 200, headers={"Cache-Control": "no-store"})

    @app.get(BASIS)
    def _liste(request: Request):
        return abgelehnt(request) or liste(request)

    @app.post(BASIS)
    async def _anlegen(request: Request):
        if nein := abgelehnt(request):
            return nein
        form = await request.form()
        klasse, quelle = str(form.get("klasse", "")), str(form.get("quelle", ""))
        if not KLASSE_RE.fullmatch(klasse) or not quelle:
            return liste(request, "Ungültige Auswahl.")
        try:
            vorlage = await run_in_threadpool(_vorlage, app.state.settings, klasse, quelle)
        except (OSError, ReleaseError, ValueError, KeyError):
            vorlage = None
        if vorlage is None:
            return liste(request, "Dieses Arbeitsblatt ist nicht mehr veröffentlicht oder unvollständig.")
        titel, inhalt, paket = vorlage
        if len(inhalt) > MAX_QMD:
            return liste(request, "Dieses Arbeitsblatt ist zu groß für eine eigene Kopie.")
        jetzt = _jetzt()
        with app.state.db:
            kid = app.state.db.execute(
                "INSERT INTO classroom_arbeitsblattkopien(lehrer,klasse,titel,vorlage,inhalt,erstellt,geaendert)"
                " VALUES (?,?,?,?,?,?,?)",
                (request.state.lehrer_id, klasse, titel, quelle, inhalt, jetzt, jetzt)).lastrowid
            app.state.db.execute("INSERT INTO classroom_arbeitsblatt_renderpakete(kopie_id,inhalt) VALUES (?,?)",
                                 (kid, paket))
        return RedirectResponse(f"{BASIS}/{kid}", status_code=303)

    @app.get(BASIS + "/{kid}")
    def _editor(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        zeile = eigene(request, kid, "titel,inhalt")
        if not zeile:
            return _fehlt()
        titel, inhalt = zeile[0], zeile[1].decode("utf-8")
        daten = json.dumps({"id": kid, "titel": titel, "inhalt": inhalt,
                            "stand": _stand(zeile[1]), "bundle": f"{BUNDLE}?v={material_editor.bundle_version()}"},
                           ensure_ascii=False).replace("<", "\\u003c")
        body = (f'<h1>{escape(titel)}</h1><p class="kmeta">Eigene Kopie · gespeichert in Classroom · '
                'kein Rückfluss in die Materialwerkstatt</p>'
                '<div class="blatt-werkzeuge"><button type="button" data-blatt-speichern>Speichern (Strg+S)</button> '
                '<button type="button" data-blatt-shortcuts>Shortcuts</button> '
                '<button type="button" data-blatt-vorschau>Vorschau</button> '
                f'<a href="{BASIS}/{kid}/drucken" target="_blank" rel="noopener">Drucken</a> '
                f'<a href="{BASIS}/{kid}/pdf">PDF</a> '
                f'<a href="{BASIS}/{kid}/datei">.qmd herunterladen</a> '
                f'<a href="{BASIS}">Alle meine Arbeitsblätter</a></div>'
                '<p class="kmeta"><span id="blatt-status" role="status"></span> <span id="blatt-statistik"></span></p>'
                '<div class="blatt-arbeitsflaeche"><div id="blatt-editor"></div>'
                '<div id="blatt-vorschau" hidden><iframe title="Gerenderte Vorschau" sandbox="allow-same-origin"></iframe></div></div>'
                '<dialog id="blatt-shortcuts" aria-label="Shortcut-Katalog">'
                '<div class="blatt-dialogkopf"><h2>Shortcuts</h2>'
                '<button type="button" data-shortcuts-schliessen>Schließen</button></div>'
                '<div class="shortcuts-body">'
                '<input type="search" data-shortcuts-suche placeholder="Shortcut suchen …" aria-label="Shortcut suchen">'
                '<div data-shortcuts-chips class="blatt-chips"></div>'
                '<div data-shortcuts-liste></div></div></dialog>'
                f'<script type="application/json" id="blatt-daten">{daten}</script>'
                '<script type="module" src="/classroom-blatt-editor.js"></script>')
        return HTMLResponse(_cr_page(titel, body, request, app), headers={"Cache-Control": "no-store"})

    @app.post(BASIS + "/{kid}")
    async def _speichern(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        if not eigene(request, kid, "1"):
            return JSONResponse({"detail": "Diese Kopie gibt es nicht mehr."}, status_code=404)
        koerper = bytearray()
        async for teil in request.stream():
            koerper += teil
            if len(koerper) > 2 * MAX_QMD + 4096:
                return JSONResponse({"detail": "Die Fassung ist zu groß."}, status_code=413)
        try:
            daten = json.loads(koerper)
            inhalt, stand = daten["inhalt"].encode("utf-8"), daten["stand"]
        except (ValueError, KeyError, TypeError, AttributeError):
            return JSONResponse({"detail": "Ungültige Anfrage."}, status_code=400)
        if len(inhalt) > MAX_QMD:
            return JSONResponse({"detail": "Die Fassung ist zu groß."}, status_code=413)
        with app.state.db:
            zeile = eigene(request, kid, "inhalt")
            if zeile and _stand(zeile[0]) == stand:
                app.state.db.execute("UPDATE classroom_arbeitsblattkopien SET inhalt=?, geaendert=? WHERE id=?",
                                     (inhalt, _jetzt(), kid))
        if not zeile:
            return JSONResponse({"detail": "Diese Kopie gibt es nicht mehr."}, status_code=404)
        if _stand(zeile[0]) != stand:
            return JSONResponse({"detail": "Nicht gespeichert: Die Kopie wurde inzwischen an anderer Stelle geändert. "
                                           "Sichere deinen Text und lade die Seite neu."}, status_code=409)
        return JSONResponse({"stand": _stand(inhalt)}, headers={"Cache-Control": "no-store"})

    async def _render_html(request: Request, kid: int, drucken: bool):
        if nein := abgelehnt(request):
            return nein
        zeile = eigene(request, kid, "titel,inhalt")
        if not zeile:
            return _fehlt()
        paket = renderpaket(request, kid)
        if not paket:
            return renderfehler(request, kid, RendererError(
                "Für diese ältere Kopie fehlt das Renderpaket. Lege nach dem nächsten Veröffentlichen eine neue Kopie an.", 409))
        try:
            rendered = await run_in_threadpool(render_document, app.state.settings, bytes(paket[0]),
                                               zeile[1].decode("utf-8"), "html")
        except (RendererError, UnicodeDecodeError) as error:
            return renderfehler(request, kid, error if isinstance(error, RendererError) else RendererError(
                "Der gespeicherte Quelltext ist nicht gültiges UTF-8.", 422))
        return HTMLResponse(_dokument(rendered.content, kid, drucken, rendered.warnings),
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                     "Referrer-Policy": "no-referrer",
                                     "Content-Security-Policy": _CSP_DRUCK if drucken else _CSP})

    @app.get(BASIS + "/{kid}/vorschau")
    async def _vorschau(request: Request, kid: int):
        return await _render_html(request, kid, False)

    @app.get(BASIS + "/{kid}/drucken")
    async def _drucken(request: Request, kid: int):
        return await _render_html(request, kid, True)

    @app.get(BASIS + "/{kid}/pdf")
    async def _pdf(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        zeile = eigene(request, kid, "titel,inhalt")
        if not zeile:
            return _fehlt()
        paket = renderpaket(request, kid)
        if not paket:
            return renderfehler(request, kid, RendererError(
                "Für diese ältere Kopie fehlt das Renderpaket. Lege nach dem nächsten Veröffentlichen eine neue Kopie an.", 409))
        try:
            rendered = await run_in_threadpool(render_document, app.state.settings, bytes(paket[0]),
                                               zeile[1].decode("utf-8"), "pdf")
        except (RendererError, UnicodeDecodeError) as error:
            return renderfehler(request, kid, error if isinstance(error, RendererError) else RendererError(
                "Der gespeicherte Quelltext ist nicht gültiges UTF-8.", 422))
        return Response(rendered.content, media_type="application/pdf", headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(zeile[0], safe='')}.pdf"})

    @app.get(BASIS + "/{kid}/datei")
    def _herunterladen(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        zeile = eigene(request, kid, "titel,inhalt")
        if not zeile:
            return _fehlt()
        return Response(zeile[1], media_type="text/markdown; charset=utf-8", headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(zeile[0], safe='')}.qmd"})

    @app.post(BASIS + "/{kid}/loeschen")
    def _loeschen(request: Request, kid: int):
        if nein := abgelehnt(request):
            return nein
        with app.state.db:
            if not eigene(request, kid, "1"):
                return _fehlt()
            app.state.db.execute("DELETE FROM classroom_arbeitsblatt_renderpakete WHERE kopie_id=?", (kid,))
            app.state.db.execute("DELETE FROM classroom_arbeitsblattkopien WHERE id=? AND lehrer=?",
                                 (kid, request.state.lehrer_id))
        return RedirectResponse(BASIS, status_code=303)
