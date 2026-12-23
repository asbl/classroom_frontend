"""Druckansicht für ein einzelnes Mitglied der eigenen Lerngruppe."""

from datetime import date
from html import escape

from fastapi import Request
from fastapi.responses import HTMLResponse

from classroom_core.classroom_basis import asset_version
from classroom_core.lernstand5 import BEREICHE, stufen
from .classroom_konten import _cr_require
from .foerderplaene import PLAENE
from .foerdervergleich import abgeschlossen, foerderstand
from .lernstand_ui import BEDARF


def _tabelle(kopf, zeilen):
    spalten = "".join(f'<th scope="col">{titel}</th>' for titel in kopf)
    body = []
    for name, *werte in zeilen:
        zellen = "".join(f'<td data-label="{titel}">{wert}</td>'
                         for titel, wert in zip(kopf[1:], werte, strict=True))
        body.append(f'<tr><th scope="row">{name}</th>{zellen}</tr>')
    return f'<table><thead><tr>{spalten}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def _lernstand(tests):
    tag, *punkte = tests[0]
    kopf = ["Bereich"]
    if len(tests) == 2:
        kopf.append(f"{date.fromisoformat(tests[1][0]):%d.%m.%Y}")
    kopf.append(f"{date.fromisoformat(tag):%d.%m.%Y}")
    if len(tests) == 2:
        kopf.append("Änderung")
    kopf.append("Stufe zuletzt")
    zeilen, ziele = [], []
    for i, ((name, maximum), wert, stufe) in enumerate(zip(BEREICHE, punkte, stufen(punkte), strict=True)):
        zeile = [name, f"{wert}/{maximum}"]
        if len(tests) == 2:
            alt = tests[1][i+1]
            zeile.insert(1, f"{alt}/{maximum}")
            zeile.append(f"{wert-alt:+d}" if wert != alt else "±0")
        zeilen.append([*zeile, stufe])
        if stufe in BEDARF:
            ziel = PLAENE[i][1][stufe][0]
            ziele.append(f"<li><strong>{name}</strong> · {escape(ziel)}</li>")
    empfehlung = ("<ul>" + "".join(ziele) + "</ul>" if ziele else
                  "<p>Der letzte Test zeigt in keinem Bereich einen besonderen Förderbedarf.</p>")
    hinweis = (" Die Änderung zeigt den Unterschied in Punkten." if len(tests) == 2
               else " Bisher liegt ein Test vor.")
    return ('<section><h2>Testergebnisse</h2>' + _tabelle(kopf, zeilen)
            + f'<p class="note">Die zweite Zahl gibt jeweils die Höchstpunktzahl an.{hinweis}</p></section>'
              '<section class="goals"><h2>Empfohlene Übungsziele</h2>' + empfehlung + '</section>')


def _auftrag(v, ende, aktiv):
    status = "Aktiv bis" if aktiv else "Beendet am"
    nach = v.nachtest
    test = f"Ausgangstest {v.basis.datum:%d.%m.%Y}" if v.basis else "Ausgangstest gelöscht"
    if nach:
        test += f" · Nachtest {nach.datum:%d.%m.%Y}"
    elif v.basis:
        test += " · Nachtest offen"
    zeilen = []
    for i, aktivitaet in sorted(v.uebungen.items()):
        name, maximum = BEREICHE[i]
        vorher = f"{v.basis.punkte[i]}/{maximum}" if v.basis else "–"
        nachher = f"{nach.punkte[i]}/{maximum}" if nach else "–"
        w = (v.ergebnisse or {}).get(i)
        runden = str(w.runden) if w else "–"
        quote = selbst = "–"
        if w and w.richtig is not None:
            prozent = f"{100 * w.richtig / w.versuche:.1f}".replace(".", ",")
            quote = f"{w.richtig}/{w.versuche} ({prozent} %)"
        if w and w.selbst is not None:
            selbst = f"{w.selbst}/{w.versuche}"
        geuebt = f"{sum(aktivitaet)}/{len(aktivitaet)}" if any(aktivitaet) else "–"
        zeilen.append([name, vorher, nachher, geuebt, runden, quote, selbst])
    tabelle = _tabelle(["Bereich", "Vorher", "Nachher", "Geübt", "Runden", "Richtig", "Ohne Hilfe"], zeilen)
    if not zeilen:
        tabelle = "<p>Keine eindeutige Bereichszuordnung möglich.</p>"
    elif sum(map(len, v.uebungen.values())) < v.gesamt:
        tabelle += '<p class="note">Übungen ohne eindeutige Zuordnung fehlen in der Tabelle.</p>'
    return (f'<article><h3>Vergabe {v.vergabe:%d.%m.%Y} · {status} {ende:%d.%m.%Y}</h3>'
            f'<p>{test} · {v.erledigt} von {v.gesamt} Übungen erledigt</p>{tabelle}</article>')


def _bericht(db, gid, mid, gruppe, alias, tests):
    version = asset_version()
    auftraege = [_auftrag(v, v.ende, True) for _, personen in foerderstand(db, gid, mid).values()
                 for v in personen]
    auftraege.extend(_auftrag(v, ende, False) for _, ende, _, v in abgeschlossen(db, gid, mid))
    verlauf = ""
    if auftraege:
        verlauf = ('<h2>Förderaufträge</h2><p class="note">„Erledigt“ zeigt den zuletzt gemeldeten Stand. '
                   '„Geübt“ zählt Übungen mit gespeicherten Runden. Liegt ein Nachtest vor, zählen nur Runden '
                   'bis zum Vortag. Die Ergebnisse enthalten auch Wiederholungen. „Ohne Hilfe“ zählt '
                   'selbstständig richtige Versuche. Ein Strich steht für fehlende Angaben.</p>'
                   + "".join(auftraege))
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Förderbericht · Lernstand 5 Mathematik</title>
<link rel="stylesheet" href="/classroom-foerderbericht.css?v={version}">
<script defer src="/classroom-foerderbericht.js?v={version}"></script></head>
<body><nav><a href="/classroom/gruppen/{gid}/erhebungen?ansicht=verlauf&amp;mitglied={mid}">← Einzelverlauf</a>
<button type="button" hidden>Drucken / als PDF speichern</button>
<small>Für einen Ausdruck ohne Webadresse die Kopf- und Fußzeilen im Druckdialog ausschalten.</small>
<noscript>Drucken über das Browsermenü</noscript></nav>
<main><header><p>Lernstand 5 · Mathematik</p><h1>Förderbericht</h1>
<div><strong>{escape(alias)} · {escape(gruppe)}</strong><span>Stand {date.today():%d.%m.%Y}</span></div></header>
{_lernstand(tests)}{verlauf}
<section class="notes"><h2>Vereinbarungen</h2><p>Nächstes Übungsziel und Unterstützung</p>
<div></div><div></div><p>Nächster Gesprächstermin</p><div></div></section>
<footer>Vertraulich · Für das persönliche Fördergespräch</footer></main></body></html>"""


def registrieren(app):
    @app.get("/classroom/gruppen/{gid}/erhebungen/bericht/{mid}")
    async def bericht(request: Request, gid: int, mid: int):
        if app.state.settings.product != "classroom" or not all(0 < i < 2**63 for i in (gid, mid)):
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        with app.state.db as db:
            person = db.execute("""SELECT g.name,m.kuerzel FROM classroom_gruppen g
                JOIN classroom_mitglieder m ON m.gruppe=g.id
                WHERE g.id=? AND g.lehrer_id=? AND m.id=?
                AND NOT EXISTS (SELECT 1 FROM classroom_archiv WHERE gruppe=g.id)""",
                (gid, request.state.lehrer_id, mid)).fetchone()
            if not person:
                return HTMLResponse("Nicht gefunden.", 404)
            tests = db.execute("""SELECT datum,subtraktion,multiplikation,division,operationen,zahlen
                FROM classroom_lernstand5 WHERE mitglied=? ORDER BY datum DESC LIMIT 2""", (mid,)).fetchall()
            if not tests:
                return HTMLResponse("Noch kein Test vorhanden.", 404)
            html = _bericht(db, gid, mid, *person, tests)
        return HTMLResponse(html, headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})
