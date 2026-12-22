"""Gezielte Übernahme von Ergebnissen aus einer lokalen Kursraum-Sicherung."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3

from classroom_core import instances
from classroom_core.catalog.release import ReleaseError
from classroom_core.classroom_basis import MAX_PSEUDONYM, PSEUDONYM_RE
from classroom_core.db import connect
from classroom_core.view_releases import _selection
from classroom_core.view_store import get_view, permitted


def aktivitaeten(settings, view):
    """Erlaubte Aufgaben der gewählten Version, identifiziert durch Kurs, ID und Paket."""
    _, _, _, _, _, _, record = _selection(settings.release_root, view.scope, "course", view.selected_release, False)
    catalog = record.catalog
    kurs = catalog.collections[0].collection_id
    prefix = f"h5p:{kurs}:"
    result = {}
    for _, section, p in catalog.placement_refs():
        item = catalog.items[p.material_id]
        if (section.hidden or item.visibility != "public" or item.kind == "loesung"
                or item.player != "h5p" or not p.material_id.startswith(prefix)):
            continue
        version = catalog.version_of(p)
        if version.sha256:
            key = p.material_id[len(prefix):], version.sha256.lower()
            result[key] = (section.title or "Kapitel", item.title or "Aktivität")
    return kurs, result


def _lesen(path, gruppe):
    with closing(instances.readonly(path)) as src:
        src.execute("PRAGMA query_only=ON")
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("BEGIN")
        kurs = src.execute("""SELECT c.slug,g.created_at FROM groups g JOIN courses c ON c.id=g.course_id
            WHERE g.id=? AND g.status='active'""", (gruppe,)).fetchone()
        if not kurs:
            raise ValueError("Keine aktive Quellgruppe mit dieser ID.")
        personen = src.execute("""SELECT id,created_at,alias FROM participants
            WHERE group_id=? AND status='active' ORDER BY id""", (gruppe,)).fetchall()
        staende = src.execute("""SELECT p.id,a.identifier,a.package_hash,r.solved,r.completion,
            r.score,r.max_score,r.attempts,r.updated_at
            FROM participants p JOIN groups g ON g.id=p.group_id JOIN progress r ON r.participant_id=p.id
            JOIN activities a ON a.id=r.activity_id AND a.course_id=g.course_id
            JOIN chapters k ON k.id=a.chapter_id AND k.course_id=g.course_id
            WHERE g.id=? AND p.status='active' AND a.player='h5p' AND a.published=1
            AND k.published=1 AND k.hidden=0""", (gruppe,)).fetchall()
    return kurs, personen, staende


def _zeit(text):
    zeit = datetime.fromisoformat(text)
    if zeit.tzinfo is None:
        raise ValueError("Zeitangabe ohne Zeitzone.")
    return zeit.astimezone(timezone.utc).isoformat()


def importieren(db, settings, path, *, quelle, quellgruppe, gruppe, ansicht, lehrkraft, zuordnung=None, sync_id=None):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", quelle):
        raise ValueError("Ungültige Quellkennung.")
    mapping = {} if zuordnung is None else zuordnung
    (slug, erstellt), personen, staende = _lesen(path, quellgruppe)
    if (not isinstance(mapping, dict) or set(mapping) - {str(p[0]) for p in personen}
            or any(type(mid) is not int or not 0 < mid < 2**63 for mid in mapping.values())):
        raise ValueError("Zuordnung enthält unbekannte Personen.")
    report = dict(teilnehmer=len(personen), neu=0, uebernommen=0, unveraendert=0, aelter=0, nicht_passend=0)
    unbekannt = set()
    with db:
        if sync_id is not None and db.execute("SELECT 1 FROM classroom_archiv WHERE gruppe=?", (gruppe,)).fetchone():
            raise ValueError("Gruppe archiviert.")
        row = db.execute("""SELECT g.lehrer_id FROM classroom_gruppen g JOIN classroom_lehrer l ON l.id=g.lehrer_id
            JOIN classroom_gruppenansichten ga ON ga.gruppe=g.id
            WHERE g.id=? AND l.username=? AND l.aktiv=1 AND ga.ansicht=?""",
                         (gruppe, lehrkraft, ansicht)).fetchone()
        view = get_view(db, ansicht, kind="course", owner_id=row[0]) if row else None
        if not view or not permitted(db, view.owner_id, "course", view.scope, "manage"):
            raise ValueError("Kurs, Gruppe und Lehrkraft müssen zusammengehören und verknüpft sein.")
        zielkurs, erlaubt = aktivitaeten(settings, view)
        if slug != zielkurs or not erlaubt:
            raise ValueError("Kurskennung weicht ab oder der Kurs hat keine sichtbaren H5P-Pakete.")
        src = db.execute("""SELECT id,gruppe,ansicht,erstellt FROM classroom_h5p_quellen
            WHERE quelle=? AND kurs=? AND quellgruppe=?""", (quelle, slug, quellgruppe)).fetchone()
        if sync_id is not None and (not src or src[0] != sync_id):
            raise ValueError("Die ursprüngliche Zuordnung ist nicht mehr vorhanden.")
        jetzt = datetime.now(timezone.utc).isoformat()
        if src:
            if src[1:] != (gruppe, ansicht, erstellt):
                raise ValueError("Quellgruppe wurde ersetzt oder ist bereits einem anderen Ziel zugeordnet.")
            sid = src[0]
            db.execute("UPDATE classroom_h5p_quellen SET importiert=? WHERE id=?", (jetzt, sid))
        else:
            sid = db.execute("""INSERT INTO classroom_h5p_quellen
                (gruppe,ansicht,quelle,kurs,quellgruppe,erstellt,importiert) VALUES(?,?,?,?,?,?,?)""",
                             (gruppe, ansicht, quelle, slug, quellgruppe, erstellt, jetzt)).lastrowid
        for pid, seit, alias in personen:
            alt = db.execute("SELECT erstellt,mitglied FROM classroom_h5p_personen WHERE quelle=? AND person=?",
                             (sid, pid)).fetchone()
            mid = mapping.get(str(pid))
            if alt:
                if alt[0] != seit or (mid is not None and mid != alt[1]):
                    raise ValueError(f"Widersprüchliche Zuordnung für Quell-ID {pid}.")
                continue
            if sync_id is not None:
                unbekannt.add(pid)
                continue
            if mid is not None:
                if not db.execute(
                        "SELECT 1 FROM classroom_mitglieder WHERE gruppe=? AND id=?", (gruppe, mid)).fetchone():
                    raise ValueError(f"Zielmitglied für Quell-ID {pid} fehlt in der gewählten Gruppe.")
            else:
                if not (1 <= len(alias) <= MAX_PSEUDONYM and PSEUDONYM_RE.fullmatch(alias) and alias.strip()):
                    raise ValueError(f"Für Quell-ID {pid} ist eine ausdrückliche Zuordnung erforderlich.")
                if db.execute("SELECT 1 FROM classroom_mitglieder WHERE gruppe=? AND kuerzel=?",
                              (gruppe, alias)).fetchone():
                    raise ValueError(f"Kürzel bereits vergeben. Quell-ID {pid} ausdrücklich zuordnen.")
                mid = db.execute("INSERT INTO classroom_mitglieder(gruppe,kuerzel) VALUES(?,?)",
                                 (gruppe, alias)).lastrowid
                report["neu"] += 1
            db.execute("INSERT INTO classroom_h5p_personen VALUES(?,?,?,?)", (sid, pid, seit, mid))
        for pid, ident, paket, geloest, fertig, punkte, maximum, versuche, zeit in staende:
            if pid in unbekannt:
                continue
            paket = paket.lower() if isinstance(paket, str) else ""
            if (ident, paket) not in erlaubt:
                report["nicht_passend"] += 1
                continue
            if (geloest not in (0, 1) or fertig not in (0, 1) or type(versuche) is not int or versuche < 0
                    or any(v is not None and not math.isfinite(v) for v in (punkte, maximum))):
                raise ValueError("Ungültiger Lernstand im Kursraum.")
            key = (sid, pid, ident, paket)
            werte = (geloest, fertig, punkte, maximum, versuche, _zeit(zeit))
            alt = db.execute("""SELECT geloest,abgeschlossen,punkte,maximum,versuche,aktualisiert
                FROM classroom_h5p_stand WHERE quelle=? AND person=? AND aktivitaet=? AND paket=?""", key).fetchone()
            if alt == werte:
                report["unveraendert"] += 1
            elif alt and alt[-1] > werte[-1]:
                report["aelter"] += 1
            elif alt and alt[-1] == werte[-1]:
                raise ValueError("Unterschiedliche Lernstände mit identischem Zeitstempel.")
            else:
                db.execute("INSERT OR REPLACE INTO classroom_h5p_stand VALUES(?,?,?,?,?,?,?,?,?,?)", key + werte)
                report["uebernommen"] += 1
    if sync_id is not None:
        report["unbekannt"] = len(unbekannt)
    return report


def main():
    from .main import settings_from_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datenbank", required=True, type=Path, help="Lokale Kursraum-Sicherung")
    for option in ("quelle", "lehrkraft", "quellgruppe", "gruppe", "ansicht"):
        parser.add_argument("--" + option, required=True, type=str if option in ("quelle", "lehrkraft") else int)
    parser.add_argument("--zuordnung", type=Path, help="JSON-Objekt mit Quell-ID und Classroom-Mitglieds-ID")
    parser.add_argument("--uebernehmen", action="store_true")
    args = parser.parse_args()
    settings = settings_from_env()
    if settings.product != "classroom":
        parser.error("Nur auf einer Classroom-Instanz verfügbar.")
    instances.check_instance(settings)
    try:
        mapping = json.loads(args.zuordnung.read_text()) if args.zuordnung else {}
        if not isinstance(mapping, dict):
            raise ValueError("Eine Zuordnung muss ein JSON-Objekt sein.")
        with closing(connect(settings.database) if args.uebernehmen else sqlite3.connect(":memory:")) as db:
            if not args.uebernehmen:
                with closing(instances.readonly(settings.database)) as original:
                    original.backup(db)
                db.execute("PRAGMA foreign_keys=ON")
            report = importieren(db, settings, args.datenbank, quelle=args.quelle, quellgruppe=args.quellgruppe,
                                 gruppe=args.gruppe, ansicht=args.ansicht, lehrkraft=args.lehrkraft, zuordnung=mapping)
    except (OSError, sqlite3.Error, ReleaseError, ValueError, TypeError, OverflowError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else
                     "Import abgebrochen. Datenbanken, Versionen und eindeutige Zuordnung prüfen.")
    print("Übernommen" if args.uebernehmen else "Probelauf", json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
