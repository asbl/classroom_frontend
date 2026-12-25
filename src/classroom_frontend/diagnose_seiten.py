"""Diagnose & Förderung einer Lerngruppe aus vorhandenen Bausteinen.

Ein Test wird als Gruppenauftrag mit einer Position je Kompetenz vergeben. Damit stehen die Punkte
je Kompetenz in den Übungsrunden und es braucht keine eigene Tabelle. Plugins ergänzen die Seite
über ``punkte.DIAGNOSE``.
"""

import json
import random
import re
from collections import Counter
from datetime import date
from html import escape

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.catalog import classroom_reader
from classroom_core.catalog.schema_v1 import stunden_id, test_pfad
from classroom_core.classroom_basis import ClassroomError, create_auftrag, expires_aus_tagen
from classroom_core.kompetenztest import TestFehler, bestanden, lade_test, test_bytes

from . import erweiterungspunkte as punkte
from .classroom_konten import _cr_page, _cr_require
from .lerngruppen import gruppen

BASIS = "/classroom/diagnose"
DRUCKBARE_GRAFIKEN = {None, "punktefeld", "rechenstrich", "tabelle"}
# Wofür sich ein Test eignet, nach Testtitel. Tests ohne Eintrag erscheinen ohne Satz.
EIGNUNG = {
    "Grundrechenarten: Teste dich":
        "Geeignet vor der Klassenarbeit, um Lücken beim Multiplizieren, Dividieren und bei Potenzen zu finden.",
    "Kopfübung: Multiplikation":
        "Geeignet als kurze Wiederholung, um Einmaleins, Malkreuz und Rechenvorteile zu überprüfen.",
    "Kopfübung: Ganzzahlige Exponenten":
        "Geeignet als kurze Wiederholung zu negativen Exponenten und Grundlagen wie Brüchen und linearen Gleichungen.",
    "Potenzen, Wurzeln und Gleichungen: Teste dich":
        "Geeignet vor der Klassenarbeit, um Lücken bei Potenzgesetzen, Wurzeln, Gleichungen und Potenzfunktionen "
        "zu finden.",
    "Objekte, Suchen und Sortieren: Teste dich":
        "Geeignet vor der Klausur, um Lücken bei Klassen und Objekten, Such- und Sortierverfahren und deren Aufwand "
        "zu finden.",
}


def _laden(settings, klasse, name):
    data = test_bytes(settings, klasse, name)
    try:
        return lade_test(data) if data is not None else None
    except TestFehler:
        return None


def tests(settings):
    """{(klasse, name): (Test, Vorlage für Auftragspositionen)} aus den veröffentlichten Inhalten."""
    reader = classroom_reader(settings)
    out = {}
    for klasse in reader.scopes():
        for stunde in (reader.manifest_v1(klasse) or {}).get("stunden") or []:
            for u in stunde.get("uebungen") or []:
                url = str(u.get("url") or "")
                ziel = (test_pfad("/" + url.split("?")[0].lstrip("/"), klasse) or ())[:2]
                if not ziel or not u.get("set") or ziel in out:
                    continue
                if test := _laden(settings, *ziel):
                    out[ziel] = (test, {"klasse": klasse, "stunde": stunden_id(stunde), "set": u["set"],
                                        "url": url.split("?")[0], **({"v": u["v"]} if u.get("v") else {})})
    return out


def stand(db, gid):
    """Neuestes Ergebnis je Kompetenz: (Spalten {(test, id): (Kompetenz, Testname)},
    {(mitglied, test, id): (Punkte, möglich, Zeit, erkannte Fehler)}).

    Je Diagnoseauftrag zählt der vom Server gewertete erste Versuch."""
    spalten, werte = {}, {}
    for aid, positionen in db.execute("""SELECT a.id,a.positionen FROM classroom_gruppenauftraege g
            JOIN classroom_auftraege a ON a.id=g.auftrag WHERE g.gruppe=? ORDER BY a.id""", (gid,)).fetchall():
        kompetenz = {}
        for i, pos in enumerate(json.loads(positionen)):
            if d := pos.get("diagnose"):
                kompetenz[i] = (d["test"], d["id"])
                spalten[kompetenz[i]] = (pos["titel"], d.get("titel") or d["test"])
        if not kompetenz:
            continue
        for mid, pos, n, ok, zeit, fehler in db.execute("""SELECT m.id,r.pos,json_extract(r.daten,'$.bearbeitet'),
                json_extract(r.daten,'$.geloest'),r.erstellt,json_extract(r.daten,'$.fehler') FROM classroom_runden r
                JOIN classroom_pseudonyme p ON p.id=r.pseudonym_id AND p.quelle='gruppe'
                JOIN classroom_mitglieder m ON m.gruppe=? AND m.kuerzel=p.pseudonym
                WHERE p.auftrag_id=? AND r.runde='diagnose'""", (gid, aid)):
            if pos in kompetenz and n:
                schluessel = (mid, *kompetenz[pos])
                if schluessel not in werte or zeit >= werte[schluessel][2]:
                    werte[schluessel] = (ok or 0, n, zeit, json.loads(fehler or "[]"))
    return spalten, werte


def _karten(alle, gid):
    karten = []
    for (klasse, name), (test, _) in sorted(alle.items()):
        druck = ""
        if all((a.grafik.art if a.grafik else None) in DRUCKBARE_GRAFIKEN
               for k in test.kompetenzen for _, v in k.aufgaben for a in v):
            basis = f"{BASIS}/druck/{klasse}/{name}"
            formen = "AB" if any(len(v) > 1 for k in test.kompetenzen for _, v in k.aufgaben) else "A"
            druck = "".join(f'<a href="{basis}?form={f}">Drucken {f}</a><a href="{basis}?form={f}&amp;loesung=1">'
                            f'Lösungen {f}</a>' for f in formen)
        ident = f"vergeben-{len(karten)}"
        eignung = f"<p>{escape(EIGNUNG[test.titel])}</p>" if test.titel in EIGNUNG else ""
        karten.append(f'<section><h3>{escape(test.titel)}</h3><p class="kmeta">Klasse {int(klasse[7:])} · '
                      f'{len(test.kompetenzen)} Kompetenzen</p>{eignung}<form method="post" id="{ident}">'
                      f'<input type="hidden" name="gruppe" value="{gid}">'
                      f'<input type="hidden" name="test" value="{klasse}/{name}"></form><div class="werkzeuge">'
                      f'<button class="knopf" form="{ident}">An Gruppe vergeben</button>'
                      f'<a href="/classroom/test/{klasse}/{name}">Ansehen</a>{druck}</div></section>')
    return "".join(karten)


def _fehler(namen):
    """Erkannte Fehler einer Zelle, häufige zuerst. Mehrfach heißt: eher ein Muster als ein Versehen."""
    return "".join(f'<small class="quelle">{escape(name)}{f" ({n}-mal)" if n > 1 else ""}</small>'
                   for name, n in Counter(namen).most_common())


def _raster(personen, spalten, werte, gid):
    if not spalten:
        return ""
    kopf, bedarf = [], []
    mehrere = len({test for test, _ in spalten}) > 1
    for (test, kid), (titel, testname) in spalten.items():
        offen = [mid for mid, _ in personen
                 if (w := werte.get((mid, test, kid))) and not bestanden(w[0], w[1])]
        zusatz = f"<br><small>{escape(testname)}</small>" if mehrere else ""
        kopf.append(f"<th>{escape(titel)}{zusatz}</th>")
        bedarf.append(f'<td><a href="/classroom?neu=1&amp;lerngruppe={gid}&amp;ziel={",".join(map(str, offen))}'
                      f'#katalog">Fördern ({len(offen)})</a></td>' if offen else "<td>–</td>")
    fuss = f"<tfoot><tr><th></th>{''.join(bedarf)}</tr></tfoot>" if any("<a " in z for z in bedarf) else ""
    zeilen = []
    for mid, alias in personen:
        zellen = []
        for test, kid in spalten:
            w = werte.get((mid, test, kid))
            zellen.append(f'<td class="st-{"erledigt" if bestanden(w[0], w[1]) else "in_arbeit"}">{w[0]}/{w[1]}'
                          f'{_fehler(w[3])}</td>'
                          if w else "<td>–</td>")
        zeilen.append(f"<tr><th>{escape(alias)}</th>{''.join(zellen)}</tr>")
    return ('<h2>Stand</h2><div class="tablewrap"><table class="liste matrix"><thead><tr><th>Kürzel</th>'
            f'{"".join(kopf)}</tr></thead><tbody>{"".join(zeilen)}</tbody>'
            f'{fuss}</table></div>')


def _foerderung(db, gid):
    """Laufende Förderaufträge und wer noch nicht geübt hat."""
    zeilen = []
    for aid, titel, ende in db.execute("""SELECT a.id,a.titel,a.expires FROM classroom_gruppenauftraege g
            JOIN classroom_auftraege a ON a.id=g.auftrag JOIN classroom_ausgaben x ON x.auftrag=a.id
            WHERE g.gruppe=? AND x.teilgruppe=1 AND a.expires>=? AND (x.niveau='Förderung'
                OR EXISTS (SELECT 1 FROM classroom_lernstand5_auftraege l WHERE l.auftrag=a.id))
            ORDER BY a.id DESC""", (gid, date.today().isoformat())).fetchall():
        personen = db.execute("""SELECT m.kuerzel, EXISTS(SELECT 1 FROM classroom_pseudonyme p
                    JOIN classroom_runden r ON r.pseudonym_id=p.id
                    WHERE p.auftrag_id=z.auftrag AND p.quelle='gruppe' AND p.pseudonym=m.kuerzel)
                OR EXISTS(SELECT 1 FROM classroom_abgaben b WHERE b.auftrag=z.auftrag AND b.mitglied=m.id)
            FROM classroom_zielgruppe z JOIN classroom_mitglieder m ON m.id=z.mitglied
            WHERE z.auftrag=? ORDER BY m.kuerzel""", (aid,)).fetchall()
        fehlt = ", ".join(escape(name) for name, geuebt in personen if not geuebt)
        zeilen.append(f'<tr><th><a href="/classroom/auftraege/{aid}">{escape(titel)}</a></th>'
                      f'<td>{sum(g for _, g in personen)} / {len(personen)}</td><td>{fehlt or "–"}</td>'
                      f'<td>{date.fromisoformat(ende):%d.%m.}</td></tr>')
    if not zeilen:
        return ""
    return ('<h2>Förderung</h2><div class="tablewrap"><table class="liste"><thead><tr><th>Auftrag</th>'
            f'<th>Geübt</th><th>Fehlt noch</th><th>Bis</th></tr></thead><tbody>{"".join(zeilen)}</tbody></table></div>')


_MARKUP = ((r"frac\{([^{}]*)\}\{([^{}]*)\}", r"<sup>\1</sup>⁄<sub>\2</sub>"), (r"\^\{([^{}]*)\}", r"<sup>\1</sup>"),
           (r"_\{([^{}]*)\}", r"<sub>\1</sub>"), (r"\*\*([^*]+)\*\*", r"<b>\1</b>"), (r"`([^`]+)`", r"<code>\1</code>"))


def _text(value):
    """Auszeichnungen der Testtexte wie in classroom-test.js, erst maskiert."""
    value = escape(str(value))
    for muster, ersatz in _MARKUP:
        value = re.sub(muster, ersatz, value)
    return value.replace("\n", "<br>")


def _grafik(g):
    if g is None:
        return ""
    if g.art == "punktefeld":
        return "<p>" + "<br>".join(" ".join("●" * g.spalten) for _ in range(g.zeilen)) + "</p>"
    if g.art == "rechenstrich":
        teile = [str(g.knoten[0])]
        for sprung, knoten in zip(g.spruenge, g.knoten[1:]):
            teile += [f"—— {escape(sprung)} →", str(knoten)]
        return f"<p>{' '.join(teile)}</p>"
    zeilen = "".join("<tr>" + "".join(f"<td>{_text(z)}</td>" for z in zeile) + "</tr>" for zeile in g.zeilen)
    return ('<table class="liste"><tr>' + "".join(f"<th>{_text(k)}</th>" for k in g.kopf) + f"</tr>{zeilen}</table>")


def _druckaufgabe(a, zufall, loesung):
    """Eine Aufgabe auf Papier; mit `loesung` sind die Antworten eingetragen."""
    def gemischt(werte):
        werte = list(werte)
        if not getattr(a, "fest", False):
            zufall.shuffle(werte)
        return werte

    teil = f'<li><p>{_text(a.text)}</p>' + (f'<pre>{escape(a.code)}</pre>' if a.code else "") + _grafik(a.grafik)
    if a.typ == "eingabe":
        for f in a.felder:
            wert = f"<b>{_text(f.loesung[0])}</b>" if loesung else "________"
            teil += f'<p>{_text(f.vor)} {wert} {_text(f.nach)}</p>'
    elif a.typ == "auswahl":
        teil += "".join(f'<p>{"☒" if loesung and o.richtig else "☐"} {_text(o.text)}</p>' for o in gemischt(a.optionen))
    elif a.typ == "zuordnung":
        for z in gemischt(a.zeilen):
            wahl = " ".join(f'{"☒" if loesung and x == z.loesung else "☐"} {_text(x)}' for x in a.kategorien)
            teil += f"<p>{_text(z.text)} &nbsp; {wahl}</p>"
    else:
        alle = gemischt((*a.zeilen, *a.stoerer))
        teil += "".join(f'<p>{(a.zeilen.index(z) + 1 if z in a.zeilen else "–") if loesung else "___"} '
                        f'{_text(z)}</p>' for z in alle)
    return teil + "</li>"


def _druckblatt(test, form, loesung):
    """Form A nimmt von jeder Aufgabe die erste Variante, Form B die zweite."""
    kopf = "Lösungen" if loesung else "Name: ______________ Datum: ________"
    teile = [f'<h1>{escape(test.titel)} · Form {"AB"[form]}</h1><p>{kopf}</p>']
    for k in test.kompetenzen:
        teile.append(f'<h2>{_text(k.titel)}</h2><ol>')
        teile += [_druckaufgabe(varianten[form % len(varianten)], random.Random(f"{k.id}/{nr}/{form}"), loesung)
                  for nr, varianten in k.aufgaben]
        teile.append("</ol>")
    return "".join(teile)


def _vergeben(app, owner, gid, ziel):
    test, vorlage = tests(app.state.settings)[ziel]
    positionen = [{**vorlage, "titel": k.titel, "url": f"{vorlage['url']}?kompetenzen={k.id}",
                   "set": f"{vorlage['set']}-{k.id}", "diagnose": {"test": "/".join(ziel), "id": k.id, "titel": test.titel}}
                  for k in test.kompetenzen]
    auftrag, _ = create_auftrag(
        app.state.db, app.state.settings, lehrer_id=owner, gruppe_id=gid, modus="code",
        titel=f"Diagnose: {test.titel}"[:120], positionen=positionen, expires=expires_aus_tagen(None),
        ausgabe={"ziel": None, "portal": True, "faellig": "", "aufgabe": ""})
    return auftrag["id"]


def registrieren(app):
    @app.get(BASIS)
    @app.post(BASIS)
    async def diagnose(request: Request):
        if app.state.settings.product != "classroom":
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        liste = gruppen(db, owner)
        form = await request.form() if request.method == "POST" else None
        wahl = str((form or request.query_params).get("gruppe") or (liste[0][0] if liste else ""))
        gid = next((g for g, _ in liste if str(g) == wahl), None)
        if wahl and gid is None:
            return HTMLResponse("Lerngruppe nicht verfügbar.", 404)
        if form is not None:
            ziel = tuple(str(form.get("test", "")).split("/"))
            if gid is None or ziel not in tests(app.state.settings):
                return HTMLResponse("Test nicht verfügbar.", 404)
            try:
                aid = _vergeben(app, owner, gid, ziel)
            except ClassroomError as error:
                return HTMLResponse(escape(error.code), error.status)
            return RedirectResponse(f"/classroom/auftraege/{aid}", 303)
        if gid is None:
            karten = "".join(beitrag(db, None)[0] for beitrag in punkte.DIAGNOSE)
            body = ('<h1>Diagnose &amp; Förderung</h1><p><a href="/classroom/gruppen">Zuerst eine Lerngruppe anlegen →</a></p>'
                    f'<div class="startkarten diagnosekarten">{karten}</div>')
        else:
            wechsel = "".join(f'<a href="{BASIS}?gruppe={g}"{" aria-current=\'page\'" if g == gid else ""}>{escape(n)}</a>'
                              for g, n in liste)
            personen = db.execute("SELECT id,kuerzel FROM classroom_mitglieder WHERE gruppe=? ORDER BY kuerzel",
                                  (gid,)).fetchall()
            plugins = [beitrag(db, gid) for beitrag in punkte.DIAGNOSE]
            karten = _karten(tests(app.state.settings), gid) + "".join(k for k, _ in plugins)
            body = ('<h1>Diagnose &amp; Förderung</h1>'
                    f'<nav class="seitenwechsel" aria-label="Lerngruppe">{wechsel}</nav>'
                    f'<div class="startkarten diagnosekarten">{karten or "<p>Noch keine Tests veröffentlicht.</p>"}</div>'
                    + _raster(personen, *stand(db, gid), gid) + "".join(s for _, s in plugins) + _foerderung(db, gid))
        return HTMLResponse(_cr_page("Diagnose & Förderung", body, request, app),
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin"})

    @app.get(BASIS + "/druck/{klasse}/{name}")
    async def druck(request: Request, klasse: str, name: str):
        if app.state.settings.product != "classroom":
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        if not (test := _laden(app.state.settings, klasse, name)):
            return HTMLResponse("Test nicht verfügbar.", 404)
        form = 1 if request.query_params.get("form") == "B" else 0
        blatt = _druckblatt(test, form, request.query_params.get("loesung") == "1")
        return HTMLResponse(_cr_page(test.titel, f'<div class="druckblatt">{blatt}</div>', request, app),
                            headers={"Cache-Control": "no-store"})
