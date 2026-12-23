"""Zeitgesteuerter, einseitiger Abgleich bereits eingerichteter Kursraum-Importe."""
import asyncio
from contextlib import asynccontextmanager, closing
import json
import logging
import os
from pathlib import Path
import re
import time

from classroom_core.db import connect
from classroom_core.instances import check_instance
from .h5p_import import importieren

LOG = logging.getLogger(__name__)


def konfiguration():
    """Nur die lokale Administration bestimmt Quelle und erlaubte Import-IDs."""
    raw = os.getenv("OM_H5P_SYNC")
    if not raw:
        return {}, 300
    try:
        daten = json.loads(raw)
        intervall = int(os.getenv("OM_H5P_SYNC_SEKUNDEN", "300"))
        if not isinstance(daten, dict) or not 30 <= intervall <= 86400:
            raise ValueError
        jobs = {}
        for quelle, config in daten.items():
            pfad = Path(config["datenbank"])
            ids = config["importe"]
            if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", quelle) or not pfad.is_absolute()
                    or not isinstance(ids, list) or not ids):
                raise ValueError
            for sid in ids:
                if type(sid) is not int or not 0 < sid < 2**63 or sid in jobs:
                    raise ValueError
                jobs[sid] = (quelle, pfad)
        return jobs, intervall
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("OM_H5P_SYNC und OM_H5P_SYNC_SEKUNDEN prüfen.") from exc


def durchlauf(settings, jobs, intervall):
    check_instance(settings)
    with closing(connect(settings.database)) as db:
        for sid, (quelle, pfad) in jobs.items():
            with db:
                ziel = db.execute("""SELECT q.quellgruppe,q.gruppe,q.ansicht,l.username
                    FROM classroom_h5p_quellen q JOIN classroom_gruppen g ON q.gruppe=g.id
                    JOIN classroom_lehrer l ON l.id=g.lehrer_id
                    WHERE q.id=? AND q.quelle=? AND l.aktiv=1
                    AND q.gruppe NOT IN (SELECT gruppe FROM classroom_archiv)""", (sid, quelle)).fetchone()
                if not ziel:
                    continue
                # Die atomare Reservierung gilt auch bei mehreren ASGI-Workern.
                jetzt = int(time.time())
                if not db.execute("""INSERT INTO classroom_h5p_sync VALUES(?,?,'Läuft')
                    ON CONFLICT(quelle) DO UPDATE SET versuch=excluded.versuch,status=excluded.status
                    WHERE versuch<=?""", (sid, jetzt, jetzt - intervall)).rowcount:
                    continue
            try:
                qid, gid, vid, login = ziel
                result = importieren(db, settings, pfad, quelle=quelle, quellgruppe=qid, gruppe=gid,
                                     ansicht=vid, lehrkraft=login, sync_id=sid)
                status = (f'{result["uebernommen"]} aktualisiert · {result["unbekannt"]} nicht zugeordnet · '
                          f'{result["nicht_passend"]} unpassende Pakete · {result["aelter"]} ältere Stände')
            except Exception as exc:
                # Keine Dateipfade, Kürzel, Antworten oder SQL-Fehler im Log oder in der Oberfläche.
                LOG.warning("Kursraum-Abgleich %d fehlgeschlagen (%s)", sid, type(exc).__name__)
                status = "Fehler · Quelle und Zuordnung prüfen. Automatischer Neuversuch folgt."
            with db:
                db.execute("UPDATE classroom_h5p_sync SET status=? WHERE quelle=? AND versuch=?",
                           (status, sid, jetzt))


async def _dienst(settings, jobs, intervall, stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(durchlauf, settings, jobs, intervall)
        except Exception as exc:
            LOG.warning("Kursraum-Abgleich nicht verfügbar (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=intervall)
        except TimeoutError:
            pass


@asynccontextmanager
async def synchronisation(app):
    try:
        jobs, intervall = konfiguration()
    except ValueError as exc:
        LOG.error("%s Synchronisation deaktiviert.", exc)
        jobs, intervall = {}, 300
    app.state.h5p_jobs = jobs
    if not jobs:
        yield
        return
    stop = asyncio.Event()
    task = asyncio.create_task(_dienst(app.state.settings, jobs, intervall, stop))
    try:
        yield
    finally:
        stop.set()
        await task
