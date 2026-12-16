from __future__ import annotations

import html
import json
from collections import Counter
from classroom_core.stats import haeufigste_fehler
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from classroom_core.classroom_basis import (
    ClassroomError,
    LOG,
    MAX_TITEL,
    SECURITY_HEADERS,
    create_auftrag,
    delete_auftrag,
    expires_aus_tagen,
    fortschrittsmatrix,
    get_auftrag,
    rotate_code,
)
from .classroom_katalog import (
    positionen_aus_text,
)
from .classroom_konten import (
    _cr_page,
    _cr_require,
)


async def auftraege_page(request: Request, app) -> RedirectResponse:
    """Katalog und Aufträge sind zusammengeführt (siehe /classroom): Die Auftragsliste
    steht dort oben im Bereich #auftraege, das Anlegen über [+ Neuer Auftrag für meine Klasse]."""
    denied = _cr_require(request, app)
    if denied:
        return denied
    return RedirectResponse("/classroom#auftraege", status_code=303)


async def auftrag_create(request: Request, app) -> HTMLResponse:
    denied = _cr_require(request, app)
    if denied:
        return denied
    settings: Settings = app.state.settings
    db: sqlite3.Connection = app.state.db
    form = await request.form()
    titel = str(form.get("titel") or "").strip()[:MAX_TITEL]
    modus = str(form.get("modus") or "code")
    if modus not in {"code", "lti", "beide"}:
        modus = "code"
    pos_werte = form.getlist("pos")
    try:
        if not titel:
            raise ClassroomError(400, "Titel fehlt.")
        positionen = positionen_aus_text(app.state.settings.webroot, "\n".join(str(v) for v in pos_werte))
        auftrag, code = create_auftrag(db, settings, lehrer_id=request.state.lehrer_id, titel=titel, modus=modus,
                                       positionen=positionen, expires=expires_aus_tagen(str(form.get("tage") or "")))
    except ClassroomError as e:
        body = f"<h1>Fehler</h1><p class='fehler'>{html.escape(e.code)}</p>" \
               "<p><a href='/classroom?neu=1'>Zurück</a></p>"
        return HTMLResponse(_cr_page("Fehler", body, request, app), status_code=e.status)
    zugang = 'Freies Üben: Code und Pseudonym (kein Identitätsnachweis).' if modus != 'lti' else ''
    if modus != 'code':
        zugang += f' Moodle/LTI: Zuordnung über das Schulkonto mit <code>classroom={html.escape(code)}</code>.'
    body = f"""
      <h1 data-geleert='{request.state.lehrer_id}'>Auftrag angelegt</h1>
      <script src='/classroom-katalog.js' defer></script>
      <p><strong>{html.escape(titel)}</strong> — Beitrittscode (nur als Hash gespeichert):</p>
      <p class='code-anzeige'><code>{html.escape(code)}</code></p>
      <p>{zugang}</p>
      <p><a class='knopf' href='/classroom/auftraege/{auftrag['id']}'>Zur Fortschrittsansicht</a>
         <a class='knopf' href='/classroom#auftraege'>Zur Übersicht</a></p>"""
    LOG.info("classroom auftrag angelegt: id=%d modus=%s positionen=%d", auftrag["id"], modus, len(positionen))
    return HTMLResponse(_cr_page("Auftrag angelegt", body, request, app))


def auftrag_detail(request: Request, app, auftrag_id: int) -> HTMLResponse:
    from classroom_core.lernstatistik import analyse_html, auftragsgruppen, auftragsmatrix_html
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    auftrag = get_auftrag(db, auftrag_id)
    if not auftrag:
        return HTMLResponse(_cr_page("Fehler", "<p>Auftrag nicht gefunden.</p>", request, app), status_code=404)
    pos = auftrag["positionen"]
    kopf = "".join(f"<th>{html.escape(p['titel'])}</th>" for p in pos)
    zeilen = []
    fehler = Counter()
    for m in fortschrittsmatrix(db, auftrag_id, len(pos)):
        for cell in m['zellen']:
            fehler.update(cell['zaehler'].get('fehler', {}))
        zellen = "".join(
            f"<td class='st-{html.escape(z['status'])}'>{html.escape(z['status'].replace('_', ' '))}"
            + (f" <span class='zahl'>{_ergebnis(z['zaehler'])}</span>"
               if z["zaehler"] else "")
            + "</td>" for z in m["zellen"])
        zeilen.append(f"<tr><td>{html.escape(m['pseudonym'])} <span class='quelle'>{html.escape(m['quelle'])}</span></td>{zellen}</tr>")
    ranking = ''.join(f'<li>{html.escape(typ)}: {count}</li>' for typ, count in haeufigste_fehler(fehler))
    body = f"""
      <h1>{html.escape(auftrag['titel'])}</h1>
      <p>Alle erfassten Runden · Median der Rundenmittel je Aufgabe · Stand beim Seitenaufruf</p>
      {analyse_html(auftragsgruppen(db, auftrag_id, auftrag['positionen'], lokal=True))}
      {auftragsmatrix_html(db, auftrag_id, auftrag['positionen'])}
      {'<h2>Häufige Fehler in den letzten Runden</h2><ul>' + ranking + '</ul>' if ranking else ''}
      <p>Code: freies Üben ohne Identitätsnachweis. LTI: Zuordnung über Moodle.
         Die Zähler zeigen die letzte abgeschlossene Runde. Der Status ist auch manuell änderbar.</p>
      <p>Modus: {html.escape(auftrag['modus'])} · läuft ab: {auftrag['expires']} ·
         <a href='/classroom/auftraege/{auftrag_id}/export.csv'>CSV-Export</a> (nur Pseudonyme)</p>
      <form method='post' action='/classroom/auftraege/{auftrag_id}/code-neu' class='inline'>
        <button type='submit'>Beitrittscode erneuern</button></form>
      <form method='post' action='/classroom/auftraege/{auftrag_id}/loeschen' class='inline'>
        <button type='submit'>Auftrag löschen</button></form>
      <table class='liste matrix'><thead><tr><th>Pseudonym</th>{kopf}</tr></thead>
        <tbody>{''.join(zeilen) or "<tr><td colspan='%d'>Noch keine Teilnahmen.</td></tr>" % (len(pos) + 1)}</tbody></table>
      {_player_html(db, auftrag)}
      <p><a href='/classroom#auftraege'>Zur Übersicht</a></p>"""
    return HTMLResponse(_cr_page(auftrag["titel"], body, request, app))


def player_uebersicht(db: sqlite3.Connection, auftrag_id: int) -> list[dict]:
    """Neuester Player-Event-Stand je Pseudonym und Position (aus activity_id <auftrag>:<pos>)."""
    from classroom_core.player import pos_aus_activity
    rows = db.execute(
        "SELECT pn.pseudonym, pa.activity_id, pe.type, pe.data, pe.received"
        " FROM player_events pe"
        " JOIN player_attempts pa ON pa.attempt_id = pe.attempt_id"
        " JOIN classroom_pseudonyme pn ON pn.id = pa.pseudonym_id"
        " WHERE pn.auftrag_id = ? ORDER BY pe.received, pe.rowid",
        (auftrag_id,)).fetchall()
    staende = {}
    for pseudonym, activity_id, typ, data, received in rows:
        key = (pseudonym, activity_id)
        staende.setdefault(key, {"pseudonym": pseudonym, "pos": pos_aus_activity(activity_id),
                                 "latest": {}, "received": received})
        staende[key]["latest"][typ] = json.loads(data)
        staende[key]["received"] = received
    return sorted(staende.values(), key=lambda s: (str(s["pos"]), s["pseudonym"]))


def _player_html(db: sqlite3.Connection, auftrag: dict) -> str:
    """Abschnitt Player-Events (classroom.player/1) für die Auftragsdetailseite."""
    items = player_uebersicht(db, auftrag["id"])
    if not items:
        return ""
    titel = {i: p.get("titel", f"Position {i}") for i, p in enumerate(auftrag["positionen"])}
    zeilen = []
    for item in items:
        latest = item["latest"]
        teile = []
        if "scored" in latest:
            s = latest["scored"]
            teile.append(f"{s.get('earned', 0):g}/{s.get('maximum', 0):g} Punkte")
        if "completed" in latest:
            c = latest["completed"]
            teile.append("abgeschlossen" + (" (bestanden)" if c.get("passed") else " (nicht bestanden)" if c.get("passed") is False else ""))
        if "progressed" in latest:
            teile.append(f"Fortschritt {round(100 * latest['progressed'].get('fraction', 0))} %")
        if "submitted" in latest:
            teile.append("abgegeben")
        stand = " · ".join(teile) if teile else "gestartet"
        pos = item["pos"]
        zeilen.append(
            f"<tr><td>{html.escape(item['pseudonym'])}</td>"
            f"<td>{html.escape(titel.get(pos, str(pos)))}</td>"
            f"<td>{html.escape(stand)}</td>"
            f"<td>{html.escape(item['received'])}</td></tr>"
        )
    return ("<h2>Player-Events (classroom.player/1)</h2>"
            "<table class='liste'><thead><tr><th>Pseudonym</th><th>Position</th>"
            "<th>Letzter Stand</th><th>Empfangen</th></tr></thead>"
            f"<tbody>{''.join(zeilen)}</tbody></table>")


def auftrag_player_api(request: Request, app, auftrag_id: int) -> JSONResponse:
    """GET /classroom/api/player/{auftrag_id} — Player-Vertrag-Events (Phase 4).

    Pro Pseudonym und Position der jeweils neueste Stand je Ereignistyp.
    Nur eigene Aufträge (_cr_require).
    """
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    auftrag = get_auftrag(db, auftrag_id)
    if not auftrag:
        return JSONResponse({"detail": "Auftrag nicht gefunden."}, status_code=404)
    return JSONResponse({
        "auftrag_id": auftrag_id, "titel": auftrag["titel"],
        "positionen": [{"pos": i, "titel": p.get("titel", "")} for i, p in enumerate(auftrag["positionen"])],
        "items": player_uebersicht(db, auftrag_id),
    })


def _ergebnis(zaehler):
    labels = {'bearbeitet': 'bearbeitet', 'geloest': 'richtig', 'selbst': 'selbstständig', 'falsch': 'falsch'}
    parts = [f'{zaehler[key]} {label}' for key, label in labels.items() if key in zaehler]
    parts.extend(f'{typ}: {count}' for typ, count in haeufigste_fehler(zaehler.get('fehler', {})))
    return html.escape(' · '.join(parts))


def _csv_zelle(wert) -> str:
    """Formelinjection in Excel/LibreOffice verhindern: Zellen, die als Formel gewertet
    werden könnten (= + - @ Tab), mit ' präfixen."""
    s = str(wert)
    if s[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def auftrag_export_csv(request: Request, app, auftrag_id: int):
    from fastapi.responses import Response
    import csv as csv_mod, io
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    auftrag = get_auftrag(db, auftrag_id)
    if not auftrag:
        return HTMLResponse(_cr_page("Fehler", "<p>Auftrag nicht gefunden.</p>", request, app), status_code=404)
    buf = io.StringIO()
    w = csv_mod.writer(buf, delimiter=";")
    w.writerow([_csv_zelle(x) for x in
                ["pseudonym", "quelle", "beitritt", "zuordnung"]
                + [f"pos{i}: {p['titel']}" for i, p in enumerate(auftrag["positionen"])]])
    for m in fortschrittsmatrix(db, auftrag_id, len(auftrag["positionen"])):
        zuordnung = 'Moodle/LTI' if m['quelle'] == 'lti' else 'Freies Üben ohne Identitätsnachweis'
        w.writerow([_csv_zelle(x) for x in
                    [m["pseudonym"], m["quelle"], m["created"], zuordnung]
                    + [f"{z['status']} {json.dumps(z['zaehler'], ensure_ascii=False)}" for z in m["zellen"]]])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=classroom-{auftrag_id}.csv",
                             **SECURITY_HEADERS})


async def auftrag_delete(request: Request, app, auftrag_id: int) -> HTMLResponse:
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    delete_auftrag(app.state.db, auftrag_id)
    LOG.info("classroom auftrag gelöscht: id=%d", auftrag_id)
    return RedirectResponse("/classroom#auftraege", status_code=303)


async def auftrag_rotate(request: Request, app, auftrag_id: int) -> HTMLResponse:
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    code = rotate_code(app.state.db, app.state.settings, auftrag_id)
    body = f"<h1>Neuer Beitrittscode</h1><p class='code-anzeige'><code>{html.escape(code)}</code></p>" \
           f"<p><a href='/classroom/auftraege/{auftrag_id}'>Zurück zum Auftrag</a></p>"
    return HTMLResponse(_cr_page("Beitrittscode", body, request, app))
