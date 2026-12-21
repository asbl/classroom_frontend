from __future__ import annotations

import sqlite3
from datetime import date
from fastapi import Request
from fastapi.responses import JSONResponse
from classroom_core.config import Settings
from classroom_core.stats import ERR_RE, school_year_end
from classroom_core.classroom_basis import (
    ClassroomError,
    LOG,
    MAX_POSITIONEN,
    MAX_PSEUDONYM,
    MAX_TITEL,
    MAX_ZAEHLER,
    PSEUDONYM_RE,
    SECURITY_HEADERS,
    STATUS_WERTE,
    ZAEHLER_KEYS,
    _token_aus_request,
    create_auftrag,
    get_auftrag,
    get_auftrag_by_code,
    get_auftrag_by_lti_ref,
    get_fortschritt,
    get_pseudonym_id,
    lti_ref_fuer,
    lti_system_lehrer,
    make_token,
    put_fortschritt,
    setze_lti_kontext,
    token_ablauf,
    upsert_pseudonym,
)
from classroom_core.catalog import classroom_reader
from .classroom_katalog import (
    position_url,
    positionen_aus_text,
)
from .classroom_konten import (
    _cr_bremse,
    _ip,
)


def auftrag_public(auftrag: dict) -> dict:
    """Auftrag-View für Schüler:innen: URLs fertig gebaut, kein code_hash."""
    return {"id": auftrag["id"], "titel": auftrag["titel"], "modus": auftrag["modus"],
            "expires": auftrag["expires"],
            "positionen": [{"titel": p["titel"], "href": position_url(p)} for p in auftrag["positionen"]]}


# ---------------------------------------------------------------- API: Schüler

async def api_beitreten(request: Request, app) -> JSONResponse:
    """POST /api/classroom/beitreten {code, pseudonym} — Beitritt per Code (GeoGebra-artig).
    Legt das Pseudonym an (selbst gewählt, nie ein Name) und gibt das signierte Ticket zurück.
    Rate-Limit je IP gegen Erraten des 6-stelligen Codes; bei unbekanntem/abgelaufenem Code
    immer dieselbe 404-Antwort (kein Oracle)."""
    settings: Settings = app.state.settings
    db: sqlite3.Connection = app.state.db
    key = _ip(request)
    warten = _cr_bremse(app).wartezeit(key)
    if warten:
        return JSONResponse({"detail": "Zu viele Versuche. Bitte warten."}, status_code=429,
                            headers={**SECURITY_HEADERS, "Retry-After": str(warten)})
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        return JSONResponse({"detail": "Body ist kein JSON."}, status_code=400, headers=SECURITY_HEADERS)
    if not isinstance(body, dict):
        return JSONResponse({"detail": "JSON-Objekt erwartet."}, status_code=400, headers=SECURITY_HEADERS)
    code = str(body.get("code") or "")
    pseudonym = str(body.get("pseudonym") or "").strip()
    auftrag = get_auftrag_by_code(db, settings, code)
    if not auftrag or auftrag["modus"] == "lti" or auftrag["expires"] < date.today().isoformat():
        _cr_bremse(app).fehlschlag(key)
        return JSONResponse({"detail": "Unbekannter oder abgelaufener Code."}, status_code=404,
                            headers=SECURITY_HEADERS)
    if not (1 <= len(pseudonym) <= MAX_PSEUDONYM) or not PSEUDONYM_RE.match(pseudonym):
        return JSONResponse({"detail": f"Pseudonym: 1–{MAX_PSEUDONYM} Zeichen "
                                       "(Buchstaben, Ziffern, Leer- und einfache Satzzeichen). "
                                       "Bitte kein Name."},
                            status_code=400, headers=SECURITY_HEADERS)
    pid = upsert_pseudonym(db, auftrag["id"], pseudonym, "code")
    _cr_bremse(app).erfolg(key)
    token = make_token(settings, auftrag["id"], pseudonym, token_ablauf(settings, auftrag["expires"]))
    LOG.info("classroom beitritt: auftrag=%d pseudonym_id=%d quelle=code", auftrag["id"], pid)
    return JSONResponse({"token": token, "pseudonym": pseudonym, "quelle": "code", "auftrag": auftrag_public(auftrag)},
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
    return JSONResponse({"pseudonym": ticket["p"], "quelle": ticket["q"],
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
    if runde is not None and (not isinstance(runde, str) or not 1 <= len(runde) <= 64
                              or 'bearbeitet' not in zaehler):
        return JSONResponse({'detail': 'Ungültige Runde.'}, status_code=400, headers=SECURITY_HEADERS)
    if feedback is not None and (zaehler or not isinstance(feedback, dict)
            or feedback.get('wert') not in ('hilfreich', 'nicht-hilfreich')
            or not isinstance(feedback.get('text', ''), str) or len(feedback.get('text', '')) > 280):
        return JSONResponse({'detail': 'Ungültiges Feedback.'}, status_code=400, headers=SECURITY_HEADERS)
    put_fortschritt(db, pid, pos, status, zaehler, runde, feedback)
    return JSONResponse({"ok": True, "pos": pos, "status": status}, headers=SECURITY_HEADERS)


# ---------------------------------------------------------------- LTI-Beitritt

def lti_auftrag_aus_custom(db: sqlite3.Connection, settings: Settings, custom: dict,
                           lti_kontext: dict | None) -> dict:
    """Deep Linking: custom.classroom_pos (JSON-Array der rohen Positionszeilen aus dem
    Content-Item) wird beim ersten Launch zu genau einem Auftrag (find-or-create über
    lti_ref = Hash aus iss|deployment|context|positionen, System-Konto je Moodle-Einsatz).
    modus='lti', Löschfrist Schuljahresende. Moodle-Name/-E-Mail/`sub` bleiben ungenutzt."""
    import json as json_mod
    try:
        pos_werte = json_mod.loads(str((custom or {}).get("classroom_pos") or "[]"))
    except ValueError:
        raise ClassroomError(400, "classroom_pos ist kein JSON") from None
    if (not isinstance(pos_werte, list) or not pos_werte
            or any(not isinstance(p, str) for p in pos_werte) or len(pos_werte) > MAX_POSITIONEN):
        raise ClassroomError(400, "classroom_pos fehlt oder ist ungültig")
    positionen = positionen_aus_text(settings.webroot, "\n".join(pos_werte), reader=classroom_reader(settings))
    iss = str((lti_kontext or {}).get("iss") or "")
    dep = str((lti_kontext or {}).get("deployment") or "")
    ctx = str((lti_kontext or {}).get("context") or "")
    memberships = (lti_kontext or {}).get("memberships_url")
    ref = lti_ref_fuer(iss, dep, ctx, positionen)
    auftrag = get_auftrag_by_lti_ref(db, ref)
    if auftrag is None:
        lehrer_id = lti_system_lehrer(db, iss, dep)
        titel = str((custom or {}).get("classroom_titel") or "").strip()[:MAX_TITEL] or "Moodle-Auftrag"
        try:
            auftrag, _code = create_auftrag(db, settings, lehrer_id=lehrer_id, titel=titel, modus="lti",
                                            positionen=positionen, expires=school_year_end(),
                                            lti_ref=ref, lti_iss=iss or None, lti_deployment=dep or None,
                                            lti_context=ctx or None, lti_memberships_url=memberships)
        except sqlite3.IntegrityError:
            auftrag = get_auftrag_by_lti_ref(db, ref)   # paralleler Launch war schneller
            if auftrag is None:
                raise
        LOG.info("classroom lti-auftrag per deep linking: id=%d ref=%s positionen=%d",
                 auftrag["id"], ref[:12], len(positionen))
    else:
        setze_lti_kontext(db, auftrag["id"], context=ctx or None, memberships_url=memberships)
    if auftrag["expires"] < date.today().isoformat():
        raise ClassroomError(410, "auftrag abgelaufen")
    return auftrag


def _lti_auftrag(db: sqlite3.Connection, settings: Settings, custom: dict,
                 lti_kontext: dict | None) -> dict:
    """Auftrag zum Launch auflösen: custom.classroom_pos (Deep Linking) oder
    custom.classroom=<Beitrittscode>."""
    if str((custom or {}).get("classroom_pos") or ""):
        return lti_auftrag_aus_custom(db, settings, custom, lti_kontext)
    code = str((custom or {}).get("classroom") or "")
    auftrag = get_auftrag_by_code(db, settings, code)
    if not auftrag or auftrag["modus"] == "code":
        raise ClassroomError(400, "classroom-parameter passt zu keinem LTI-Auftrag")
    return auftrag


def lti_join(db: sqlite3.Connection, settings: Settings, *, pseudonym: str,
             custom: dict, lti_kontext: dict | None = None) -> tuple[str, dict]:
    """LTI-Launch in einen Classroom-Auftrag: Pseudonym = LTI-HMAC, Quelle 'lti'.
    Liefert (Ticket, Auftrag). Moodle-Name/-E-Mail/`sub` werden nicht verwendet."""
    auftrag = _lti_auftrag(db, settings, custom, lti_kontext)
    if auftrag["expires"] < date.today().isoformat():
        raise ClassroomError(410, "auftrag abgelaufen")
    upsert_pseudonym(db, auftrag["id"], pseudonym, "lti")
    token = make_token(settings, auftrag["id"], pseudonym, token_ablauf(settings, auftrag["expires"]), "lti")
    return token, auftrag


def lti_auftrag_id(db: sqlite3.Connection, settings: Settings, custom: dict,
                   lti_kontext: dict | None = None) -> int | None:
    """Lehrkraft-Launch: Auftrag-ID für die Fortschrittsansicht (custom.classroom oder
    custom.classroom_pos aus Deep Linking)."""
    try:
        return _lti_auftrag(db, settings, custom, lti_kontext)["id"]
    except ClassroomError:
        return None
