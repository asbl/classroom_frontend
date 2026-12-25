from __future__ import annotations

import html
import json
import re
import time
from datetime import date
from classroom_core.gruppen import ZUGEWIESEN
from collections import Counter
from classroom_core.stats import haeufigste_fehler
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from classroom_core.classroom_basis import (
    ClassroomError,
    LOG,
    asset_version,
    MAX_TITEL,
    SECURITY_HEADERS,
    create_auftrag,
    delete_auftrag,
    expires_aus_tagen,
    fortschrittsmatrix,
    get_auftrag,
    rotate_code,
    rueckkehrcode,
    position_url,
)
from classroom_core.catalog import classroom_reader
from classroom_core.kompetenztest_ergebnisse import je_kompetenz
from .unterricht import begleitkurs, pruefe_auswahl, ursprung
from .classroom_katalog import (
    MODI, positionen_aus_text,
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
        gruppe = str(form.get("gruppe") or "").strip()
        gid = str(form.get("lerngruppe") or "")
        gruppe_id = None
        if gid:
            if settings.product != "classroom" or not re.fullmatch(r"[1-9][0-9]{0,17}", gid):
                raise ClassroomError(400, "Ungültige Lerngruppe.")
            gruppe_id = int(gid)
            row = db.execute("SELECT name FROM classroom_gruppen WHERE id=? AND lehrer_id=?",
                             (gruppe_id, request.state.lehrer_id)).fetchone()
            if not row:
                raise ClassroomError(400, "Lerngruppe nicht verfügbar.")
            gruppe = row[0]
        if gruppe:
            if len(gruppe) > 24 or any(c in gruppe for c in "[]"):
                raise ClassroomError(400, "Gruppe mit maximal 24 Zeichen ohne eckige Klammern angeben.")
            titel = f"[{gruppe}] {titel}"
            if len(titel) > MAX_TITEL:
                raise ClassroomError(400, "Bitte den Titel oder die Gruppe kürzen.")
        expires = expires_aus_tagen(str(form.get("tage") or ""))
        ziel = [str(x) for x in form.getlist("ziel")]
        faellig = str(form.get("faellig") or "")
        text = str(form.get("aufgabe") or "").strip()
        if faellig:
            try:
                faellig = date.fromisoformat(faellig).isoformat()
            except ValueError:
                raise ClassroomError(400, "Ungültiges Datum.")
            if not date.today().isoformat() <= faellig <= expires:
                raise ClassroomError(400, "Die Frist muss zwischen heute und dem Löschdatum liegen.")
        if not gruppe_id and (ziel or faellig or text):
            raise ClassroomError(400, "Bitte eine Lerngruppe wählen.")
        datei = form.get("datei") == "ja"
        if datei and not text:
            raise ClassroomError(400, "Für einen Datei-Upload bitte einen Abgabeauftrag eintragen.")
        if len(text) > 2000:
            raise ClassroomError(400, "Für eine Abgabe maximal 2000 Zeichen verwenden.")
        if any(not re.fullmatch(r"[1-9][0-9]{0,17}", mid) for mid in ziel):
            raise ClassroomError(400, "Teilgruppe prüfen.")
        niveau = str(form.get("niveau") or "")
        if niveau and (not gruppe_id or niveau not in {"Basis", "Standard", "Erweiterung", "Förderung"}):
            raise ClassroomError(400, "Niveau prüfen.")
        ausgabe = dict(datei=datei, niveau=niveau, ziel=list(map(int, ziel)) or None, portal=bool(gruppe_id), aufgabe=text, faellig=faellig)
        reader = classroom_reader(settings)
        auswahl = None
        if "planung" in form:
            auswahl = pruefe_auswahl(db, settings, request.state.lehrer_id, form, reader)
            pos_werte = list(auswahl)
        positionen = positionen_aus_text(settings.webroot, "\n".join(str(v) for v in pos_werte), reader=reader)
        if auswahl:
            for pos, entry in zip(positionen, auswahl.values(), strict=True):
                if position_url(pos) != entry["ziel"][1]:
                    raise ClassroomError(409, "Die Übung hat sich geändert. Bitte wähle sie erneut aus.")
                pos["titel"] = entry["title"]
                pos["planung"] = int(form["planung"])
        elif "begleitkurs" in form:
            kurs = begleitkurs(db, request.state.lehrer_id, form["begleitkurs"]) if settings.product == "classroom" else None
            if not kurs:
                raise ClassroomError(409, "Der Kurs ist nicht mehr verfügbar. Bitte die Zuordnung prüfen.")
            for pos in positionen:
                pos["begleitkurs"] = kurs.id
        auftrag, code = create_auftrag(db, settings, lehrer_id=request.state.lehrer_id, titel=titel, modus=modus,
                                       positionen=positionen, gruppe_id=gruppe_id, expires=expires, ausgabe=ausgabe)
    except ClassroomError as e:
        body = f"<h1>Fehler</h1><p class='fehler'>{html.escape(e.code)}</p>" \
               "<p><a href='/classroom?neu=1'>Zurück</a></p>"
        return HTMLResponse(_cr_page("Fehler", body, request, app), status_code=e.status)
    LOG.info("classroom auftrag angelegt: id=%d modus=%s positionen=%d", auftrag["id"], modus, len(positionen))
    return _praesentation(request, app, auftrag, code, neu=True)


def _praesentation(request, app, auftrag, code, *, neu=False):
    from .qr import qr_svg

    titel = "Auftrag angelegt" if neu else "Neuer Beitrittscode"
    clear = f" data-geleert='{request.state.lehrer_id}'" if neu else ""
    pfad = f"/classroom/auftraege/{auftrag['id']}"
    url = app.state.settings.base_url + "/classroom.html"
    zugang = '<p>Über Moodle starten</p>'
    gruppe = app.state.db.execute("SELECT gruppe FROM classroom_gruppenauftraege WHERE auftrag=?",
                                  (auftrag["id"],)).fetchone()
    if auftrag["modus"] != "lti":
        qr = qr_svg(url + "#code=" + code + ("&gruppe=1" if gruppe else ""))
        zugang = f"""<div class="qr-code" role="img" aria-label="QR-Code zum Beitritt">{qr}</div>
            <p>QR-Code scannen oder Code auf <strong>{html.escape(url)}</strong> eingeben</p>"""
    if gruppe:
        zugang += "<p>Danach gibst du den Code von deiner Karte ein.</p>"
    moodle = (f"<p>Für Moodle eintragen <code>classroom={html.escape(code)}</code></p>"
              if auftrag["modus"] != "code" else "")
    body = f"""
      <h1{clear}>{titel}</h1>
      <section id="beamer" data-count="{pfad}/matrix.json?anzahl=1">
        <h2>{html.escape(auftrag['titel'])}</h2>
        {zugang}
        <p class='code-anzeige'><code>{html.escape(code)}</code></p>
        <p id="anzahl" role="status"></p>
        <button id="kopieren">Code kopieren</button>
        <button id="vollbild">Vollbild</button>
      </section>
      {moodle}
      <p>Der Code wird nur hier angezeigt. Speichere ihn vor dem Verlassen dieser Seite.</p>
      <p><a class="knopf" target="_blank" rel="noopener" href="{pfad}">Live-Unterricht öffnen ↗</a>
      {ursprung(app.state.db, request.state.lehrer_id, auftrag["positionen"], gruppe[0] if gruppe else None, dashboard=True) if app.state.settings.product == "classroom" else ""}
      <a href="/classroom#auftraege">Meine Aufträge</a></p>
      <script src="/classroom-katalog.js?v={asset_version()}" defer></script>"""
    return HTMLResponse(_cr_page(titel, body, request, app), headers={"Cache-Control": "no-store"})


def _zelle_html(z: dict) -> str:
    return (f"<td class='st-{html.escape(z['status'])}'>{html.escape(z['status'].replace('_', ' '))}"
            + (f" <details><summary>Ergebnis</summary><span class='zahl'>{_ergebnis(z['zaehler'])}</span></details>" if z["zaehler"] else "")
            + "</td>")


def _matrix_daten(db: sqlite3.Connection, auftrag: dict, nrps: frozenset | None = None) -> dict:
    """Eine Datenquelle für HTML-Render (initial) und matrix.json (Auto-Update per Poll):
    pro Zeile bereits gerendertes HTML, damit beide Ansichten identisch aussehen.
    `nrps`: Pseudonyme aller Kurs-Learner (NRPS) — davon fehlende erscheinen als
    „nicht begonnen“ (nur Anzeige, nichts wird persistiert)."""
    pos = auftrag["positionen"]
    fehler = Counter()
    zeilen = []
    for m in fortschrittsmatrix(db, auftrag["id"], len(pos)):
        for cell in m['zellen']:
            fehler.update(cell['zaehler'].get('fehler', {}))
        zellen_html = "".join(_zelle_html(z) for z in m["zellen"])
        zeilen.append({
            "kopf": f"<td>{html.escape(m['pseudonym'])} <span class='quelle'>{html.escape(m['quelle'])}</span></td>",
            "zellen_html": zellen_html,
            "zellen": m["zellen"],
            "pseudonym": m["pseudonym"],
            "quelle": m["quelle"],
            "nicht_begonnen": False,
        })
    roster = db.execute("""SELECT m.kuerzel FROM classroom_gruppenauftraege g
        JOIN classroom_mitglieder m ON m.gruppe=g.gruppe WHERE g.auftrag=? AND """ + ZUGEWIESEN, (auftrag["id"],)).fetchall()
    quelle = "gruppe" if roster else "lti"
    if roster:
        nrps = {r[0] for r in roster}
    if nrps:
        schon = {z["pseudonym"] for z in zeilen if z["quelle"] == quelle}
        for p in sorted(nrps - schon):
            zellen_html = "".join(_zelle_html({"status": "offen", "zaehler": {}}) for _ in pos)
            zeilen.append({
                "kopf": (f"<td>{html.escape(p)} "
                         f"<span class='quelle'>{quelle} · nicht begonnen</span></td>"),
                "zellen_html": zellen_html,
                "zellen": [{"status": "offen", "zaehler": {}} for _ in pos],
                "pseudonym": p,
                "quelle": quelle,
                "nicht_begonnen": True,
            })
        zeilen.sort(key=lambda z: (z["nicht_begonnen"], z["pseudonym"]))
    anzahl = Counter()
    for z in zeilen:
        fertig = sum(f["status"] == "erledigt" for f in z["zellen"])
        begonnen = any(f["status"] != "offen" for f in z["zellen"])
        status = "fertig" if fertig == len(pos) else "aktiv" if begonnen else "offen"
        anzahl[status] += 1
        anzahl["beitritt"] += not z["nicht_begonnen"]
        z["status"] = status
        z["fertig"] = fertig
    zahlen = "".join(f"<div><strong>{anzahl[key]}</strong>{label}</div>"
                     for key, label in [("beitritt", "Beigetreten"), ("aktiv", "In Arbeit"),
                                        ("fertig", "Fertig"), ("offen", "Nicht begonnen")])
    ranking_html = ''.join(f'<li>{html.escape(typ)}: {count}</li>' for typ, count in haeufigste_fehler(fehler))
    return {
        "titel": auftrag["titel"],
        "positionen": [p["titel"] for p in pos],
        "zeilen": zeilen,
        "ranking_html": ranking_html,
        "leer": not zeilen,
        "zahlen": zahlen,
        "n_spalten": len(pos) + 2,
        "ts": time.time(),
    }


def _nrps_pseudonyme(request: Request, app, auftrag: dict) -> frozenset | None:
    """NRPS-Pseudonyme nur für Deep-Linking-Aufträge mit gespeicherter memberships_url."""
    if not (auftrag.get("lti_ref") and auftrag.get("lti_memberships_url")):
        return None
    from .plugin_adapters.lti.nrps import NrpsCache, lti_pseudonyme_set
    cache = getattr(app.state, "nrps_cache", None)
    if cache is None:
        cache = app.state.nrps_cache = NrpsCache()
    try:
        return lti_pseudonyme_set(app.state.settings, auftrag, cache)
    except Exception:   # NRPS-Ausfall darf die Matrix nie blockieren
        return None


def _schwere_aufgaben(db, settings, auftrag) -> str:
    """Ergebnisse je Aufgabe der Tests und Kopfübungen, schwerste zuerst. Es zählt der erste Versuch."""
    from .kompetenztests import kompetenztitel
    teile = []
    for pos, zeilen in je_kompetenz(db, auftrag["id"]).items():
        if pos >= len(auftrag["positionen"]):
            continue
        position = auftrag["positionen"][pos]
        titel = kompetenztitel(settings, position)
        balken = "".join(
            f"<label>{html.escape(titel.get(z['kompetenz'], z['kompetenz']))}: {z['quote']:.0%} richtig"
            f" <small>({z['personen']} Personen)</small><progress max='1' value='{z['quote']:.3f}'></progress></label>"
            for z in zeilen)
        teile.append(f"<article><strong>{html.escape(position.get('titel') or '')}</strong><div class='quoten'>{balken}</div></article>")
    return ("<h2>Welche Aufgabe fiel schwer?</h2><p>Erster Versuch, schwerste Aufgabe zuerst.</p>" + "".join(teile)
            + "<h2>Übungen im Überblick</h2>") if teile else ""


def _rueckkehrcodes(db, settings, auftrag_id: int) -> str:
    """Zum Nachschlagen, wenn ein Kind seinen Code vergessen hat. Steht nicht in der Live-Ansicht am Beamer."""
    kuerzel = [name for name, in db.execute(
        "SELECT pseudonym FROM classroom_pseudonyme WHERE auftrag_id=? AND quelle='code' ORDER BY pseudonym", (auftrag_id,))]
    if not kuerzel:
        return ""
    zeilen = "".join(f"<tr><th>{html.escape(name)}</th><td><code>{rueckkehrcode(settings, auftrag_id, name)}</code></td></tr>"
                     for name in kuerzel)
    return ("<details class='gruppe'><summary>Rückkehrcodes anzeigen</summary><p>Mit Kürzel und Rückkehrcode macht ein "
            "Kind auf einem anderen Gerät weiter. Nicht am Beamer zeigen.</p><table class='liste'><tbody>"
            f"{zeilen}</tbody></table></details>")


def auftrag_detail(request: Request, app, auftrag_id: int) -> HTMLResponse:
    from classroom_core.lernstatistik import analyse_html, auftragsgruppen, auftragsmatrix_html
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    auftrag = get_auftrag(db, auftrag_id)
    if not auftrag:
        return HTMLResponse(_cr_page("Fehler", "<p>Auftrag nicht gefunden.</p>", request, app), status_code=404)
    daten = _matrix_daten(db, auftrag, _nrps_pseudonyme(request, app, auftrag))
    kopf = "".join(f"<th scope='col'>{html.escape(t)}</th>" for t in daten["positionen"])
    zeilen = "".join(
        f"<tr data-status='{z['status']}' data-fertig='{z['fertig']}'>{z['kopf']}"
        f"<td>{z['fertig']} / {len(daten['positionen'])}</td>{z['zellen_html']}</tr>"
        for z in daten["zeilen"])
    gruppen = auftragsgruppen(db, auftrag_id, auftrag['positionen'], lokal=True)
    analyse = []
    for gruppe in gruppen:
        balken = []
        for schluessel, label in [('ok0', 'Ohne Hilfe'), ('okHint', 'Mit Hilfe'), ('wrong', 'Falsch')]:
            wert = gruppe[schluessel + '_quote']
            if wert is not None:
                balken.append(f"<label>{label} {wert:.0%}<progress class='{schluessel}' max='1' value='{wert}'></progress></label>")
        if balken:
            analyse.append(f"<article><strong>{html.escape(gruppe['titel'])}</strong><div class='quoten'>{''.join(balken)}</div></article>")
    pfad = f"/classroom/auftraege/{auftrag_id}"
    titel = html.escape(auftrag['titel'])
    modus = MODI[auftrag['modus']]
    bindung = db.execute("""SELECT g.id,g.name FROM classroom_gruppen g
        JOIN classroom_gruppenauftraege a ON a.gruppe=g.id WHERE a.auftrag=? AND g.lehrer_id=?""",
        (auftrag_id, request.state.lehrer_id)).fetchone()
    if bindung:
        ausgabe = db.execute("SELECT faellig,niveau,teilgruppe FROM classroom_ausgaben WHERE auftrag=?",
                              (auftrag_id,)).fetchone()
        modus = (f'<a href="/classroom/gruppen/{bindung[0]}">{html.escape(bindung[1])}</a>'
                 ' · mit Codekarte')
        if ausgabe:
            faellig, niveau, teilgruppe = ausgabe
            modus += " · Teilgruppe" if teilgruppe else " · gesamte Gruppe"
            if niveau:
                modus += " · " + html.escape(niveau)
            modus += f' · <a href="/classroom/gruppen/{bindung[0]}#abgaben">Schülerstart &amp; Abgaben</a>'
            if faellig:
                modus += " · fällig " + html.escape(faellig)
    ablauf = ".".join(reversed(auftrag['expires'].split("-")))
    body = f"""
      <a href='/classroom#auftraege'>← Meine Aufträge</a>
      <h1>{titel}</h1>
      {ursprung(db, request.state.lehrer_id, auftrag["positionen"], bindung[0] if bindung else None, dashboard=True) if app.state.settings.product == "classroom" else ""}
      <nav class="seitenwechsel unterricht" aria-label="Auftragsbereiche">
        <a href="#live">Live-Unterricht</a><a href="#auswertung">Auswertung</a><a href="#verwaltung">Verwaltung</a>
      </nav>
      <section id="live">
        <div id="zahlen" class="zahlen">{daten['zahlen']}</div>
        <div class="werkzeuge">
          <select id="matrix-filter" aria-label="Fortschritt filtern">
            <option value="">Alle anzeigen</option><option value="aktiv">In Arbeit</option>
            <option value="fertig">Fertig</option><option value="offen">Nicht begonnen</option>
          </select>
          <select id="matrix-sort" aria-label="Sortierung">
            <option value="">Beitrittsreihenfolge</option><option value="auf">Wenigste erledigt zuerst</option>
            <option value="ab">Meiste erledigt zuerst</option><option value="name">Kürzel A–Z</option>
          </select>
          <span id='matrix-stand'>Stand beim Öffnen · Aktualisierung alle 10 Sekunden</span>
        </div>
        <div class="tablewrap livebox" tabindex="0" role="region" aria-label="Fortschritt nach Übung">
          <table class='liste matrix' id='matrix-tabelle'><thead><tr><th scope="col">Kürzel</th><th>Erledigt</th>{kopf}</tr></thead>
          <tbody id='matrix-body'>{zeilen or "<tr><td colspan='%d'>Noch keine Teilnahmen.</td></tr>" % daten["n_spalten"]}</tbody></table>
        </div>
        <p id="keine" hidden>Keine passenden Teilnahmen.</p>
        <p class="hinweis">„Nicht begonnen“ umfasst beigetretene Personen ohne Start und, falls verfügbar, weitere Mitglieder der Lerngruppe oder des Moodle-Kurses.
        Der Status kann manuell geändert werden. Ergebnisse zeigen die letzte abgeschlossene Runde.
        Bei Gruppenaufträgen bestimmt der persönliche Code das Kürzel. Bei offenen Aufträgen ist es frei gewählt. Moodle ordnet das Schulkonto zu.</p>
        <div id='fehler-ranking'>{'<h2>Häufige Fehler in den letzten Runden</h2><ul>' + daten['ranking_html'] + '</ul>' if daten['ranking_html'] else ''}</div>
      </section>
      <section id="auswertung">
        <p>Stand beim Seitenaufruf · <a href="{pfad}?aktuell={int(daten['ts'])}#auswertung">Neu laden</a></p>
        {_schwere_aufgaben(db, app.state.settings, auftrag)}
        {''.join(analyse) or '<p>Quoten erscheinen ab drei Beobachtungen.</p>'}
        <details class="gruppe"><summary>Statistik, Hinweise und Kommentare</summary>
          <p>Alle erfassten Runden · Median der Rundenmittel je Aufgabe</p>{analyse_html(gruppen)}
        </details>
        {auftragsmatrix_html(db, auftrag_id, auftrag['positionen'])}
        <details class="gruppe"><summary>Technische Übungsdaten</summary>{_player_html(db, auftrag)}</details>
      </section>
      <section id="verwaltung">
        <h2>Zugang und Gültigkeit</h2><p>{modus} · gültig bis {ablauf}</p>
        <a class="knopf" href="{pfad}/export.csv">CSV-Export</a>
        <a class="knopf" href="/classroom?neu=1&amp;kopie={auftrag_id}#auswahl">Auftrag duplizieren</a>
        {_rueckkehrcodes(db, app.state.settings, auftrag_id)}
        <details class="gruppe"><summary>Beitrittscode erneuern</summary>
          <form method="post" action="{pfad}/code-neu">
            <label><input required type="checkbox"> Der bisherige Code wird ungültig.</label>
            <button>Neuen Code erstellen</button>
          </form>
        </details>
        <details class="gruppe gefahr"><summary>Auftrag löschen</summary>
          <form method="post" action="{pfad}/loeschen">
            <label><input required type="checkbox"> „{titel}“ mit allen Fortschritten, Runden und Bewertungen unwiderruflich löschen.</label>
            <button>Endgültig löschen</button>
          </form>
        </details>
      </section>
      <script src='/classroom-katalog.js?v={asset_version()}' defer data-url='{pfad}/matrix.json'></script>"""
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


def auftrag_matrix_json(request: Request, app, auftrag_id: int) -> JSONResponse:
    """Auto-Update der Fortschrittsmatrix: liefert dieselben Daten wie die Detailseite
    als JSON (nur Pseudonyme, keine Identitätsdaten)."""
    denied = _cr_require(request, app, auftrag_id)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    auftrag = get_auftrag(db, auftrag_id)
    if not auftrag:
        return JSONResponse({"detail": "Auftrag nicht gefunden."}, status_code=404, headers=SECURITY_HEADERS)
    if request.query_params.get("anzahl") == "1":
        count = db.execute("SELECT COUNT(*) FROM classroom_pseudonyme WHERE auftrag_id=?", (auftrag_id,)).fetchone()[0]
        return JSONResponse({"anzahl": count}, headers=SECURITY_HEADERS)
    daten = _matrix_daten(db, auftrag, _nrps_pseudonyme(request, app, auftrag))
    return JSONResponse({
        "titel": daten["titel"],
        "zahlen": daten["zahlen"],
        "zeilen": [{key: z[key] for key in ("status", "fertig", "kopf", "zellen_html")} for z in daten["zeilen"]],
        "ranking_html": daten["ranking_html"],
        "leer": daten["leer"],
        "n_spalten": daten["n_spalten"],
        "ts": daten["ts"],
    }, headers=SECURITY_HEADERS)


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
        zuordnung = 'Lerngruppe' if m['quelle'] == 'gruppe' else 'Moodle/LTI' if m['quelle'] == 'lti' else 'Freies Üben ohne Identitätsnachweis'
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
    return _praesentation(request, app, get_auftrag(app.state.db, auftrag_id), code)
