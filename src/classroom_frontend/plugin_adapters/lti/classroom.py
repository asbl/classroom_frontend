"""Classroom-Beitritt und Deep-Linking-Aufträge für den LTI-Adapter.

Identität, Pseudonyme, Aufträge und Fortschritt bleiben in den Core-Funktionen.
Dieser Adapter übersetzt ausschließlich die LTI-Custom-Parameter darauf.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from classroom_core.catalog import classroom_reader
from classroom_core.classroom_basis import (
    ClassroomError,
    LOG,
    MAX_POSITIONEN,
    MAX_TITEL,
    create_auftrag,
    get_auftrag_by_code,
    get_auftrag_by_lti_ref,
    lti_ref_fuer,
    lti_system_lehrer,
    make_token,
    setze_lti_kontext,
    token_ablauf,
    upsert_pseudonym,
)
from classroom_core.config import Settings
from classroom_core.stats import school_year_end

from ...classroom_katalog import positionen_aus_text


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


__all__ = ["lti_auftrag_aus_custom", "lti_auftrag_id", "lti_join"]
