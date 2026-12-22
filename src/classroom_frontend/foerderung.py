"""Lernstand 5: Vorschläge aus dem aktuellen Katalog, Vergabe an genau ein Mitglied."""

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
from .classroom_konten import _cr_page, _cr_require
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


def _vorschlag(webroot, punkte, ident):
    karten = _appkatalog(webroot)
    blaetter = _blaetter()
    auswahl, teile = {}, []
    for (name, maximum), (bereich, plaene), p, stufe in zip(BEREICHE, PLAENE, punkte, stufen(punkte), strict=True):
        ziel, *refs = plaene[stufe]
        level = stufe if stufe in ("ok", "Lücken") else "Stufe " + stufe
        teile.append(f"<fieldset><legend><strong>{name}</strong> · {p}/{maximum} · {level}</legend><p>{ziel}</p>")
        vorhanden = 0
        for ref in refs:
            pos = _position(webroot, karten, ref)
            if not pos:
                continue
            # Eine geänderte Version oder ein anderes Testresultat erfordert eine neue Auswahl.
            key = sha256(json.dumps([ident, pos], sort_keys=True).encode()).hexdigest()
            auswahl[key] = pos
            checked = " checked" if not vorhanden and stufe in ("Lücken", "1a", "1b", "1") else ""
            teile.append(f'<p><label><input type="checkbox" name="pos" value="{key}"{checked}> '
                         f'{escape(pos["titel"])}</label> · <a target="_blank" rel="noopener" '
                         f'href="{escape(position_url(pos))}">Vorschau ↗</a></p>')
            vorhanden += 1
        if not vorhanden:
            teile.append("<p>Keine passende Lernapp im aktuellen Katalog.</p>")
        for blatt in blaetter.get((bereich, level), []):
            teile.append(f'<p><a target="_blank" rel="noopener" href="/classroom/lernstand/{blatt["url"]}">'
                         f'Arbeitsblatt · {escape(blatt["name"])} ↗</a></p>')
        teile.append("</fieldset>")
    return auswahl, "".join(teile)


def registrieren(app):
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
            if (not keys or set(form) != {"pos"} or len(keys) != len(set(keys))
                    or not set(keys) <= optionen.keys()):
                return HTMLResponse(f'<p>Auswahl fehlt oder hat sich geändert. Kein Auftrag erstellt.</p>'
                                    f'<a href="{zurueck}">Erneut auswählen</a>', 409)
            try:
                auftrag, _ = create_auftrag(db, settings, lehrer_id=owner, gruppe_id=gid, modus="code",
                    titel=f"[{gruppe}] Mathematik üben", positionen=[optionen[k] for k in keys],
                    expires=ablauf, ausgabe=dict(ziel=[mid], portal=True, faellig="", aufgabe=""))
            except ClassroomError as exc:
                return HTMLResponse(escape(exc.code), exc.status)
            return RedirectResponse(f'/classroom/auftraege/{auftrag["id"]}', 303)
        tag = date.fromisoformat(datum).strftime("%d.%m.%Y")
        body = (f'<a href="{zurueck}">← Lernentwicklung</a><h1>Förderung für {escape(alias)}</h1>'
                f'<p>{escape(gruppe)} · Lernstand 5 vom {tag}</p>'
                '<p>Prüfe die Vorschläge und wähle passende Übungen aus. Die Stufen der Lernapps '
                'sind unabhängig von der Teststufe. Arbeitsblätter bleiben im Lehrkraftbereich.</p>'
                f'<form method="post">{felder}')
        if optionen:
            if not zugang:
                body += (f'<p><strong>Der persönliche Zugang ist inaktiv.</strong> '
                         f'<a href="/classroom/gruppen/{gid}#personen">Zugang in der Gruppe einrichten</a>, '
                         'damit die Übungen geöffnet werden können.</p>')
            body += (f'<p>Nur {escape(alias)} erhält die ausgewählten Übungen auf der persönlichen '
                     f'Startseite bis {date.fromisoformat(ablauf):%d.%m.%Y}. Testwerte bleiben privat.</p>'
                     '<button>Persönlichen Auftrag vergeben</button>')
        return HTMLResponse(_cr_page("Förderung", body + "</form>", request, app))
