"""Lernstand 5: Vorschläge aus dem aktuellen Katalog, persönliche und gemeinsame Aufträge."""

from datetime import date
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.classroom_basis import ClassroomError, create_auftrag, expires_aus_tagen, position_url
from classroom_core.lernstand5 import BEREICHE, stufen

from .classroom_katalog import _app_position, _appkatalog, _gelesen
from .classroom_konten import _cr_require
from .lernstand_ui import BEDARF, aktuelle, seite
from .lernstand import build_datei, build_verzeichnis

# Reihenfolge wie BEREICHE. Die Teststufe ist unabhängig von der Stufe der Lernapp.
# Pro Stufe zuerst der Einstieg, dann eine Alternative oder Vertiefung.
PLAENE = (
    ("subtraktion", {
        "Lücken": ("Ergänzen und entbündeln", "b4_aufgabenfamilien|ergaenzen|3", "b6_schriftlich_subtrahieren|material|2"),
        "ok": ("Rechenwege vergleichen und prüfen", "b3_rechenstrich|geschickt|8", "b6_schriftlich_subtrahieren|probe|3"),
    }),
    ("multiplikation", {
        "Lücken": ("Produkte zerlegen", "c8_punktefeld|zerlegen|1", "c5_malkreuz|malkreuz|2"),
        "ok": ("Geschickt multiplizieren", "c8_punktefeld|waehlen|3", "c6_schriftlich_multiplizieren|selbst|2"),
    }),
    ("division", {
        "Lücken": ("Verteilen und Gruppen bilden", "c4_teilen|verteilen|1", "c4_teilen|aufteilen|2"),
        "ok": ("Division mit der Umkehraufgabe prüfen", "c4_teilen|denmal|5", "c7_schriftlich_dividieren|selbst|3"),
    }),
    ("operationsverstaendnis", {
        "1a": ("Rechenarten in Bildern erkennen", "e6_sachaufgaben|zuordnen|2", "e6_sachaufgaben|skizze|2"),
        "1b": ("Informationen auswählen und ordnen", "e6_sachaufgaben|wichtig|3", "e6_sachaufgaben|fra|4"),
        "2": ("Rechenschritte verbinden", "e6_sachaufgaben|zwei|3", "e6_sachaufgaben|skizze|5"),
        "3": ("Rückwärts denken und Strategien wählen", "e6_sachaufgaben|rueckwaerts|6", "e6_sachaufgaben|fermi|5"),
    }),
    ("zahlenverstaendnis", {
        "1": ("Stellenwerte und Zahlenstrahl verbinden", "a8_stellenwert|material|3", "a5_zahlenstrahl|ablesen|5"),
        "2a": ("Große Zahlen darstellen und schätzen", "a8_stellenwert|material|6", "a12_runden|galerie|4"),
        "2b": ("Ziffern verändern und runden", "a8_stellenwert|verschieben|6", "a12_runden|detektiv|3"),
        "3": ("Teiler und Primzahlen untersuchen", "c14_teilbarkeit|teilerzahl|2", "c14_teilbarkeit|prim|2"),
    }),
)


def _position(webroot, karten, referenz):
    app, modus, level = referenz.split("|")
    datei = app + ".html"
    try:
        pos = _app_position(karten, ["app", datei, modus, level])
        if urlsplit(pos["url"]).path != "apps/" + datei:
            return None
    except (ClassroomError, KeyError, TypeError, ValueError):
        return None
    return pos if (Path(webroot) / "klasse-katalog" / "apps" / datei).is_file() else None


def _blaetter():
    root = build_verzeichnis()
    if not root:
        return {}
    katalog = _gelesen(root / "catalog.json")
    result = {}
    if not isinstance(katalog, dict) or not isinstance(katalog.get("materials"), list):
        return result
    for item in katalog["materials"]:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("area", "level", "url", "name")):
            continue
        if item["url"].startswith("materials/") and build_datei(root, item["url"]):
            result.setdefault((item["area"], item["level"]), []).append(item)
    return result


def _bereich(webroot, karten, blaetter, index, stufe, ident, zusatz=""):
    name = BEREICHE[index][0]
    bereich, plaene = PLAENE[index]
    auswahl, teile = {}, []
    ziel, *refs = plaene[stufe]
    level = stufe if stufe in ("ok", "Lücken") else "Stufe " + stufe
    teile.append(f"<fieldset><legend><strong>{name}</strong> · {zusatz}{level}</legend><p>{ziel}</p>")
    vorhanden = 0
    for ref in refs:
        pos = _position(webroot, karten, ref)
        if not pos:
            continue
        # Eine geänderte Version oder ein anderes Testresultat erfordert eine neue Auswahl.
        key = sha256(json.dumps([ident, pos], sort_keys=True).encode()).hexdigest()
        auswahl[key] = pos
        checked = " checked" if not vorhanden and stufe in BEDARF else ""
        teile.append(f'<p class="ls-exercise"><label><input type="checkbox" name="pos" value="{key}"{checked}> '
                     f'<span>{escape(pos["titel"])}</span></label> <a target="_blank" rel="noopener" '
                     f'href="{escape(position_url(pos))}">Vorschau ↗</a></p>')
        vorhanden += 1
    if not vorhanden:
        teile.append("<p>Keine passende Lernapp im aktuellen Katalog.</p>")
    for blatt in blaetter.get((bereich, level), []):
        teile.append(f'<p><a target="_blank" rel="noopener" href="/classroom/lernstand/{blatt["url"]}">'
                     f'Arbeitsblatt · {escape(blatt["name"])} ↗</a></p>')
    teile.append("</fieldset>")
    return auswahl, "".join(teile)


def _vorschlag(webroot, punkte, ident):
    karten = _appkatalog(webroot)
    blaetter = _blaetter()
    auswahl, teile = {}, []
    for index, stufe in enumerate(stufen(punkte)):
        optionen, feld = _bereich(webroot, karten, blaetter, index, stufe, ident,
                                 f"{punkte[index]}/{BEREICHE[index][1]} · ")
        auswahl.update(optionen)
        teile.append(feld)
    return auswahl, "".join(teile)


def _vergeben(db, settings, owner, gid, titel, erhebungen, positionen, ablauf):
    try:
        auftrag, _ = create_auftrag(db, settings, lehrer_id=owner, gruppe_id=gid, modus="code",
            titel=titel, positionen=positionen, expires=ablauf,
            ausgabe=dict(ziel=list(erhebungen), lernstand5=erhebungen, portal=True, faellig="", aufgabe=""))
    except ClassroomError as exc:
        return HTMLResponse(escape(exc.code), exc.status)
    return RedirectResponse(f'/classroom/auftraege/{auftrag["id"]}', 303)


def _einteilung(db, gid):
    daten = aktuelle(db, gid)
    gruppen, offen = {}, []
    for mid, alias, aktiv, ident, datum, *punkte in daten:
        if ident is None:
            offen.append(alias)
            continue
        for index, stufe in enumerate(stufen(punkte)):
            gruppen.setdefault((index, stufe), []).append((mid, alias, aktiv, ident, datum))
    return gruppen, offen


def _gruppenplan(webroot, gruppen):
    karten, blaetter = _appkatalog(webroot), _blaetter()
    plaene, teile = {}, []
    if gruppen:
        teile.append('<div id="ls-filter" class="ls-controls" hidden>'
                     '<label>Kompetenzbereich<select id="ls-area"></select></label>'
                     '<label>Teststufe<select id="ls-level"></select></label></div>')
    for index, (bereich, stufenplan) in enumerate(PLAENE):
        name = BEREICHE[index][0]
        if gruppen:
            teile.append(f'<h2 class="ls-area" id="{bereich}">{name}</h2>')
        for stufe in stufenplan:
            personen = gruppen.get((index, stufe))
            if not personen:
                continue
            # Auch ein neuer Test mit gleicher Stufe oder eine Zugangssperre macht die Auswahl ungültig.
            stand = sha256(json.dumps([index, stufe, personen]).encode()).hexdigest()
            optionen, feld = _bereich(webroot, karten, blaetter, index, stufe, stand)
            aktiv = {str(mid): ident for mid, _, zugang, ident, _ in personen if zugang}
            plaene[stand] = (name, aktiv, optionen)
            level = stufe if stufe in ("ok", "Lücken") else "Stufe " + stufe
            teile.append(f'<details class="ls-card ls-group" data-index="{index}" data-name="{name}" '
                         f'data-stage="{stufe}" data-label="{level} · {len(personen)}"><summary>{level} · {len(aktiv)} von {len(personen)} '
                         f'mit Zugang · {stufenplan[stufe][0]}</summary><form class="ls-plan" data-title="{name} üben" method="post">'
                         f'<input type="hidden" name="stand" value="{stand}">'
                         '<fieldset><legend>Teilnehmende</legend><button type="button" class="ls-link ls-all" hidden></button><div class="ls-people">')
            for mid, alias, zugang, _, datum in personen:
                tag = date.fromisoformat(datum).strftime("%d.%m.%Y")
                label = f'<span><b>{escape(alias)}</b><small>{tag}</small></span>'
                if zugang:
                    teile.append(f'<label><input type="checkbox" name="ziel" value="{mid}" checked> '
                                 f'{label}</label>')
                else:
                    teile.append(f'<span class="ls-inactive">{escape(alias)} · Zugang inaktiv</span>')
            teile.append("</div></fieldset>" + feld)
            if aktiv and optionen:
                teile.append(_aktion("Gemeinsamen Auftrag vergeben"))
            teile.append("</form></details>")
    return plaene, "".join(teile)


def _aktion(text):
    return ('<label class="ls-fallback"><input required type="checkbox"> Auswahl geprüft</label>'
            '<div class="ls-row"><output aria-live="polite"></output>'
            f'<button class="ls-primary" type="submit">{text}</button></div>')


def _auswahl(werte, erlaubt):
    return bool(werte) and len(werte) == len(set(werte)) and set(werte) <= erlaubt


def registrieren(app):
    @app.get("/classroom/gruppen/{gid}/erhebungen/foerdergruppen")
    @app.post("/classroom/gruppen/{gid}/erhebungen/foerdergruppen")
    async def foerdergruppen(request: Request, gid: int):
        settings = app.state.settings
        if settings.product != "classroom" or not 0 < gid < 2**63:
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        form = await request.form(max_files=0) if request.method == "POST" else None
        db, owner = app.state.db, request.state.lehrer_id
        row = db.execute("""SELECT name FROM classroom_gruppen WHERE id=? AND lehrer_id=?
            AND id NOT IN (SELECT gruppe FROM classroom_archiv)""", (gid, owner)).fetchone()
        if not row:
            return HTMLResponse("Nicht gefunden.", 404)
        basis = f"/classroom/gruppen/{gid}/erhebungen"
        gruppen, offen = _einteilung(db, gid)
        plaene, felder = _gruppenplan(settings.webroot, gruppen)
        ablauf = expires_aus_tagen(None)
        if form is not None:
            plan = plaene.get(form.get("stand"))
            ziele, keys = form.getlist("ziel"), form.getlist("pos")
            if (not plan or set(form) != {"stand", "ziel", "pos"} or len(form.getlist("stand")) != 1
                    or not _auswahl(ziele, plan[1].keys()) or not _auswahl(keys, plan[2].keys())):
                return HTMLResponse('<p>Bitte mindestens ein Kürzel und eine Übung wählen. '
                    'Bei Änderungen an Gruppe, Erhebung oder Katalog die Auswahl erneut prüfen. '
                    f'Kein Auftrag erstellt.</p><a href="{basis}/foerdergruppen">Zur Planung</a>', 409)
            name, aktiv, optionen = plan
            return _vergeben(db, settings, owner, gid, f"[{row[0]}] {name} üben",
                             {int(mid): aktiv[mid] for mid in ziele}, [optionen[k] for k in keys], ablauf)
        body = ('<p>Jeweils der letzte Test pro Kind. Inaktive Zugänge sind nicht auswählbar. '
                'Arbeitsblätter bleiben im Lehrkraftbereich.</p>'
                f'<p>Aufträge bis {date.fromisoformat(ablauf):%d.%m.%Y} · '
                f'<a href="/classroom/gruppen/{gid}#personen">Zugänge verwalten</a></p>')
        if offen:
            body += '<p>Ohne Erhebung · ' + ", ".join(map(escape, offen)) + '</p>'
        if not gruppen:
            body += f'<p><a href="{basis}">Zuerst eine Erhebung eintragen</a></p>'
        return seite(request, app, gid, row[0], 1, body + felder)

    @app.get("/classroom/gruppen/{gid}/erhebungen/{ident}/foerderung")
    @app.post("/classroom/gruppen/{gid}/erhebungen/{ident}/foerderung")
    async def foerderung(request: Request, gid: int, ident: int):
        settings = app.state.settings
        if settings.product != "classroom" or not all(0 < i < 2**63 for i in (gid, ident)):
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        form = await request.form(max_files=0) if request.method == "POST" else None
        db, owner = app.state.db, request.state.lehrer_id
        zurueck = f"/classroom/gruppen/{gid}/erhebungen#verlauf"
        row = db.execute("""SELECT g.name,m.id,m.kuerzel,m.code_hash IS NOT NULL,e.datum,e.subtraktion,e.multiplikation,
            e.division,e.operationen,e.zahlen FROM classroom_lernstand5 e
            JOIN classroom_mitglieder m ON m.id=e.mitglied JOIN classroom_gruppen g ON g.id=m.gruppe
            WHERE g.id=? AND g.lehrer_id=? AND e.id=?
            AND g.id NOT IN (SELECT gruppe FROM classroom_archiv)
            AND NOT EXISTS (SELECT 1 FROM classroom_lernstand5 neu
                            WHERE neu.mitglied=m.id AND neu.datum>e.datum)""", (gid, owner, ident)).fetchone()
        if not row:
            return HTMLResponse(f'<a href="{zurueck}">Aktuelle Erhebung auswählen</a>', 404)
        gruppe, mid, alias, zugang, datum, *punkte = row
        optionen, felder = _vorschlag(settings.webroot, punkte, ident)
        ablauf = expires_aus_tagen(None)
        if form is not None:
            keys = form.getlist("pos")
            if set(form) != {"pos"} or not _auswahl(keys, optionen.keys()):
                return HTMLResponse(f'<p>Auswahl fehlt oder hat sich geändert. Kein Auftrag erstellt.</p>'
                                    f'<a href="{zurueck}">Erneut auswählen</a>', 409)
            return _vergeben(db, settings, owner, gid, f"[{gruppe}] Mathematik üben",
                             {mid: ident}, [optionen[k] for k in keys], ablauf)
        tag = date.fromisoformat(datum).strftime("%d.%m.%Y")
        body = (f'<a href="/classroom/gruppen/{gid}/erhebungen?ansicht=verlauf&amp;mitglied={mid}">← Lernentwicklung</a><h2>Förderung für {escape(alias)}</h2>'
                f'<p>{escape(gruppe)} · Lernstand 5 vom {tag}</p>'
                '<p>Prüfe die Vorschläge und wähle passende Übungen aus. Die Stufen der Lernapps '
                'sind unabhängig von der Teststufe. Arbeitsblätter bleiben im Lehrkraftbereich.</p>'
                f'<form class="ls-plan" data-title="Mathematik üben" data-alias="{escape(alias)}" method="post">{felder}')
        if optionen:
            if not zugang:
                body += (f'<p><strong>Der persönliche Zugang ist inaktiv.</strong> '
                         f'<a href="/classroom/gruppen/{gid}#personen">Zugang in der Gruppe einrichten</a>, '
                         'damit die Übungen geöffnet werden können.</p>')
            body += (f'<p>Nur {escape(alias)} erhält die ausgewählten Übungen auf der persönlichen '
                     f'Startseite bis {date.fromisoformat(ablauf):%d.%m.%Y}. Testwerte bleiben privat.</p>'
                     + _aktion("Persönlichen Auftrag vergeben"))
        return seite(request, app, gid, gruppe, 2, body + "</form>")
