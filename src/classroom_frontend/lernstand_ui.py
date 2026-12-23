"""Gemeinsame Navigation, Klassenüberblick und Einzelverlauf für Lernstand 5."""

from datetime import date
from html import escape

from fastapi.responses import HTMLResponse

from classroom_core.classroom_basis import asset_version
from classroom_core.lernstand5 import BEREICHE, stufen
from .classroom_konten import _cr_page
from .foerdervergleich import abgedeckt, abgeschlossen, foerderstand
from .cockpit import aufgaben, fortschritt

BEDARF = {"Lücken", "1a", "1b", "1"}


def seite(request, app, gid, gruppe, aktiv, body, status=200):
    basis = f"/classroom/gruppen/{gid}/erhebungen"
    links = (("", "Überblick"), ("/foerdergruppen", "Fördergruppen"), ("?ansicht=verlauf", "Einzelverlauf"))
    tabs = "".join(f'<a href="{basis}{pfad}" aria-current="{"page" if aktiv == i else "false"}">{text}</a>'
                   for i, (pfad, text) in enumerate(links))
    version = asset_version()
    inhalt = f"""<link rel="stylesheet" href="/classroom-lernstand.css?v={version}">
    <script defer src="/classroom-lernstand.js?v={version}"></script>
    <section class="ls" id="verlauf">
      <a href="/classroom/gruppen/{gid}">← {escape(gruppe)} · Lerngruppe</a>
      <div class="ls-row"><h1>Lernstand 5</h1><a class="ls-primary" href="{basis}?ansicht=eingabe">＋ Erhebung</a></div>
      <nav aria-label="Lernstand">{tabs}</nav>{body}
      <dialog aria-labelledby="ls-review">
        <h2 id="ls-review">Auftrag prüfen</h2><p>Teilnehmende · nur für die Lehrkraft sichtbar</p>
        <strong class="ls-recipients"></strong>
        <p class="ls-repeat" hidden></p>
        <div class="ls-card ls-note"><small>Auf der persönlichen Startseite</small><h3></h3><ol></ol></div>
        <p>Teststufen und andere Teilnehmende bleiben verborgen.</p>
        <p class="ls-retention" hidden></p>
        <div class="ls-row"><button type="button" class="ls-edit" autofocus>Auswahl ändern</button>
        <button type="button" class="ls-primary"></button></div>
      </dialog>
    </section>"""
    # Formulare benötigen auch in Browsern ohne Sec-Fetch-Site eine prüfbare eigene Herkunft.
    return HTMLResponse(_cr_page("Lernstand 5", inhalt, request, app), status_code=status,
                        headers={"Referrer-Policy": "same-origin"})


def aktuelle(db, gid):
    return db.execute("""SELECT m.id,m.kuerzel,m.code_hash IS NOT NULL AND m.gesperrt=0,
        e.id,e.datum,e.subtraktion,e.multiplikation,e.division,e.operationen,e.zahlen
        FROM classroom_mitglieder m LEFT JOIN classroom_lernstand5 e ON e.id=(
            SELECT id FROM classroom_lernstand5 WHERE mitglied=m.id ORDER BY datum DESC LIMIT 1)
        WHERE m.gruppe=? ORDER BY m.kuerzel""", (gid,)).fetchall()


def _marke(stufe):
    art = "ls-warm" if stufe in BEDARF else "ls-cool"
    return f'<span class="{art}">{stufe}</span>'


def _balken(basis, index, anzahl, n, gesamt):
    # Gleiche Einheiten pro Kind, auch bei großen Gruppen. Kein Inline-CSS unter der Classroom-CSP.
    felder = "".join(f'<i class="ls-{art}"></i>' for art, wert in
                     (("bedarf", anzahl), ("weitere", n-anzahl), ("fehlt", gesamt-n)) for _ in range(wert))
    return (f'<a class="ls-bar" href="{basis}/foerdergruppen?bereich={index}">'
            f'<span>{BEREICHE[index][0]}</span><span class="ls-track" aria-hidden="true">{felder}</span>'
            f'<strong>{anzahl} von {n}</strong><span aria-hidden="true">›</span></a>')


def _nachtestwahl(v, feld, ident):
    if not v.basis:
        return ""
    vorgang = (f'<input type="hidden" name="vorgang" value="{escape(v.vorgang)}">'
               if v.vorgang is not None else "")
    aktuell = "auto" if v.auswahl is None else str(v.auswahl or "offen")
    optionen = [("auto", "Automatisch · erster Test"), ("offen", "Offen lassen")]
    optionen.extend((str(i), f"{t.datum:%d.%m.%Y} festlegen") for i, t in v.kandidaten.items())
    auswahl = "".join(f'<option value="{wert}"{" selected" if wert == aktuell else ""}>{text}</option>'
                      for wert, text in optionen)
    return (f'<form class="ls-picker ls-nachtest" method="post" action="?ansicht=verlauf&amp;mitglied={v.person}">'
            f'<input type="hidden" name="{feld}" value="{ident}">'
            f'<input type="hidden" name="ausgangstest" value="{v.basis_id}">{vorgang}'
            f'<label>Nachtest <select name="nachtest">{auswahl}</select></label>'
            '<button type="submit">Zuordnung speichern</button></form>')


def _rundenergebnisse(v):
    if v.ergebnisse is None:
        return '<p class="ls-legend">Keine Tageswerte aufbewahrt.</p>'
    if not v.ergebnisse:
        return ""
    zeilen = []
    for i, w in sorted(v.ergebnisse.items()):
        richtig = quote = selbst = "–"
        if w.richtig is not None:
            richtig = f"{w.richtig} von {w.versuche}"
            quote = f"{100 * w.richtig / w.versuche:.1f} %".replace(".", ",")
        if w.selbst is not None:
            selbst = f"{w.selbst} von {w.versuche}"
        zeilen.append(f'<tr><th scope="row">{BEREICHE[i][0]}</th>'
                      f'<td data-label="Runden">{w.runden}</td>'
                      f'<td data-label="Richtig">{richtig}</td>'
                      f'<td data-label="Lösungsquote"><strong>{quote}</strong></td>'
                      f'<td data-label="Selbstständig">{selbst}</td></tr>')
    anzahl = sum(w.runden for w in v.ergebnisse.values())
    zeitraum = " vor dem Nachtest" if v.nachtest else ""
    return (f'<details class="ls-results"><summary>Übungsergebnisse · {anzahl} '
            f'{"Runde" if anzahl == 1 else "Runden"}{zeitraum}</summary>'
            '<table class="ls-adapt"><thead><tr><th>Bereich</th><th>Runden</th><th>Richtig</th>'
            '<th>Lösungsquote</th><th>Selbstständig</th></tr></thead><tbody>'
            + "".join(zeilen) + '</tbody></table>'
            '<p class="ls-legend">Die Quote zählt alle richtigen Versuche, auch mit Hilfe. '
            'Selbstständig bedeutet richtig ohne Hilfe. Wiederholungen zählen mit. '
            'Ein Strich steht für fehlende Angaben.</p></details>')


def _vergleich(gid, v, beendet=False):
    if not v.basis:
        return ""
    if not v.uebungen:
        return '<p>Keine eindeutige Bereichszuordnung möglich.</p>'
    nach = v.nachtest
    fruehestens = v.fruehestens
    if nach:
        modus = "automatisch" if v.auswahl is None else "festgelegt"
        info = f'Nachtest vom {nach.datum:%d.%m.%Y} ({modus})'
    elif v.auswahl == 0:
        info = "Nachtest offen"
        if date.today() >= fruehestens:
            info += (f' · <a href="/classroom/gruppen/{gid}/erhebungen?ansicht=eingabe&amp;mitglied={v.person}">'
                     'Nachtest erfassen</a> und danach im Einzelverlauf zuordnen')
    elif date.today() < fruehestens:
        info = f'Nachtest ab {fruehestens:%d.%m.%Y}'
    else:
        info = (f'<a href="/classroom/gruppen/{gid}/erhebungen?ansicht=eingabe&amp;mitglied={v.person}">'
                'Nachtest erfassen</a>')
    umfang = "Vor Nachtest geübt" if nach else ("Geübt" if beendet else "Bisher geübt")
    teile = [f'<small>Vergabe am {v.vergabe:%d.%m.%Y} · {info}</small>',
             f'<table class="ls-adapt ls-compare"><thead><tr><th>Bereich</th><th>Ausgangstest</th>'
             f'<th>{umfang}</th><th>Nachtest</th><th>Änderung</th></tr></thead><tbody>']
    for i, aktiv in sorted(v.uebungen.items()):
        name, maximum = BEREICHE[i]
        vorher = v.basis.punkte[i]
        stand = f"{sum(aktiv)} von {len(aktiv)}" if any(aktiv) else "Keine Runde erfasst"
        wert = delta = "–"
        if nach:
            punkte = nach.punkte[i]
            wert = f'{punkte}/{maximum} {_marke(stufen(nach.punkte)[i])}'
            delta = f"{punkte-vorher:+d}" if punkte != vorher else "±0"
        teile.append(f'<tr><th scope="row">{name}</th><td data-label="Ausgangstest">'
                     f'{vorher}/{maximum} {_marke(stufen(v.basis.punkte)[i])}</td>'
                     f'<td data-label="{umfang}">{stand}</td><td data-label="Nachtest">{wert}</td>'
                     f'<td data-label="Änderung"><strong>{delta}</strong></td></tr>')
    teile.append('</tbody></table>')
    teile.append(_rundenergebnisse(v))
    if sum(map(len, v.uebungen.values())) < v.gesamt:
        teile.append('<small>Übungen ohne eindeutige Zuordnung fehlen im Vergleich.</small>')
    return "".join(teile)


def _foerderliste(gid, jobs, einzeln=False):
    if not jobs:
        return ""
    teile = ['<section class="ls-card"><h2>Aktive Förderaufträge</h2>',
             '<p class="ls-legend">Erledigt zeigt den aktuellen Stand. Als geübt zählen Übungen mit '
             'gespeicherter Bearbeitung ab Vergabe bis zum Vortag des Nachtests. '
             'Die Automatik verwendet den ersten Test nach dem Vergabetag. Im Einzelverlauf lässt sich ein anderer Termin festlegen.</p>']
    for aid, (titel, personen) in jobs.items():
        link = f'<a href="/classroom/auftraege/{aid}">{escape(titel)} · Nr. {aid}</a>'
        if not einzeln:
            fertig = sum(v.gesamt == v.erledigt for v in personen)
            tests = sum(v.nachtest is not None for v in personen)
            teile.append(f'<details><summary>{escape(titel)} · Nr. {aid} · '
                         f'Alle Übungen erledigt · {fertig} von {len(personen)} · '
                         f'Nachtests · {tests} von {len(personen)}</summary>')
        for v in personen:
            test = f'Erhebung vom {v.basis.datum:%d.%m.%Y}' if v.basis else "Erhebung gelöscht"
            name = (link if einzeln else
                    f'<a href="/classroom/gruppen/{gid}/erhebungen?ansicht=verlauf&amp;mitglied={v.person}">'
                    f'{escape(v.alias)}</a>')
            if einzeln:
                teile.append(f'<div id="auftrag-{aid}">')
            teile.append(f'<p>{name} · {test} · {v.erledigt} / {v.gesamt} erledigt</p>')
            if v.aufbewahren_bis:
                umfang = "mit Tageswerten" if v.mit_tageswerten else "ohne Tageswerte"
                teile.append(f'<p class="ls-legend">Einzelverlauf nach Ablauf bis {v.aufbewahren_bis:%d.%m.%Y} · {umfang}</p>')
            teile.append(_vergleich(gid, v))
            if einzeln:
                teile.append(_nachtestwahl(v, "auftrag", aid) + "</div>")
        if not einzeln:
            teile.append(f'<p>{link}</p></details>')
    teile.append('</section>')
    return "".join(teile)


def _schritt(alias, bereiche, hinweis, ziel, aktion):
    namen = ", ".join(BEREICHE[i][0] for i in sorted(bereiche)) or "Bereich unbekannt"
    return (f'<li><div><strong>{escape(alias)}</strong> · {namen}<small>{hinweis}</small></div>'
            f'<a href="{escape(ziel)}">{aktion} →</a></li>')


def _schrittliste(kennung, titel, zeilen, einheit):
    if not zeilen:
        return f'<p class="ls-done">{titel} · 0</p>'
    return (f'<details id="ls-{kennung}"><summary>{titel} · {len(zeilen)}</summary>'
            f'<p class="ls-legend">{einheit}</p><ul>{"".join(zeilen)}</ul></details>')


def _naechste_schritte(gid, daten, aktiv, historie):
    gruppe = f"/classroom/gruppen/{gid}"
    basis = gruppe + "/erhebungen"
    vergeben = abgedeckt(aktiv, historie)
    planen, ueben, testen = [], [], []
    zugang = {}
    for mid, alias, frei, ident, datum, *punkte in daten:
        zugang[mid] = frei
        if ident is None:
            continue
        bedarf = {i for i, stufe in enumerate(stufen(punkte)) if stufe in BEDARF}
        fehlt = bedarf - vergeben.get(ident, set())
        if fehlt:
            ziel, aktion = ((f"{basis}/{ident}/foerderung", "Übungen wählen") if frei else
                            (gruppe + "#personen", "Zugang prüfen"))
            planen.append(_schritt(alias, fehlt, f"Test vom {date.fromisoformat(datum):%d.%m.%Y}", ziel, aktion))

    def nachtest(v, ziel, grund):
        if not v.basis or v.nachtest:
            return
        termin = v.fruehestens
        if v.kandidaten:
            info, aktion = "Termin vorhanden", "Test zuordnen"
        elif termin > date.today():
            info, aktion = f"Ab {termin:%d.%m.%Y}", "Verlauf öffnen"
        else:
            info, aktion = "Kein späterer Test", "Test eintragen"
            ziel = f"{basis}?ansicht=eingabe&mitglied={v.person}"
        if v.auswahl == 0:
            info += " · Zuordnung offen"
        zeile = _schritt(v.alias, v.uebungen, f"{grund} · {info}", ziel, aktion)
        testen.append((termin, v.alias, zeile))

    for aid, (_, personen) in aktiv.items():
        for v in personen:
            ziel = f"{basis}?ansicht=verlauf&mitglied={v.person}#auftrag-{aid}"
            stand = f"Nr. {aid} · {v.erledigt} von {v.gesamt} erledigt"
            if v.erledigt < v.gesamt:
                link, aktion = ((ziel, "Stand prüfen") if zugang.get(v.person) else
                                (gruppe + "#personen", "Zugang prüfen"))
                zeile = _schritt(v.alias, v.uebungen, f"{stand} · bis {v.ende:%d.%m.%Y}", link, aktion)
                ueben.append((v.ende, v.alias, zeile))
            nachtest(v, ziel, stand)
    for hid, ende, bis, v in historie:
        ziel = f"{basis}?ansicht=verlauf&mitglied={v.person}&vergleich=historie-{hid}#historie-{hid}"
        nachtest(v, ziel, f"Beendet am {ende:%d.%m.%Y} · Verlauf bis {bis:%d.%m.%Y}")

    if not (planen or ueben or testen):
        return ""
    return ('<section class="ls-card ls-next"><h2>Nächste Schritte</h2>'
            + _schrittliste("planung", "Förderbedarf ohne Auftrag", planen,
                            "Pro Kind die Bereiche des letzten Tests ohne zugehörigen aktiven oder gespeicherten Förderauftrag.")
            + _schrittliste("uebungen", "Aufträge mit offenen Übungen", [z for _, _, z in sorted(ueben)],
                            "Je Kind und aktivem Auftrag, nach Auftragsende sortiert.")
            + _schrittliste("nachtests", "Nachtests offen", [z for _, _, z in sorted(testen)],
                            "Je Kind und Auftrag ohne zugeordneten Nachtest. Der früheste Testtag ist keine Frist.")
            + '</section>')


def ueberblick(db, gid):
    basis = f"/classroom/gruppen/{gid}/erhebungen"
    daten = aktuelle(db, gid)
    offen, matrix = [], []
    bedarf = [0] * len(BEREICHE)
    for mid, alias, _, ident, _, *punkte in daten:
        if ident is None:
            offen.append(f'<a href="{basis}?ansicht=eingabe&amp;mitglied={mid}">{escape(alias)}</a>')
            continue
        zellen = []
        for i, stufe in enumerate(stufen(punkte)):
            bedarf[i] += stufe in BEDARF
            zellen.append(f'<td data-label="{BEREICHE[i][0]}">{_marke(stufe)}</td>')
        matrix.append(f'<tr><th scope="row"><a href="{basis}?ansicht=verlauf&amp;mitglied={mid}">'
                      f'{escape(alias)} ›</a></th>' + "".join(zellen)
                      + f'<td><a href="{basis}/{ident}/foerderung">Förderung planen</a></td></tr>')
    n = len(matrix)
    foerderung = foerderstand(db, gid)
    jobs = db.execute("""SELECT a.id,a.titel FROM classroom_gruppenauftraege g
        JOIN classroom_auftraege a ON a.id=g.auftrag JOIN classroom_ausgaben x ON x.auftrag=a.id
        WHERE g.gruppe=? AND x.portal=1 AND a.expires>=? ORDER BY a.id DESC""",
        (gid, date.today().isoformat())).fetchall()
    jobs = [(aid, titel) for aid, titel in jobs if aid not in foerderung]
    body = [f'<div class="ls-card ls-stats"><div>Getestet<b>{n} / {len(daten)}</b></div>'
            f'<div>Ohne Test<b>{len(offen)}</b></div><div>Förderaufträge<b>{len(foerderung)}</b></div></div>']
    body.append(_naechste_schritte(gid, daten, foerderung, list(abgeschlossen(db, gid)) if n else []))
    if n:
        top = max(range(len(bedarf)), key=bedarf.__getitem__)
        if bedarf[top]:
            body.append(f'<div class="ls-card ls-note ls-row"><div><strong>{BEREICHE[top][0]} · größter Förderbedarf</strong>'
                        f'<p>{bedarf[top]} von {n} mit Förderbedarf</p></div>'
                        f'<a class="ls-primary" href="{basis}/foerdergruppen?bereich={top}">Gruppe prüfen →</a></div>')
        else:
            body.append('<p>Kein Förderbedarf nach den aktuellen Schwellenwerten.</p>')
        balken = "".join(_balken(basis, i, wert, n, len(daten)) for i, wert in enumerate(bedarf))
        kopf = "".join(f"<th>{titel}</th>" for titel, _ in BEREICHE)
        body.append(f"""<section class="ls-card"><div class="ls-row"><h2>Kompetenzen der Klasse</h2>
            <button type="button" class="ls-link" id="ls-switch" hidden>Kürzel anzeigen</button></div>
            <p>Jeweils der letzte Test pro Kind</p>
            <div id="ls-chart"><div class="ls-legend"><span><i class="ls-bedarf"></i>Förderbedarf</span>
            <span><i class="ls-weitere"></i>Weitere Stufen</span><span><i class="ls-fehlt"></i>Ohne Test</span></div>
            {balken}</div>
            <details id="ls-matrix"><summary>Kürzel anzeigen</summary>
            <table class="ls-adapt"><thead><tr><th>Kürzel</th>{kopf}<th>Aktion</th></tr></thead>
            <tbody>{''.join(matrix)}</tbody></table></details>
            <details><summary>Wie wird Förderbedarf gezählt?</summary>
            <p>Bei den drei Rechenarten zählen weniger als 3 von 4 Punkten. Beim Operationsverständnis
            zählen die Stufen 1a und 1b, beim Zahlverständnis Stufe 1. Jedes Feld steht für ein Kind.
            Die Reihenfolge ist je Bereich verschieden.</p></details></section>""")
    else:
        body.append(f'<div class="ls-card"><a href="{basis}?ansicht=eingabe">Erste Erhebung eintragen →</a></div>')
    if offen:
        body.append('<div class="ls-card"><h2>Ohne Test</h2><p>Punkte eintragen · ' + ", ".join(offen) + '</p></div>')
    body.append(_foerderliste(gid, foerderung))
    if jobs:
        body.append('<details class="ls-card"><summary>Weitere aktive Portalaufträge</summary>'
                    + "".join(f'<p><a href="/classroom/auftraege/{aid}">{escape(titel)} · Nr. {aid}</a></p>'
                              for aid, titel in jobs) + '</details>')
    return "".join(body)


def personenauswahl(personen, mid, ansicht):
    optionen = "".join(f'<option value="{i}" {"selected" if i == mid else ""}>{escape(alias)}</option>'
                       for i, alias in personen)
    alle = '<option value="">Ganze Klasse</option>' if ansicht == "eingabe" else ""
    return (f'<form method="get" class="ls-picker"><input type="hidden" name="ansicht" value="{ansicht}">'
            f'<label>Kürzel <select name="mitglied">{alle}{optionen}</select></label>'
            '<button>Anzeigen</button></form>')


def _historie(db, gid, mid, fokus):
    teile = []
    for hid, ende, bis, v in abgeschlossen(db, gid, mid):
        namen = ", ".join(BEREICHE[i][0] for i in sorted(v.uebungen))
        offen = " open" if fokus == f"historie-{hid}" else ""
        teile.append(f'<details id="historie-{hid}"{offen}><summary>{ende:%d.%m.%Y} · {namen} · {v.erledigt} / {v.gesamt} erledigt</summary>'
                     f'<p>Ausgangstest vom {v.basis.datum:%d.%m.%Y} · Auftragsende {ende:%d.%m.%Y}</p>'
                     + _vergleich(gid, v, beendet=True)
                     + _nachtestwahl(v, "historie", hid)
                     + f'<p>Gespeichert bis einschließlich {bis:%d.%m.%Y}</p>'
                     f'<form method="post" action="?ansicht=verlauf&amp;mitglied={mid}">'
                     '<label><input type="checkbox" name="bestaetigt" value="ja" required> '
                     'Nur diesen Verlaufseintrag löschen</label> '
                     f'<button name="verlauf_loeschen" value="{hid}">Endgültig löschen</button></form></details>')
    if not teile:
        return ""
    return ('<section class="ls-card"><h2>Abgeschlossene Förderaufträge</h2>'
            '<p class="ls-legend">Erledigt zeigt den Stand bei Auftragsende. Für den Vergleich zählen '
            'Übungen mit einer gespeicherten Runde vor dem Nachtesttag.</p>' + "".join(teile) + '</section>')


def einzel(db, gid, personen, mid, fokus=None):
    basis = f"/classroom/gruppen/{gid}/erhebungen"
    tests = db.execute("""SELECT id,datum,subtraktion,multiplikation,division,operationen,zahlen
        FROM classroom_lernstand5 WHERE mitglied=? ORDER BY datum DESC""", (mid,)).fetchall()
    body = ['<div class="ls-row">' + personenauswahl(personen, mid, "verlauf")
            + (f'<a href="{basis}/bericht/{mid}">Förderbericht öffnen</a>' if tests else "")
            + f'<a href="{basis}?ansicht=eingabe&amp;mitglied={mid}">＋ Test eintragen</a></div>']
    if not tests:
        body.append('<p>Noch kein Test vorhanden.</p>')
    else:
        ident, datum, *punkte = tests[0]
        vorher = tests[1] if len(tests) > 1 else None
        zeitraum = f"{date.fromisoformat(datum):%d.%m.%Y}"
        if vorher:
            zeitraum = f"{date.fromisoformat(vorher[1]):%d.%m.%Y} → {zeitraum}"
        body.append(f'<section class="ls-card"><h2>Lernentwicklung · {escape(dict(personen)[mid])}</h2>'
                    f'<p>{zeitraum}</p><table class="ls-score"><thead><tr><th>Bereich</th><th>Vorher</th>'
                    '<th>Jetzt</th><th aria-label="Veränderung">Δ</th><th>Stufe</th></tr></thead><tbody>')
        links = []
        for i, ((titel, maximum), p, stufe) in enumerate(zip(BEREICHE, punkte, stufen(punkte), strict=True)):
            alt = vorher[i+2] if vorher else None
            delta = f"{p-alt:+d}" if vorher else "–"
            body.append(f'<tr><th>{titel}</th><td>{alt if vorher else "–"}</td><td><b>{p}/{maximum}</b></td>'
                        f'<td>{delta}</td><td>{_marke(stufe)}</td></tr>')
            if stufe in BEDARF:
                links.append(f'<a href="{basis}/foerdergruppen?bereich={i}&amp;stufe={stufe}">{titel} · Gruppe öffnen →</a>')
        body.append('</tbody></table></section><section class="ls-card"><h2>Förderbedarf</h2>')
        body.append(''.join(f'<p>{link}</p>' for link in links) or '<p>Aktuell kein Schwerpunkt.</p>')
        body.append(f'<p><a href="{basis}/{ident}/foerderung">Persönliche Förderung planen →</a></p></section>')
        body.append('<details class="ls-card"><summary>Alle Testtermine und Löschung</summary>')
        for eid, tag, *werte in tests:
            text = " · ".join(f"{titel} {p}/{m}" for (titel, m), p in zip(BEREICHE, werte, strict=True))
            body.append(f'<details><summary>{date.fromisoformat(tag):%d.%m.%Y}</summary><p>{text}</p>'
                        '<form method="post"><label><input type="checkbox" required name="bestaetigt" value="ja">'
                        f' Ergebnis vom {date.fromisoformat(tag):%d.%m.%Y} löschen</label> '
                        f'<button name="loeschen" value="{eid}">Endgültig löschen</button></form></details>')
        body.append('</details>')
    foerderung = foerderstand(db, gid, mid)
    body.append(_foerderliste(gid, foerderung, einzeln=True))
    body.append(_historie(db, gid, mid, fokus))
    jobs = [a for a in aufgaben(db, gid, mid)[mid] if a["portal"] and a["ende"] >= date.today().isoformat()
            and a["id"] not in foerderung]
    if jobs:
        body.append('<details class="ls-card"><summary>Weitere aktive Portalaufträge</summary>')
        for job in jobs:
            body.append(f'<p><a href="/classroom/auftraege/{job["id"]}">{escape(job["titel"])}</a>'
                        f' · {escape(fortschritt(job))}</p>')
        body.append('</details>')
    elif not foerderung:
        body.append('<p>Keine aktiven Aufträge.</p>')
    return "".join(body)
