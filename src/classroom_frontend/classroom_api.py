from __future__ import annotations

import sqlite3
from datetime import date
from fastapi import Request
from fastapi.responses import JSONResponse
from classroom_core import anmeldebremse
from classroom_core.config import Settings
from classroom_core.feedback import GRUENDE
from classroom_core.stats import ERR_RE
from classroom_core.classroom_basis import (
    ClassroomError,
    LOG,
    MAX_PSEUDONYM,
    MAX_ZAEHLER,
    PSEUDONYM_RE,
    SECURITY_HEADERS,
    STATUS_WERTE,
    ZAEHLER_KEYS,
    _token_aus_request,
    get_auftrag,
    get_auftrag_by_code,
    get_fortschritt,
    get_pseudonym_id,
    make_token,
    put_fortschritt,
    rueckkehrcode,
    rueckkehrcode_ok,
    token_ablauf,
    upsert_pseudonym,
)
from .classroom_katalog import position_url


def auftrag_public(auftrag: dict) -> dict:
    """Auftrag-View für Schüler:innen: URLs fertig gebaut, kein code_hash."""
    return {"id": auftrag["id"], "titel": auftrag["titel"], "modus": auftrag["modus"],
            "expires": auftrag["expires"],
            "positionen": [{"titel": p["titel"], "href": position_url(p)} for p in auftrag["positionen"]]}


# ---------------------------------------------------------------- API: Schüler

def _rueckkehr(settings: Settings, auftrag_id: int, pseudonym: str, quelle: str) -> dict:
    """Nur frei gewählte Kürzel brauchen einen Rückkehrcode; Gruppe und Moodle weisen die Person selbst aus."""
    return {"rueckkehrcode": rueckkehrcode(settings, auftrag_id, pseudonym)} if quelle == "code" else {}


def _kuerzel_vergeben(app, auftrag_id: int, pseudonym: str, eingabe: str) -> JSONResponse | None:
    """Ein vergebenes Kürzel öffnet nur, wer seinen Rückkehrcode kennt. None bei richtigem Code."""
    versuch = anmeldebremse.kuerzel(app, auftrag_id, pseudonym)
    if warten := versuch.wartezeit():
        return JSONResponse({"detail": "Zu viele falsche Rückkehrcodes. Bitte warte kurz.", "vergeben": True},
                            status_code=429, headers={**SECURITY_HEADERS, "Retry-After": str(warten)})
    if rueckkehrcode_ok(app.state.settings, auftrag_id, pseudonym, eingabe):
        versuch.erfolg()
        return None
    if eingabe:
        versuch.fehlschlag()
    text = ("Dieser Rückkehrcode stimmt nicht. Frag deine Lehrkraft oder nimm ein anderes Kürzel." if eingabe else
            "Dieses Kürzel gibt es schon. Bist du das? Dann gib deinen Rückkehrcode ein. Sonst nimm ein anderes Kürzel.")
    return JSONResponse({"detail": text, "vergeben": True}, status_code=409, headers=SECURITY_HEADERS)


async def api_beitreten(request: Request, app) -> JSONResponse:
    """Beitritt mit Auftragscode und wahlweise Kürzel oder persönlichem Gruppencode.
    Bei einer Gruppenbindung legt ausschließlich der Server das Kürzel fest.
    Rate-Limit je IP gegen Erraten des 6-stelligen Codes; bei unbekanntem/abgelaufenem Code
    immer dieselbe 404-Antwort (kein Oracle)."""
    settings: Settings = app.state.settings
    db: sqlite3.Connection = app.state.db
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        return JSONResponse({"detail": "Body ist kein JSON."}, status_code=400, headers=SECURITY_HEADERS)
    if not isinstance(body, dict):
        return JSONResponse({"detail": "JSON-Objekt erwartet."}, status_code=400, headers=SECURITY_HEADERS)
    versuch = anmeldebremse.beitritt(app, request)
    warten = versuch.wartezeit()
    if warten:
        return JSONResponse({"detail": "Zu viele Versuche. Warte ein paar Minuten und versuche es dann noch einmal."}, status_code=429,
                            headers={**SECURITY_HEADERS, "Retry-After": str(warten)})
    code = str(body.get("code") or "")
    pseudonym = str(body.get("pseudonym") or "").strip()
    auftrag = get_auftrag_by_code(db, settings, code)
    if not auftrag or auftrag["modus"] == "lti" or auftrag["expires"] < date.today().isoformat():
        versuch.fehlschlag()
        return JSONResponse({"detail": "Diesen Code gibt es nicht oder er ist abgelaufen. Prüfe die Eingabe oder frag deine Lehrkraft."}, status_code=404,
                            headers=SECURITY_HEADERS)
    personal = str(body.get("teilnehmercode") or "")
    if db.execute("SELECT 1 FROM classroom_gruppenauftraege WHERE auftrag=?", (auftrag["id"],)).fetchone():
        from classroom_core.gruppen import beitreten
        try:
            pid, pseudonym, subject = beitreten(db, settings, auftrag["id"], personal)
        except ClassroomError as error:
            if personal:
                versuch.fehlschlag()
            return JSONResponse({"detail": error.code, "gruppe": True}, status_code=403, headers=SECURITY_HEADERS)
        quelle = "gruppe"
    else:
        if personal or not (1 <= len(pseudonym) <= MAX_PSEUDONYM) or not PSEUDONYM_RE.fullmatch(pseudonym):
            return JSONResponse({"detail": f"Bitte ein Kürzel mit 1–{MAX_PSEUDONYM} Zeichen eingeben. "
                                 "Keinen echten Namen und keinen Code verwenden."},
                                status_code=400, headers=SECURITY_HEADERS)
        quelle = "code"
        subject = pseudonym
        if get_pseudonym_id(db, auftrag["id"], pseudonym, quelle) is not None:
            if abgelehnt := _kuerzel_vergeben(app, auftrag["id"], pseudonym, str(body.get("rueckkehrcode") or "")):
                return abgelehnt
        pid = upsert_pseudonym(db, auftrag["id"], pseudonym, quelle)
    versuch.erfolg()
    token = make_token(settings, auftrag["id"], subject, token_ablauf(settings, auftrag["expires"]), quelle)
    LOG.info("classroom beitritt: auftrag=%d pseudonym_id=%d quelle=%s", auftrag["id"], pid, quelle)
    return JSONResponse({"token": token, "pseudonym": pseudonym, "quelle": quelle, "auftrag": auftrag_public(auftrag),
                         **_rueckkehr(settings, auftrag["id"], pseudonym, quelle),
                         "fortschritt": get_fortschritt(db, pid)},
                        headers=SECURITY_HEADERS)


def _auftrag_und_pseudonym(request: Request, settings: Settings, db: sqlite3.Connection) -> tuple[dict, int]:
    """Ticket prüfen, Auftrag laden (Ablauf checken), Pseudonym-ID auflösen."""
    data = _token_aus_request(request, settings)
    auftrag = get_auftrag(db, data["a"])
    if not auftrag or auftrag["expires"] < date.today().isoformat():
        raise ClassroomError(410, "auftrag abgelaufen")
    pid = get_pseudonym_id(db, auftrag["id"], data["p"], data["q"])
    if pid is None:
        raise ClassroomError(401, "pseudonym unbekannt")
    return auftrag, pid


async def api_auftrag(request: Request, settings: Settings, db: sqlite3.Connection) -> JSONResponse:
    """GET /api/classroom/auftrag (Bearer cr-Ticket) — eigener Auftrag + eigener Fortschritt."""
    try:
        auftrag, pid = _auftrag_und_pseudonym(request, settings, db)
    except ClassroomError as e:
        return JSONResponse({"detail": e.code}, status_code=e.status, headers=SECURITY_HEADERS)
    ticket = _token_aus_request(request, settings)
    row = db.execute("SELECT pseudonym FROM classroom_pseudonyme WHERE id=?", (pid,)).fetchone()
    if not row:
        return JSONResponse({"detail": "Zugang abgelaufen."}, status_code=401, headers=SECURITY_HEADERS)
    return JSONResponse({"pseudonym": row[0], "quelle": ticket["q"],
                         **_rueckkehr(settings, auftrag["id"], row[0], ticket["q"]),
                         "auftrag": auftrag_public(auftrag),
                         "fortschritt": get_fortschritt(db, pid)},
                        headers=SECURITY_HEADERS)


async def api_fortschritt_get(request: Request, settings: Settings, db: sqlite3.Connection) -> JSONResponse:
    try:
        auftrag, pid = _auftrag_und_pseudonym(request, settings, db)
    except ClassroomError as e:
        return JSONResponse({"detail": e.code}, status_code=e.status, headers=SECURITY_HEADERS)
    return JSONResponse({"fortschritt": get_fortschritt(db, pid)}, headers=SECURITY_HEADERS)


async def api_fortschritt_put(request: Request, settings: Settings, db: sqlite3.Connection) -> JSONResponse:
    """PUT /api/classroom/fortschritt (Bearer cr-Ticket) {pos, status, zaehler?} — Aggregat-Upsert.
    Es werden nur Status + Zähler gespeichert, nie Rohantworten."""
    try:
        auftrag, pid = _auftrag_und_pseudonym(request, settings, db)
    except ClassroomError as e:
        return JSONResponse({"detail": e.code}, status_code=e.status, headers=SECURITY_HEADERS)
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        return JSONResponse({"detail": "Body ist kein JSON."}, status_code=400, headers=SECURITY_HEADERS)
    if not isinstance(body, dict):
        return JSONResponse({"detail": "JSON-Objekt erwartet."}, status_code=400, headers=SECURITY_HEADERS)
    pos = body.get("pos")
    status = body.get("status")
    if type(pos) is not int or not 0 <= pos < len(auftrag["positionen"]):
        return JSONResponse({"detail": "pos außerhalb des Auftrags."}, status_code=400,
                            headers=SECURITY_HEADERS)
    if not isinstance(status, str) or status not in STATUS_WERTE:
        return JSONResponse({"detail": f"status muss einer von {sorted(STATUS_WERTE)} sein."},
                            status_code=400, headers=SECURITY_HEADERS)
    zaehler_in = body.get("zaehler", {})
    if not isinstance(zaehler_in, dict):
        return JSONResponse({"detail": "zaehler muss ein Objekt sein."}, status_code=400,
                            headers=SECURITY_HEADERS)
    zaehler = {}
    for k, v in zaehler_in.items():
        if k not in ZAEHLER_KEYS or type(v) is not int or not 0 <= v <= MAX_ZAEHLER:
            return JSONResponse({"detail": f"zaehler nur mit {sorted(ZAEHLER_KEYS)} als Ganzzahl."},
                                status_code=400, headers=SECURITY_HEADERS)
        zaehler[k] = v
    if 'bearbeitet' in zaehler and (set(zaehler) != ZAEHLER_KEYS or
            zaehler['geloest'] + zaehler['falsch'] != zaehler['bearbeitet'] or
            zaehler['selbst'] > zaehler['geloest']):
        return JSONResponse({'detail': 'Inkonsistentes Rundenergebnis.'}, status_code=400, headers=SECURITY_HEADERS)
    if 'fehler' in body:
        fehler = body['fehler']
        if ('bearbeitet' not in zaehler or not isinstance(fehler, dict) or len(fehler) > 40 or
                any(not ERR_RE.fullmatch(typ) or type(count) is not int or count < 1
                    for typ, count in fehler.items()) or sum(fehler.values()) > 10 * zaehler['bearbeitet']):
            return JSONResponse({'detail': 'Ungültige Fehlerstatistik.'}, status_code=400, headers=SECURITY_HEADERS)
        if fehler:
            zaehler['fehler'] = fehler
    if 'wiederholungen' in body:
        anzahl = body['wiederholungen']
        if type(anzahl) is not int or not 0 <= anzahl < zaehler.get('bearbeitet', 0):
            return JSONResponse({'detail': 'Ungültige Wiederholungen.'}, status_code=400, headers=SECURITY_HEADERS)
        zaehler['wiederholungen'] = anzahl
    if 'ms' in body:
        if type(body['ms']) is not int or not 0 <= body['ms'] <= 21600000 * zaehler.get('bearbeitet', 0) or 'bearbeitet' not in zaehler:
            return JSONResponse({'detail': 'Ungültige Zeit.'}, status_code=400, headers=SECURITY_HEADERS)
        zaehler['ms'] = body['ms']
    runde = body.get('runde')
    feedback = body.get('feedback')
    if runde is not None and (not isinstance(runde, str) or not 1 <= len(runde) <= 64 or runde == 'diagnose'
                              or 'bearbeitet' not in zaehler):
        return JSONResponse({'detail': 'Ungültige Runde.'}, status_code=400, headers=SECURITY_HEADERS)
    if feedback is not None and (zaehler or not isinstance(feedback, dict)
            or feedback.get('wert') not in ('hilfreich', 'nicht-hilfreich')
            or (feedback.get('grund') is not None and (feedback['wert'] != 'nicht-hilfreich'
                or not isinstance(feedback['grund'], str) or feedback['grund'] not in GRUENDE))
            or not isinstance(feedback.get('text', ''), str) or len(feedback.get('text', '')) > 280):
        return JSONResponse({'detail': 'Ungültiges Feedback.'}, status_code=400, headers=SECURITY_HEADERS)
    put_fortschritt(db, pid, pos, status, zaehler, runde, feedback)
    return JSONResponse({"ok": True, "pos": pos, "status": status}, headers=SECURITY_HEADERS)


# ---------------------------------------------------------------- LTI-Beitritt

def lti_auftrag_aus_custom(db: sqlite3.Connection, settings: Settings, custom: dict,
                           lti_kontext: dict | None) -> dict:
    """Kompatibilitätswrapper für den Deep-Linking-Adapter."""
    from .plugin_adapters.lti.classroom import lti_auftrag_aus_custom as adapter
    return adapter(db, settings, custom, lti_kontext)


def _lti_auftrag(db: sqlite3.Connection, settings: Settings, custom: dict,
                 lti_kontext: dict | None) -> dict:
    from .plugin_adapters.lti.classroom import _lti_auftrag as adapter
    return adapter(db, settings, custom, lti_kontext)


def lti_join(db: sqlite3.Connection, settings: Settings, *, pseudonym: str,
             custom: dict, lti_kontext: dict | None = None) -> tuple[str, dict]:
    """Kompatibilitätswrapper für den LTI-Beitrittsadapter."""
    from .plugin_adapters.lti.classroom import lti_join as adapter
    return adapter(db, settings, pseudonym=pseudonym, custom=custom, lti_kontext=lti_kontext)


def lti_auftrag_id(db: sqlite3.Connection, settings: Settings, custom: dict,
                   lti_kontext: dict | None = None) -> int | None:
    """Kompatibilitätswrapper für den LTI-Beitrittsadapter."""
    from .plugin_adapters.lti.classroom import lti_auftrag_id as adapter
    return adapter(db, settings, custom, lti_kontext)
