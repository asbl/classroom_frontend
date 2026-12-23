"""Private Kursplanung mit gemeinsamer Auswahl über alle Kapitel."""
from collections import Counter
from datetime import date
from html import escape
from urllib.parse import quote

from classroom_core.classroom_basis import MAX_TITEL, asset_version
from classroom_core.gruppen import ZUGEWIESEN

from .erweiterungspunkte import kurse
from .lerngruppen import gruppenfeld, verknuepfungen, zuordnungen, zuweisung
from .unterricht import _anker, _eintrag, auftragsfelder, bereich, stufe, zugang


def staende(db, owner):
    """Wie die Live-Matrix, mit noch nicht beigetretenen Mitgliedern der Zielgruppe."""
    bindungen = {}
    for aid, gid, erwartet in db.execute("""
        SELECT g.auftrag,g.gruppe,count(m.id) FROM classroom_gruppenauftraege g
        JOIN classroom_auftraege a ON a.id=g.auftrag
        LEFT JOIN classroom_mitglieder m ON m.gruppe=g.gruppe AND """ + ZUGEWIESEN + """
          AND NOT EXISTS (SELECT 1 FROM classroom_pseudonyme p WHERE p.auftrag_id=g.auftrag
                          AND p.quelle='gruppe' AND p.pseudonym=m.kuerzel)
        WHERE a.lehrer_id=? GROUP BY g.auftrag,g.gruppe""", (owner,)):
        bindungen[aid] = (gid, erwartet)
    fertig, aktiv = Counter(), Counter()
    for aid, anzahl, erledigt, begonnen in db.execute("""
        SELECT a.id,json_array_length(a.positionen),sum(f.status='erledigt'),sum(f.status!='offen')
        FROM classroom_auftraege a JOIN classroom_pseudonyme p ON p.auftrag_id=a.id
        JOIN classroom_fortschritt f ON f.pseudonym_id=p.id
        WHERE a.lehrer_id=? AND f.pos BETWEEN 0 AND json_array_length(a.positionen)-1
        GROUP BY a.id,p.id""", (owner,)):
        if erledigt == anzahl:
            fertig[aid] += 1
        elif begonnen:
            aktiv[aid] += 1
    return bindungen, fertig, aktiv


def kursauftraege(view_id, auftraege):
    """Laufende Aufträge des Kurses und die übrigen in unveränderter Reihenfolge."""
    laufend, uebrige = [], []
    heute = date.today().isoformat()
    for a in auftraege:
        zugeordnet = any(p.get("planung", p.get("begleitkurs")) == view_id for p in a["positionen"])
        if zugeordnet and a["expires"] >= heute:
            laufend.append(a)
        else:
            uebrige.append((a, zugeordnet))
    return laufend, uebrige


def _auftraege(db, view, auftraege, ziele):
    from .classroom_katalog import _wert
    eigene, uebrige = kursauftraege(view.id, auftraege)
    weitere = [a for a, zugeordnet in uebrige if zugeordnet or any(_wert(p) in ziele for p in a["positionen"])]
    teile = ['<section class="kurs-stand"><div class="kurs-karte"><h2>Laufende Aufträge</h2>']
    if eigene:
        bindungen, fertig, aktiv = staende(db, view.owner_id)
        for a in eigene:
            aid = a["id"]
            gid, fehlend = bindungen.get(aid, ("", 0))
            n = a["teilnehmer"] + fehlend
            bezug = "Zielgruppe" if gid else "Beigetretene"
            teile.append(f"""<article data-gruppe="{gid}" data-gesamt="{n}" data-fertig="{fertig[aid]}"
                data-aktiv="{aktiv[aid]}"><a href="/classroom/auftraege/{aid}">{escape(a['titel'])}</a>
                <progress max="{n or 1}" value="{fertig[aid]}" aria-label="Abgeschlossen"></progress>
                <div class="kurs-reihe"><small>{bezug} · {fertig[aid]} von {n} abgeschlossen</small>
                <a href="/classroom/auftraege/{aid}#auswertung">Auswertung →</a></div></article>""")
    teile.append("""<p id="kurs-leer" hidden>Für diese Auswahl gibt es noch keinen laufenden Kursauftrag.</p>
        </div><section class="kurs-karte" id="kurs-zuletzt" hidden><small>Letzter Auftrag</small>
        <h3></h3><strong></strong><div class="kurs-punkte" aria-hidden="true"></div><dl></dl><a>Bearbeitungsstand →</a></section></section>""")
    if weitere:
        teile.append('<details class="gruppe"><summary>Weitere Aufträge mit diesen Übungen und frühere Kursaufträge</summary>')
        for a in weitere:
            teile.append(f'<p><a href="/classroom/auftraege/{a["id"]}#auswertung">{escape(a["titel"])}</a></p>')
        teile.append('</details>')
    return "".join(teile)


def _kapitel(view, nummer, titel, eintraege, dauer, h5p):
    teile = [f'<section class="kurs-kapitel" data-titel="{escape(titel)}"><h3>{nummer} · {escape(titel)}</h3><ul>']
    weitere = []
    for entry in eintraege:
        if "ziel" not in entry:
            weitere.append(_eintrag(entry))
            continue
        wert, href = entry["ziel"]
        level = stufe(entry["title"])
        sek = dauer.get(wert, 0)
        meta = [f"Stufe {level}"] if level else []
        if sek:
            meta.append(f"ca. {sek} s" if sek < 60 else f"ca. {round(sek / 60)} min")
        teile.append(f"""<li data-anker="{_anker(wert)}"><label><input type="checkbox" name="pos"
            value="{escape(wert)}" data-stufe="{level}" data-dauer="{sek}">
            <span>{escape(entry['title'])}<small>{' · '.join(meta)}</small></span></label>
            <a href="{escape(href)}" target="_blank" rel="noopener">Ausprobieren ↗</a></li>""")
    teile.append('</ul>')
    if weitere:
        teile.append(f'<details class="kurs-inhalte"><summary>Weitere Kursinhalte ({len(weitere)})</summary>'
                     f'<ul>{"".join(weitere)}</ul></details>')
    if len(weitere) == len(eintraege):
        teile.append(f'<p>Keine direkt zuweisbaren Classroom-Übungen in diesem Kapitel. {h5p}</p>')
    teile.append(f'<a class="begleiten" href="/classroom?neu=1&amp;kurs={view.id}&amp;kapitel={quote(titel[:MAX_TITEL], safe="")}#katalog">'
                 'Begleitauftrag im Katalog zusammenstellen →</a></section>')
    return "".join(teile)


def kurs_html(db, view, current, outline, auftraege, liste, vorauswahl):
    from .classroom_katalog import _dauer
    aufgaben = kurse(view.owner_id).get(view.scope.removeprefix("kurs-"))
    h5p = (f'<a href="{escape(aufgaben.url)}">H5P-Aufgaben für eine Lerngruppe starten →</a>' if aufgaben
           else "H5P-Aufgaben laufen im Kursraum.")
    kapitel = [(s["title"] if len(outline) == 1 else f'{lesson["title"]} · {s["title"]}', s["entries"])
               for lesson in outline for s in lesson["sections"]]
    if not kapitel:
        return '<p>Keine öffentlichen Inhalte in dieser Version.</p>' + _auftraege(db, view, auftraege, set())
    ziele = {e["ziel"][0] for _, items in kapitel for e in items if "ziel" in e}
    dauer = _dauer(db, view.owner_id, auftraege, ziele)
    stufen = sorted({stufe(e["title"]) for _, items in kapitel for e in items if "ziel" in e} - {0})
    verbunden = dict(zuordnungen(db, view.owner_id).get(view.id, []))
    if vorauswahl is None and len(verbunden) == 1:
        vorauswahl = str(next(iter(verbunden)))
    lernstand = "".join(f'<a data-lernstand="{gid}" href="/classroom/gruppen/{gid}#lernstand" hidden>'
                        'H5P-Lernstände →</a>' for gid, _ in liste if gid in verbunden)
    optionen, links, inhalte = [], [], []
    for i, (titel, items) in enumerate(kapitel):
        n = len({e["ziel"][0] for e in items if "ziel" in e})
        optionen.append(f'<option value="{i}">{i+1} · {escape(titel)}</option>')
        links.append(f'<button type="button" data-kapitel="{i}">{i+1} · {escape(titel)}'
                     f'<small>{n} zuweisbar</small></button>')
        inhalte.append(_kapitel(view, i+1, titel, items, dauer, h5p))
    sprung = ausgabe = ""
    if ziele:
        sprung = '<button type="button" id="kurs-sprung" hidden>Zum Auftrag ↓</button>'
        ausgabe = f"""<aside class="kurs-karte" id="kurs-korb">
            <h3>Dein Auftrag</h3><ol></ol><div class="kurs-reihe"><b aria-live="polite" id="kurs-summe"></b>
            <button type="button" id="kurs-vorbereiten" hidden>Auftrag vorbereiten →</button></div>
            <section id="kurs-felder"><button type="button" id="kurs-zurueck">← Weiter auswählen</button>
            <p id="kurs-empfang"></p>{auftragsfelder(kapitel[0][0])}</section></aside>"""
    aktion = "Übungen zusammenstellen" if ziele else "Kapitel durchsuchen"
    return f"""<div class="kurs">
        <form class="stundenwahl" method="post" action="/classroom/auftraege">
        <input type="hidden" name="planung" value="{view.id}">
        <input type="hidden" name="stand" value="{view.revision}">
        <input type="hidden" name="fassung" value="{current}">
        <div class="kurs-reihe"><div class="kurs-tabs" hidden>
        <button type="button" data-plan="0">Dashboard</button>
        <button type="button" data-plan="1">{aktion} <b id="kurs-zahl"></b></button></div>
        {gruppenfeld(liste, vorauswahl)}</div>
        <div class="kurs-banner" hidden><div><small></small><h2></h2></div>
        <button type="button" data-plan="1">{aktion} →</button></div>
        {sprung}<div class="kurs-layout">
        <aside class="kurs-karte" id="kurs-navigation" hidden><h3>Kapitel</h3>{''.join(links)}</aside>
        <section class="kurs-karte">
        <div class="kurs-reihe" id="kurs-wahl" hidden><h3>{"Schnellauswahl" if ziele else "Kursinhalte"}</h3>{lernstand}
        <select aria-label="Kapitel">{''.join(optionen)}</select></div>
        <div class="kurs-reihe" id="kurs-filter" hidden>
        <input type="search" aria-label="Alle Kapitel durchsuchen" placeholder="Alle Kapitel durchsuchen …">
        <select aria-label="Übungsstufe" {'' if stufen else 'hidden'}><option value="">Alle Stufen</option>
        {''.join(f'<option value="{n}">Stufe {n}</option>' for n in stufen)}</select></div>
        {''.join(inhalte)}<p id="kurs-kein-treffer" hidden>Keine passenden Inhalte.</p>
        <button type="button" id="kurs-mehr" data-plan="1" hidden>Alle Übungen anzeigen →</button>
        </section>{ausgabe}</div></form>
        <div id="kurs-bilanz">{_auftraege(db, view, auftraege, ziele)}</div></div>"""


def detail_html(db, view, *, status, kurslink, teilen, schalter, current, plan, auftraege, liste, vorauswahl):
    """Kursspezifischer Teil der Ansichtsseite; Versionsverlauf und Verwaltung ergänzt der Kern."""
    basis = "/classroom/kurse"
    aufgaben = kurse(view.owner_id).get(view.scope.removeprefix("kurs-"))
    if aufgaben:
        kurslink = f'<a class="knopf" href="{escape(aufgaben.url)}">H5P-Aufgaben und Lernstand</a>' + kurslink
    return (f'<link rel="stylesheet" href="/classroom-kurs.css?v={asset_version()}">'
            f'<div class="kurskopf"><div><a href="{basis}">← Meine Kurse</a>'
            f'<h1>{escape(view.name)}</h1><small>{bereich(view.scope)} · {status} · {zugang(view)}</small></div>'
            f'<div class="werkzeuge">{kurslink}<a class="knopf" href="{basis}/{view.id}/vorschau" target="_blank" '
            f'rel="noopener">Schüleransicht ↗</a></div></div>{teilen}'
            + f'<template id="zuweisung">{zuweisung(db, liste)}</template>'
            + kurs_html(db, view, current, plan, auftraege, liste, vorauswahl)
            + verknuepfungen(db, view, liste)
            + '<details class="gruppe"><summary>Veröffentlichung</summary>'
            + '<p>Der öffentliche Link zeigt nur die Kursgliederung. H5P-Aufgaben bleiben geschützt.</p>'
            + schalter + '</details>')
