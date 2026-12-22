"""Gemeinsame Navigation, Klassenüberblick und Einzelverlauf für Lernstand 5."""

from datetime import date, timedelta
from html import escape

from fastapi.responses import HTMLResponse

from classroom_core.classroom_basis import asset_version
from classroom_core.lernstand5 import BEREICHE, stufen
from .classroom_konten import _cr_page
from .foerdervergleich import foerderstand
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
        <div class="ls-card ls-note"><small>Auf der persönlichen Startseite</small><h3></h3><ol></ol></div>
        <p>Teststufen und andere Teilnehmende bleiben verborgen.</p>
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


def _vergleich(gid, v):
    if not v.basis:
        return ""
    if not v.uebungen:
        return '<p>Keine eindeutige Bereichszuordnung möglich.</p>'
    nach = v.nachtest
    fruehestens = max(v.vergabe, v.basis.datum) + timedelta(days=1)
    if nach:
        info = f'Nachtest vom {nach.datum:%d.%m.%Y}'
    elif date.today() < fruehestens:
        info = f'Nachtest ab {fruehestens:%d.%m.%Y}'
    else:
        info = (f'<a href="/classroom/gruppen/{gid}/erhebungen?ansicht=eingabe&amp;mitglied={v.person}">'
                'Nachtest erfassen</a>')
    umfang = "Vor Nachtest geübt" if nach else "Bisher geübt"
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
    if sum(map(len, v.uebungen.values())) < v.gesamt:
        teile.append('<small>Übungen ohne eindeutige Zuordnung fehlen im Vergleich.</small>')
    return "".join(teile)


def _foerderliste(gid, jobs, einzeln=False):
    if not jobs:
        return ""
    teile = ['<section class="ls-card"><h2>Aktive Förderaufträge</h2>',
             '<p class="ls-legend">Erledigt zeigt den aktuellen Stand. Als geübt zählen Übungen mit '
             'gespeicherter Bearbeitung ab Vergabe bis zum Vortag des Nachtests. '
             'Der erste Test nach dem Vergabetag dient als Nachtest.</p>']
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
            teile.append(f'<p>{name} · {test} · {v.erledigt} / {v.gesamt} erledigt</p>')
            teile.append(_vergleich(gid, v))
        if not einzeln:
            teile.append(f'<p>{link}</p></details>')
    teile.append('</section>')
    return "".join(teile)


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


def einzel(db, gid, personen, mid):
    basis = f"/classroom/gruppen/{gid}/erhebungen"
    tests = db.execute("""SELECT id,datum,subtraktion,multiplikation,division,operationen,zahlen
        FROM classroom_lernstand5 WHERE mitglied=? ORDER BY datum DESC""", (mid,)).fetchall()
    body = ['<div class="ls-row">' + personenauswahl(personen, mid, "verlauf")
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
