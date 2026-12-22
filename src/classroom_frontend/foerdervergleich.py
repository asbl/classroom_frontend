"""Vergleich je aktivem Förderauftrag und Mitglied der Zielgruppe."""

from dataclasses import dataclass
from datetime import date, datetime
import json

from classroom_core.stats import SCHULZEIT
from .foerderplaene import APP_BEREICHE


@dataclass
class Erhebung:
    datum: date
    version: int
    punkte: list[int]


@dataclass
class Vergleich:
    person: int
    alias: str
    gesamt: int
    erledigt: int
    vergabe: date
    basis: Erhebung | None
    nachtest: Erhebung | None
    uebungen: dict[int, list[bool]]


def _schultag(zeit):
    return datetime.fromisoformat(zeit).astimezone(SCHULZEIT).date()


def _uebungen(positionen, erste_runden, nachtest):
    # Pro Position reicht die erste dokumentierte Bearbeitung seit Vergabe.
    gruppen = {}
    for pos, zeit in zip(positionen, erste_runden, strict=True):
        index = APP_BEREICHE.get(pos.get("set"))
        if index is not None:
            gruppen.setdefault(index, []).append(bool(zeit and (not nachtest or _schultag(zeit) < nachtest.datum)))
    return gruppen


def foerderstand(db, gid, mid=None):
    rows = db.execute("""SELECT a.id,a.titel,m.id,m.kuerzel,l.erhebung,a.created,a.positionen,
        COUNT(f.pos), (SELECT json_group_array((
            SELECT MIN(r.erstellt) FROM classroom_runden r
            WHERE r.pseudonym_id=p.id AND r.pos=pos.key AND r.erstellt>=a.created
              AND json_extract(r.daten,'$.bearbeitet')>0
        )) FROM json_each(a.positionen) pos)
        FROM classroom_gruppenauftraege g
        JOIN classroom_auftraege a ON a.id=g.auftrag
        JOIN classroom_ausgaben x ON x.auftrag=g.auftrag
        JOIN classroom_lernstand5_auftraege l ON l.auftrag=a.id
        JOIN classroom_mitglieder m ON m.id=l.mitglied AND m.gruppe=g.gruppe
        LEFT JOIN classroom_pseudonyme p ON p.auftrag_id=a.id AND p.pseudonym=m.kuerzel AND p.quelle='gruppe'
        LEFT JOIN classroom_fortschritt f ON f.pseudonym_id=p.id AND f.status='erledigt'
            AND f.pos>=0 AND f.pos<json_array_length(a.positionen)
        WHERE g.gruppe=? AND x.portal=1 AND a.expires>=? AND (? IS NULL OR m.id=?)
        GROUP BY a.id,m.id ORDER BY a.id DESC,m.kuerzel""", (gid, date.today().isoformat(), mid, mid)).fetchall()
    if not rows:
        return {}
    tests = {}
    for person, ident, datum, version, *punkte in db.execute("""
        SELECT m.id,e.id,e.datum,e.version,e.subtraktion,e.multiplikation,e.division,e.operationen,e.zahlen
        FROM classroom_mitglieder m JOIN classroom_lernstand5 e ON e.mitglied=m.id
        WHERE m.gruppe=? AND (? IS NULL OR m.id=?) ORDER BY e.datum""", (gid, mid, mid)):
        tests.setdefault(person, {})[ident] = Erhebung(date.fromisoformat(datum), version, punkte)

    result = {}
    for aid, titel, person, alias, ident, created, positionen, fertig, runden in rows:
        vergabe = _schultag(created)
        verlauf = tests.get(person, {})
        basis = verlauf.get(ident)
        nachtest = None
        if basis:
            nachtest = next((t for t in verlauf.values()
                             if t.datum > max(basis.datum, vergabe) and t.version == basis.version), None)
        pos = json.loads(positionen)
        vergleich = Vergleich(person, alias, len(pos), fertig, vergabe, basis, nachtest,
                              _uebungen(pos, json.loads(runden), nachtest))
        result.setdefault(aid, (titel, []))[1].append(vergleich)
    return result
