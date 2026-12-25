"""Eigenständige Seite für Kompetenztests: Vorschau im Katalog und Position in Aufträgen.

Die Materialansicht bindet dieselbe Oberfläche (static/classroom-test.js) direkt ein und speichert
dort über den Lerncode. Die eigenständige Seite akzeptiert nur ein Classroom-Ticket mit passender
Auftragsposition oder eine angemeldete Lehrkraft; sie ist kein öffentlicher Auswertungsendpunkt.
"""

import json
import re
from datetime import date
from html import escape
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response

from classroom_core.classroom_basis import (
    SECURITY_HEADERS,
    ClassroomError,
    asset_version,
    get_auftrag,
    get_pseudonym_id,
    put_fortschritt,
    position_href,
    position_url,
    _token_aus_request,
)
from classroom_core.kompetenztest import TestFehler, anfrage, lade_test, test_bytes
from classroom_core.kompetenztest_attempts import freigabe_aus_query, start_versuch, wert_versuch
from classroom_core.kompetenztest_ergebnisse import merken

from .classroom_katalog import app_stufe

MAX_BODY = 64 * 1024
_SEITE = re.compile(r"/classroom/test/([a-z0-9-]+)/([a-z0-9-]+)")


def _laden(settings, klasse, name):
    data = test_bytes(settings, klasse, name)
    try:
        return (lade_test(data), data) if data is not None else None
    except TestFehler:
        return None


def kompetenztitel(settings, position: dict) -> dict[str, str]:
    """{Kennung: Titel} des Tests einer Auftragsposition; leer, wenn er nicht mehr verfügbar ist."""
    treffer = _SEITE.fullmatch(urlsplit(position_url(position)).path)
    geladen = _laden(settings, *treffer.groups()) if treffer else None
    return {k.id: k.titel for k in geladen[0].kompetenzen} if geladen else {}


def _seite(titel: str) -> HTMLResponse:
    version = asset_version()
    return HTMLResponse(f"""<!doctype html>
<html lang="de"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{escape(titel)} · Kompetenztest</title>
<link rel="stylesheet" href="/classroom-test.css?v={version}">
</head><body class="kt-seite">
<main><h1>{escape(titel)}</h1><div id="kompetenztest"></div></main>
<noscript>Bitte aktiviere JavaScript für den Test.</noscript>
<script defer src="/classroom-test.js?v={version}"></script>
</body></html>""")


def _fehler(request: Request, status: int, detail: str):
    if request.method == "GET":
        return HTMLResponse(escape(detail), status_code=status, headers=SECURITY_HEADERS)
    return JSONResponse({"detail": detail}, status_code=status, headers=SECURITY_HEADERS)


def _cr_kontext(app, request: Request, test, klasse: str, name: str):
    """Prüft Ticket, Pseudonym, Position und die vollständige Material-Query."""
    try:
        ticket = _token_aus_request(request, app.state.settings)
        auftrag = get_auftrag(app.state.db, ticket["a"])
        pid = get_pseudonym_id(app.state.db, ticket["a"], ticket["p"], quelle=ticket["q"])
        query = parse_qsl(request.url.query, keep_blank_values=True)
        pos_werte = [wert for schluessel, wert in query if schluessel == "pos"]
        pos_text = pos_werte[0] if len(pos_werte) == 1 else ""
        if (not auftrag or auftrag["expires"] < date.today().isoformat() or pid is None
                or not pos_text.isascii() or not pos_text.isdigit()):
            raise ClassroomError(403, "Testzugang ungültig.")
        pos = int(pos_text)
        if not 0 <= pos < len(auftrag["positionen"]):
            raise ClassroomError(403, "Testzugang ungültig.")
        position = auftrag["positionen"][pos]
        ziel = urlsplit(position_url(position))
        material_query = [(schluessel, wert) for schluessel, wert in query if schluessel != "pos"]
        href = request.url.path + (("?" + urlencode(material_query)) if material_query else "")
        if ziel.path != f"/classroom/test/{klasse}/{name}" or not position_href(position, href):
            raise ClassroomError(403, "Testzugang ungültig.")
        erlaubt = freigabe_aus_query(test, ziel.query)
        return f"cr:{ticket['a']}:{pid}:{pos}", erlaubt
    except ClassroomError:
        raise
    except (ValueError, TypeError, KeyError, IndexError):
        raise ClassroomError(403, "Testzugang ungültig.") from None


def _kontext(app, request: Request, test, data: bytes, klasse: str, name: str):
    if request.headers.get("Authorization") or request.headers.get("X-CR-Token"):
        try:
            owner, erlaubt = _cr_kontext(app, request, test, klasse, name)
            return owner, erlaubt, None
        except ClassroomError as error:
            return None, None, _fehler(request, error.status, error.code)
    # Katalog-Vorschau für Lehrkräfte; Schüler kommen mit Ticket und Positionsangabe herein.
    from .classroom_konten import _cr_require
    denied = _cr_require(request, app)
    if denied:
        return None, None, denied
    return f"teacher:{request.state.lehrer_id}:{klasse}/{name}", None, None


def _uebungslinks(webroot, result: dict) -> dict:
    """Verweise auf Lernapps in Links des App-Katalogs auflösen; was dort fehlt, entfällt."""
    for kompetenz in result["kompetenzen"]:
        ueben = kompetenz.pop("ueben", None)
        ziel = app_stufe(webroot, ueben["app"], ueben["modus"], str(ueben["stufe"])) if ueben else None
        if ziel:
            kompetenz["ueben"] = ziel
    return result


def _auftrag_werten(db, owner: str, result: dict) -> dict:
    """Punkte je Kompetenz merken. Diagnoseaufträge: Der Server speichert den ersten Versuch selbst und nennt keine Lösungen."""
    _, auftrag, pid, pos = owner.split(":")
    if not get_auftrag(db, int(auftrag))["positionen"][int(pos)].get("diagnose"):
        merken(db, int(pid), int(pos), result)
        return result
    ok, n = result["richtig"], result["gesamt"]
    put_fortschritt(db, int(pid), int(pos), "erledigt",
                    {"bearbeitet": n, "geloest": ok, "selbst": ok, "falsch": n - ok}, runde="diagnose")
    # Fehlernamen und kanonische Fehler-IDs nur in der Runde ablegen: Den Fortschritt kann das Kind selbst abrufen.
    fehler = [f for k in result["kompetenzen"] for a in k["aufgaben"] for f in a.pop("fehler", [])]
    fehler_ids = [fid for k in result["kompetenzen"] for a in k["aufgaben"] for fid in a.pop("fehler_ids", [])]
    with db:
        db.execute("UPDATE classroom_runden SET daten=json_set(daten,'$.fehler',json(?),'$.fehler_ids',json(?))"
                   " WHERE pseudonym_id=? AND pos=? AND runde='diagnose' AND json_type(daten,'$.fehler') IS NULL",
                   (json.dumps(fehler, ensure_ascii=False), json.dumps(fehler_ids, ensure_ascii=False), int(pid), int(pos)))
    for kompetenz in result["kompetenzen"]:
        kompetenz.pop("tipp", None)
        kompetenz.pop("ueben", None)
        for aufgabe in kompetenz["aufgaben"]:
            aufgabe["loesung"] = []
            aufgabe.pop("hinweise", None)
            aufgabe.pop("erklaerung", None)
    return result


def registrieren(app) -> None:
    # Die JSON-Datei enthält die Lösungen und wird nie direkt ausgeliefert, auch nicht aus dem Webroot.
    @app.get("/{klasse}/tests/{datei}")
    async def _datei(klasse: str, datei: str):
        return Response(status_code=404)

    @app.get("/classroom/test/{klasse}/{name}")
    async def _anzeigen(request: Request, klasse: str, name: str):
        geladen = await run_in_threadpool(_laden, app.state.settings, klasse, name)
        if not geladen:
            return HTMLResponse("Test nicht verfügbar.", status_code=404)
        test, _ = geladen
        # Nur die Hülle ist öffentlich: Das Ticket steht im Fragment und erreicht diesen GET nicht.
        # Aufgaben und Auswertung werden ausschließlich im folgenden POST autorisiert.
        return _seite(test.titel)

    @app.post("/classroom/test/{klasse}/{name}")
    async def _bearbeiten(request: Request, klasse: str, name: str):
        geladen = await run_in_threadpool(_laden, app.state.settings, klasse, name)
        if not geladen:
            return JSONResponse({"detail": "Test nicht verfügbar."}, status_code=404, headers=SECURITY_HEADERS)
        test, data = geladen
        owner, erlaubt, denied = _kontext(app, request, test, data, klasse, name)
        if denied:
            return denied
        raw = b""
        async for block in request.stream():
            raw += block
            if len(raw) > MAX_BODY:
                return JSONResponse({"detail": "Anfrage ist zu groß."}, status_code=413, headers=SECURITY_HEADERS)
        try:
            kennungen, attempt, antworten = anfrage(json.loads(raw))
            if antworten is None:
                if attempt is not None:
                    raise TestFehler("Ungültiger Testversuch.")
                result = start_versuch(app.state.db, test, data, kennungen, owner, erlaubt)
            else:
                if attempt is None:
                    raise TestFehler("Testversuch fehlt.")
                result, _ = wert_versuch(app.state.db, test, data, kennungen, attempt, antworten, owner, erlaubt)
                if owner.startswith("cr:"):
                    result = _auftrag_werten(app.state.db, owner, result)
                result = _uebungslinks(app.state.settings.webroot, result)
        except TestFehler as error:
            status = 403 if "nicht freigegeben" in str(error) or "Kompetenzauswahl" in str(error) else 400
            return JSONResponse({"detail": str(error)}, status_code=status, headers=SECURITY_HEADERS)
        except (ValueError, RecursionError):
            return JSONResponse({"detail": "Ungültige Anfrage."}, status_code=400, headers=SECURITY_HEADERS)
        return JSONResponse(result, headers=SECURITY_HEADERS)
