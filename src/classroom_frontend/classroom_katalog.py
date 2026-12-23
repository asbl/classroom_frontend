from __future__ import annotations

from collections import defaultdict
import html
import json
import re
from urllib.parse import parse_qs, urlsplit
from pathlib import Path
from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from classroom_core.manifest import stunden_aliasse, stunden_id
from classroom_core.catalog import CatalogReader, classroom_reader, webroot_reader
from classroom_core.classroom_basis import (
    ClassroomError,
    DEFAULT_EXPIRES_DAYS,
    KLASSE_RE,
    MAX_EXPIRES_DAYS,
    MAX_POSITIONEN,
    MAX_TITEL,
    asset_version,
    list_auftraege,
    position_url,
)
from .classroom_konten import (
    _cr_page,
    _cr_user,
    _lehrer,
)
from .classroom_ansichten import seitenwechsel


# ---------------------------------------------------------------- Positionen aus Manifest

def _app_titel(manifest: dict) -> dict:
    titel = {}
    varianten = {}
    for stunde in manifest.get("stunden") or []:
        for uebung in stunde.get("uebungen") or []:
            if not uebung.get("set") or not uebung.get("url"):
                continue
            alternativ = (uebung.get("titel_alt") or "").strip() or (uebung.get("app_titel") or "").strip()
            query = parse_qs(urlsplit(uebung["url"]).query)
            modus = query.get("modus", [""])[0].replace("_", " ").replace("-", " ")
            if modus and " · " not in alternativ and not uebung.get("titel_alt"):
                name = alternativ or re.sub(r"^[a-z]+\d+_", "", (uebung.get("app") or "").removesuffix(".html"))
                stufe = f" – Stufe {query['stufe'][0]}" if query.get("stufe") else ""
                alternativ = f"{name[:1].upper() + name[1:] or 'Übung'} · {modus.capitalize()}{stufe}"
            if alternativ:
                titel[id(uebung)] = alternativ
                continue
            app = uebung.get("app") or ""
            name = re.sub(r"^[a-z]+\d+_", "", app.removesuffix(".html")).replace("_", " ")
            name = name[:1].upper() + name[1:] if name else "Übung"
            sets = varianten.setdefault(name, {})
            nummer = sets.setdefault(uebung["set"], len(sets) + 1)
            titel[id(uebung)] = f"{name} · Übung {nummer}"
    return titel


# Datei-Cache des App-Katalogs nach (mtime, size). Klassenmanifeste liest ausschließlich der
# Inhaltskatalog von classroom_core (CatalogReader, ADR 0001).
_json_cache: dict[str, tuple] = {}


def _gelesen(path: Path):
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    treffer = _json_cache.get(str(path))
    if treffer and treffer[0] == key:
        return treffer[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _json_cache[str(path)] = (key, data)
    return data


def _appkatalog(webroot: str) -> dict:
    data = _gelesen(Path(webroot) / "klasse-katalog" / "katalog.json")
    return data if isinstance(data, dict) else {}


def _app_position(karten, teile):
    if len(teile) == 4:
        _, datei, modus, stufe = teile
        karte = karten.get(datei)
        for mode in karte["modi"] if karte else []:
            if mode["id"] != modus:
                continue
            for level in mode["stufen"]:
                if level["id"] == stufe:
                    return {"klasse": "klasse-katalog", "set": "|".join(teile), "url": level["url"],
                            **({"v": karte["v"]} if karte.get("v") else {}),
                            "titel": f"{karte['titel']} · {mode['titel']} – {level['titel']}"}
    raise ClassroomError(400, "Diese App, dieser Modus oder diese Stufe ist nicht verfügbar.")


def positionen_aus_text(webroot: str, text: str, *, reader: CatalogReader | None = None) -> list[dict]:
    """`app | Datei | Modus | Stufe` oder `Klasse | Stunde | Set | Titel(optional)`.
    Die URL stammt ausschließlich aus dem jeweils veröffentlichten Katalog."""
    if reader is None:
        reader = webroot_reader(webroot)
    out = []
    karten = None
    for zeile in (text or "").splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#"):
            continue
        teile = [t.strip() for t in zeile.split("|")]
        if teile[0] == "app":
            if karten is None:
                karten = _appkatalog(webroot)
            out.append(_app_position(karten, teile))
            continue
        if len(teile) < 3:
            raise ClassroomError(400, f"Position unleserlich (klasse | stunde | set | titel?): {zeile[:60]!r}")
        klasse, stunde_angabe, set_id = teile[0], teile[1], teile[2]
        titel = teile[3] if len(teile) > 3 else ""
        if not KLASSE_RE.fullmatch(klasse):
            raise ClassroomError(400, f"Unbekannte Klasse: {klasse!r}")
        manifest = reader.manifest_v1(klasse)
        if not manifest:
            raise ClassroomError(400, f"Kein veröffentlichtes Manifest für {klasse}.")
        treffer = None
        for stunde in manifest.get("stunden", []):
            sid = stunden_id(stunde)
            aliase = {sid, stunde.get("datum") or "", *stunden_aliasse(stunde)}
            if stunde_angabe not in aliase:
                continue
            for u in stunde.get("uebungen") or []:
                if u.get("set") == set_id and u.get("url"):
                    treffer = (sid, u)
                    break
            if treffer:
                break
        if not treffer:
            raise ClassroomError(400, f"Set {set_id!r} nicht in Stunde {stunde_angabe!r} von {klasse} gefunden.")
        sid, u = treffer
        out.append({"klasse": klasse, "stunde": sid, "set": set_id, **({"v": u["v"]} if u.get("v") else {}),
                    "titel": titel or _app_titel(manifest)[id(u)], "url": u["url"]})
    if not out:
        raise ClassroomError(400, "Mindestens eine Position angeben.")
    if len(out) > MAX_POSITIONEN:
        raise ClassroomError(400, f"Maximal {MAX_POSITIONEN} Positionen pro Auftrag.")
    return out


def _katalog_thema(stunde: dict, uebung: dict) -> str:
    alternativ = (uebung.get("thema_alt") or "").strip() or (uebung.get("app_thema") or "").strip()
    if alternativ:
        return alternativ
    thema = (stunde.get("thema") or "").strip()
    if thema.casefold() == "klausur":
        return "Weitere Übungen"
    return thema


def _abgedeckt(karte, klasse, url):
    query = parse_qs(urlsplit(url).query)
    for mode in karte.get('modi', []):
        if mode['id'] not in query.get('modus', []):
            continue
        for level in mode['stufen']:
            if level['id'] in query.get('stufe', ['frei']) and klasse in {
                    f'klasse-{nr:02d}' for nr in level.get('klassen', karte['klassen'])}:
                return True
    return False


def katalog(webroot: str, apps=None, *, reader: CatalogReader | None = None) -> list[dict]:
    """Öffentliche Karten nach Fachthema, ohne Unterrichts- oder Materialdaten."""
    if apps is None:
        apps = _appkatalog(webroot)
    out = []
    if reader is None:
        reader = webroot_reader(webroot)
    for klasse in reader.scopes():
        manifest = reader.manifest_v1(klasse)
        if not manifest:
            continue
        themen = {}
        titel = _app_titel(manifest)
        for st in manifest.get("stunden", []) or []:
            sid = stunden_id(st)
            for u in st.get("uebungen") or []:
                if not u.get("url") or not u.get("set"):
                    continue
                direkt = apps.get(u.get('app'), {})
                if not (u.get('titel_alt') or u.get('thema_alt')) and _abgedeckt(direkt, klasse, u['url']):
                    continue
                thumb = u.get("thumb") or ""
                thumb = f"/{klasse}/{thumb}" if thumb.startswith("apps/vorschau/") else None
                thema = u.get('thema_alt') or u.get('app_thema') or direkt.get('thema') or _katalog_thema(st, u)
                ueb = themen.setdefault(thema, {})
                href = position_url({"klasse": klasse, "url": u["url"]})
                ueb.setdefault((href, u["set"]), {"set": u["set"], "titel": titel[id(u)],
                                                  "subject": u.get('subject') or direkt.get('subject'),
                                                  "subtopic": u.get('subtopic') or direkt.get('subtopic'),
                                                  "teilthema": direkt.get('teilthema') or u.get('subtopic'),
                                                  "href": href, "thumb": thumb, "stunde": sid})
        stunden = [{"thema": thema, "uebungen": list(karten.values())} for thema, karten in themen.items()]
        if stunden:
            out.append({"klasse": klasse, "stunden": stunden})
    return out


def _in_sammlung(level, auswahl):
    """`mathewettbewerb` oder `mathewettbewerb:B`; ohne Auswahl gilt jede Stufe."""
    if not auswahl:
        return True
    kennung, _, gruppe = auswahl.partition(":")
    gruppen = level.get("sammlungen", {}).get(kennung)
    return bool(gruppen) and (not gruppe or gruppe in gruppen)


def _sammlungen_text(karte, stufen):
    """Kennzeichnung auf der Karte: „Mathewettbewerb A, B“."""
    texte = []
    for kennung, sammlung in karte.get("sammlungen", {}).items():
        gruppen = sorted({g for level in stufen for g in level.get("sammlungen", {}).get(kennung, [])})
        if gruppen:
            texte.append(f"{sammlung['titel']} {', '.join(gruppen)}")
    return " · ".join(texte)


def _klassen_text(klassen):
    klassen = sorted(klassen)
    if len(klassen) > 1 and klassen == list(range(klassen[0], klassen[-1] + 1)):
        return f"Klasse {klassen[0]}–{klassen[-1]}"
    return "Klasse " + ", ".join(map(str, klassen))


def _bild(url):
    return (f"<img src='{html.escape(url)}' alt='' loading='lazy' decoding='async'>" if url
            else "<span class='platzhalter' aria-hidden='true'></span>")


def _katalogkarte(schluessel, bild, titel, zeilen, modi, checkbox):
    """Eine Karte je App. `modi`: (Titel, Bild, Hinweis, Präfix im Auftrag, [(Wert, Text, Link)]).
    Ohne JavaScript stehen alle Modi untereinander; classroom-filter.js zeigt immer nur einen."""
    kopf = "".join(f"<span class='{art}'>{html.escape(text)}</span>" for art, text in zeilen if text)
    teile = [f"<article class='karte appkarte' data-karte='{html.escape(schluessel)}'>"
             f"<details name='katalogkarte'><summary>{_bild(bild)}<span class='kartenkopf'>"
             f"<strong>{html.escape(titel)}</strong>{kopf}</span></summary><div class='kartenpanel'>"]
    for name, modusbild, hinweis, praefix, stufen in modi:
        teile.append(f"<section class='modus' data-titel='{html.escape(praefix)}'>{_bild(modusbild)}"
                     f"<h3>{html.escape(name)}</h3>"
                     + (f"<span class='kmeta'>{html.escape(hinweis)}</span>" if hinweis else "") + "<ul>")
        for wert, text, href in stufen:
            text, href = html.escape(text), html.escape(href)
            if checkbox:
                teile.append(f"<li><label><input type='checkbox' name='pos' form='auftrag-form' value='{html.escape(wert)}'>"
                             f"{text}</label><a target='_blank' rel='noopener' href='{href}'>Ausprobieren ↗</a></li>")
            else:
                teile.append(f"<li><a href='{href}'>{text}</a></li>")
        teile.append("</ul></section>")
    return "".join(teile) + "</div></details></article>"


def _paket_karte(varianten, klasse, checkbox):
    namen = {v["titel"].partition(" · ")[0] for v in varianten}
    titel = varianten[0]["titel"] if len(varianten) == 1 else namen.pop() if len(namen) == 1 else varianten[0]["titel"] + " u. a."
    stufen = [(f"{klasse}|{v['stunde']}|{v['set']}", v["titel"], v["href"]) for v in varianten]
    bild = varianten[0]["thumb"]
    zeilen = [("kmeta", _klassen_text([int(klasse[-2:])]) if KLASSE_RE.fullmatch(klasse) else klasse)]
    return _katalogkarte(stufen[0][0], bild, titel, zeilen, [("Übungen", "", "", "", stufen)], checkbox)


def _app_karte(karte, modi, checkbox, suche=""):
    def pfad(datei):
        return f"/klasse-katalog/apps/{datei}" if datei else ""

    bereiche = []
    for mode in modi:
        stufen = [(f"app|{karte['app']}|{mode['id']}|{level['id']}", level["titel"], f"/klasse-katalog/{level['url']}")
                  for level in mode["stufen"]]
        bereiche.append((mode["titel"], pfad(mode.get("bild") or karte["bild"]), _sammlungen_text(karte, mode["stufen"]),
                         f"{karte['titel']} · {mode['titel']}", stufen))
    treffer = ""
    if suche and suche not in f"{karte['titel']} {karte['thema']}".lower():
        treffer = ", ".join(m["titel"] for m in modi[:2]) + (f" und {len(modi) - 2} weitere" if len(modi) > 2 else "")
    zeilen = [("kmeta", f"{_klassen_text(karte['klassen'])} · {len(modi)} {'Modus' if len(modi) == 1 else 'Modi'}"),
              ("kmeta", _sammlungen_text(karte, [level for mode in modi for level in mode["stufen"]])), ("treffer", treffer)]
    return _katalogkarte(f"app|{karte['app']}|", pfad(karte["bild"] or modi[0].get("bild")), karte["titel"], zeilen, bereiche, checkbox)


def _auswahl(request, app, checkbox=False, filter_action="/classroom", extra_hidden="", *, reader=None):
    root = app.state.settings.webroot
    apps = _appkatalog(root)
    if reader is None:
        reader = classroom_reader(app.state.settings)
    kat = katalog(root, apps, reader=reader)
    klasse_f = (request.query_params.get("klasse") or "").strip()
    thema_f = (request.query_params.get("thema") or "").strip()
    suche_raw = (request.query_params.get("q") or "").strip()
    suche = suche_raw.lower()
    fach = request.query_params.get('subject', '')
    teil = request.query_params.get('subtopic', '')
    sammlung = request.query_params.get('sammlung', '')
    klassen = sorted({k["klasse"] for k in kat} | {f"klasse-{nr:02d}" for karte in apps.values() for nr in karte["klassen"]})

    def deckt_klasse(karte, klasse):
        # wie im Karten-Loop: Klasse der App und mindestens eine Stufe, die sie abdeckt
        if klasse not in {f"klasse-{nr:02d}" for nr in karte["klassen"]}:
            return False
        return any(klasse in {f"klasse-{nr:02d}" for nr in level.get("klassen", karte["klassen"])}
                   for mode in karte["modi"] for level in mode["stufen"])

    def fachfilter(item):
        return (not fach or item.get('subject') == fach) and (not teil or item.get('subtopic') == teil)

    # Filter-Optionen nur aus Einträgen, die in der gewählten Klasse auch vorkommen
    eintraege = [karte for karte in apps.values() if fachfilter(karte) and (not klasse_f or deckt_klasse(karte, klasse_f))]
    eintraege += [u for k in kat if not klasse_f or k["klasse"] == klasse_f
                  for st in k["stunden"] for u in st["uebungen"] if fachfilter(u)]

    def auswahlfeld(key, beschriftung, optionen, aktuell):
        optionen_html = ''.join(f"<option value='{html.escape(wert)}'{' selected' if wert == aktuell else ''}>"
                                f"{html.escape(label)}</option>" for wert, label in sorted(optionen.items()))
        return f"<select name='{key}' aria-label='{beschriftung}'><option value=''>{beschriftung}</option>{optionen_html}</select>"

    fach_optionen = {item['subject']: item['subject'].capitalize() for item in eintraege if item.get('subject')}
    if fach:
        fach_optionen.setdefault(fach, fach.capitalize())   # aktiver Filter bleibt als Option sichtbar
    teil_optionen = {item['subtopic']: item.get('teilthema') or item['subtopic'] for item in eintraege if item.get('subtopic')}
    if teil:
        teil_optionen.setdefault(teil, teil)
    fachwahl = auswahlfeld('subject', 'Alle Fächer', fach_optionen, fach)
    teilwahl = auswahlfeld('subtopic', 'Alle Teilthemen', teil_optionen, teil)

    sammlung_optionen = {}
    for karte in apps.values():
        for kennung, eintrag in karte.get("sammlungen", {}).items():
            sammlung_optionen[kennung] = eintrag["titel"]
            sammlung_optionen.update({f"{kennung}:{g}": f"{eintrag['titel']} · Gruppe {g} ({name})"
                                      for g, name in eintrag["gruppen"].items()})
    sammlungwahl = auswahlfeld('sammlung', 'Alle Sammlungen', sammlung_optionen, sammlung) if sammlung_optionen else ""

    def sichtbar(k, st, u):
        if sammlung or not fachfilter(u):      # Sammlungen kennzeichnen nur App-Karten
            return False
        if klasse_f and k["klasse"] != klasse_f:
            return False
        if suche:
            hay = " ".join([u["titel"], st["thema"]]).lower()
            if suche not in hay:
                return False
        return True

    # Eine Ebene pro Thema. Der Themenfilter greift erst danach, damit die Themenleiste
    # auch die Trefferzahlen der übrigen Themen zeigt.
    bloecke, faecher = {}, {}
    for karte in sorted(apps.values(), key=lambda item: item["titel"].lower()):
        if not fachfilter(karte):
            continue
        if klasse_f and klasse_f not in {f"klasse-{nr:02d}" for nr in karte["klassen"]}:
            continue
        modi = []
        for mode in karte["modi"]:
            stufen = [level for level in mode['stufen'] if not klasse_f or klasse_f in {
                f'klasse-{nr:02d}' for nr in level.get('klassen', karte['klassen'])}]
            stufen = [level for level in stufen if _in_sammlung(level, sammlung)]
            if not stufen:
                continue
            begriffe = [karte["titel"], mode["titel"], karte["thema"]] + [level["titel"] for level in stufen] + mode.get("stichworte", [])
            if not suche or suche in " ".join(begriffe).lower():
                modi.append(dict(mode, stufen=stufen))
        if modi:
            werte = [f"app|{karte['app']}|{mode['id']}|{level['id']}" for mode in modi for level in mode["stufen"]]
            bloecke.setdefault(karte["thema"], []).append((werte, _app_karte, (karte, modi, checkbox, suche)))
            faecher.setdefault(karte["thema"], karte.get("subject"))
    for k in kat:
        pakete = {}
        for st in k["stunden"]:
            ueb = [u for u in st["uebungen"] if sichtbar(k, st, u)]
            if ueb:
                pakete.setdefault(st["thema"] or "Übungen", []).extend(ueb)
        for thema, ueb in pakete.items():
            nach_bild = {}
            for u in ueb:
                nach_bild.setdefault(u["thumb"] or (u["href"], u["set"]), []).append(u)
                faecher[thema] = faecher.get(thema) or u.get("subject")
            for varianten in nach_bild.values():
                werte = [f"{k['klasse']}|{v['stunde']}|{v['set']}" for v in varianten]
                bloecke.setdefault(thema, []).append((werte, _paket_karte, (varianten, k["klasse"], checkbox)))
    if thema_f:
        bloecke.setdefault(thema_f, [])      # aktiver Themen-Filter bleibt als Option sichtbar
    teile = []
    n = 0       # zählbare Optionen: eine pro Stufe
    for thema, block in sorted(bloecke.items()):
        if not block or (thema_f and thema != thema_f):
            continue
        teile.append(f"<section class='themenblock' data-thema='{html.escape(thema)}'><h2>{html.escape(thema)}</h2><div class='karten'>")
        for werte, bauen, argumente in block:
            n += len(werte)
            teile.append(bauen(*argumente))
        teile.append("</div></section>")

    def wahl(name, wert, text, aktuell, zahl=None):
        return (f"<label><input type='radio' name='{name}' value='{html.escape(wert)}'{' checked' if wert == aktuell else ''}>"
                f"<span>{html.escape(text)}</span>" + ("" if zahl is None else f"<small>{zahl}</small>") + "</label>")

    nach_fach = defaultdict(list)
    for thema, block in sorted(bloecke.items()):
        nach_fach[(faecher.get(thema) or "").capitalize()].append((thema, len(block)))
    themenwahl = wahl("thema", "", "Alle Themen", thema_f, sum(map(len, bloecke.values())))
    for name in sorted(nach_fach, key=lambda name: (not name, name)):
        themenwahl += f"<span class='fach'>{html.escape(name or 'Weitere')}</span>"
        themenwahl += "".join(wahl("thema", thema, thema, thema_f, zahl) for thema, zahl in nach_fach[name])
    # Filter bleiben auf derselben zusammengeführten Ansicht; im Erstellungsmodus (neu=1) mitnehmen.
    filter_aktiv = any((klasse_f, thema_f, suche_raw, fach, teil, sammlung))
    reset_url = filter_action + ("#katalog" if checkbox and filter_action == "/classroom" else "")
    zuruecksetzen = (f"<a class='filter-reset' href='{html.escape(reset_url)}'>Zurücksetzen</a>"
                     if filter_aktiv else "")
    mengenlabel = "Übung" if n == 1 else "Übungen"
    klassenwahl = wahl("klasse", "", "Alle", klasse_f) + "".join(
        wahl("klasse", kl, kl.removeprefix("klasse-").lstrip("0"), klasse_f) for kl in klassen)
    # Das Formular umfasst Kopfzeile und Themenleiste; im Raster von .katalog-layout stehen
    # beide als eigene Zellen (display: contents), die Karten liegen außerhalb des Formulars.
    filter_html = (
        f"<form method='get' action='{html.escape(filter_action)}' class='filter'><div class='filter-kopf'>"
        + ("<input type='hidden' name='neu' value='1'>" if checkbox and filter_action == "/classroom" else "")
        + extra_hidden
        + f"<input type='search' id='katalog-suche' name='q' aria-label='Übungen suchen' value='{html.escape(suche_raw)}'"
        " placeholder='App, Modus oder Stufe suchen …'>"
        "<div class='filter-aktionen'><button type='submit'>Filtern</button>" + zuruecksetzen
        + f"<span class='kmeta filter-anzahl' role='status'>{n} {mengenlabel}</span></div>"
        f"<fieldset class='klassenwahl'><legend>Klasse</legend>{klassenwahl}</fieldset>"
        f"<details class='filter-weitere'{' open' if fach or teil or sammlung else ''}><summary>Weitere Filter</summary>"
        f"<div class='filter-felder'>{fachwahl}{teilwahl}{sammlungwahl}</div></details></div>"
        f"<fieldset class='themenleiste'><legend>Themen</legend>{themenwahl}</fieldset></form>")
    return filter_html, "".join(teile) or "<p>Keine Treffer. Entferne einen Filter oder kürze den Suchbegriff.</p>"


def _meine_auftraege_html(auftraege) -> str:
    rows = "".join(
        "<tr><td><a href='/classroom/auftraege/{id}'>{titel}</a></td><td>{modus}</td>"
        "<td>{n}</td><td>{teilnehmer}</td><td>{expires}</td></tr>".format(
            id=a["id"], titel=html.escape(a["titel"]), modus=html.escape(a["modus"]),
            n=len(a["positionen"]), teilnehmer=a["teilnehmer"], expires=a["expires"])
        for a in auftraege)
    leer = "<tr><td colspan='5'>Noch keine Aufträge.</td></tr>"
    return ("<section id='auftraege'><h2>Meine Aufträge</h2>"
            "<table class='liste'><thead><tr><th>Titel</th><th>Modus</th><th>Positionen</th>"
            f"<th>Teilnehmer</th><th>Läuft ab</th></tr></thead><tbody>{rows or leer}</tbody></table></section>")


def _neu_auftrag_form(lehrer_id: int) -> str:
    # Leiste am unteren Rand: eingeklappt nur der Stand, geöffnet Reihenfolge und Angaben zum Auftrag
    return f"""
      <details id='auswahl'>
        <summary title='Auswahl und Eingaben bleiben beim Filtern in diesem Tab erhalten.'><span class='korb-stand'><b>Neuer Auftrag <span class='korb-badge' id='korb-anzahl'></span></b>
          <small id='korb-kurz'>Karte öffnen und Übungen auswählen.</small></span>
          <span class='korb-knopf'></span></summary>
        <form method='post' action='/classroom/auftraege' id='auftrag-form' data-korb='{lehrer_id}' data-max='{MAX_POSITIONEN}'>
          <div class='korb-spalte'><p id='korb-hinweis' role='status'>Übungen im Katalog auswählen.</p>
          <ol id='korb' aria-label='Ausgewählte Übungen'></ol></div>
          <div class='auftrag-felder'><label><span>Titel</span><input name='titel' maxlength='{MAX_TITEL}' required></label>
          <label><span>Modus</span><select name='modus'>
            <option value='code'>Code + Pseudonym · frei</option>
            <option value='lti'>Moodle/LTI · verbindlich</option>
            <option value='beide'>Code + Moodle/LTI</option></select></label>
          <label class='tage-feld'><span>Löschfrist</span>
            <span class='tage-eingabe'><input name='tage' type='number' inputmode='numeric' min='1'
              max='{MAX_EXPIRES_DAYS}' value='{DEFAULT_EXPIRES_DAYS}' title='1 bis {MAX_EXPIRES_DAYS} Tage'
              aria-label='Löschfrist in Tagen'><span>Tage</span></span></label>
          <button class='auftrag-submit' type='submit'>Auftrag anlegen</button></div>
        </form>
      </details>"""


def _material_links(webroot, filters, *, reader: CatalogReader | None = None):
    """Freigegebene Lesefassungen für Lehrkräfte, getrennt von bewertbaren Übungen."""
    groups = []
    if reader is None:
        reader = webroot_reader(webroot)
    for klasse in reader.scopes():
        if not KLASSE_RE.fullmatch(klasse) or (filters.get("klasse") and filters["klasse"] != klasse):
            continue
        manifest = reader.manifest_v1(klasse) or {}
        links = {}
        for hour in manifest.get("stunden", []):
            if filters.get("thema") and filters["thema"] != hour.get("thema"):
                continue
            for item in hour.get("material", []):
                if item.get("kind") not in ("presentation", "qmd") or not item.get("url"):
                    continue
                if any(filters.get(key) and filters[key] != item.get(key) for key in ("subject", "subtopic")):
                    continue
                title = item.get("titel") or item["name"]
                if filters.get("q", "").strip().casefold() not in title.casefold():
                    continue
                url = item["url"]
                parsed = urlsplit(url)
                external = parsed.scheme in ("http", "https") and bool(parsed.netloc)
                if (parsed.scheme or parsed.netloc) and not external:
                    continue
                if not external and (url.startswith("/") or ".." in parsed.path.split("/")):
                    continue
                href = url if external else f"/{klasse}/{url}"
                action = "Präsentieren" if item["kind"] == "presentation" else "Lesen"
                links[url] = f'<li><a href="{html.escape(href)}">{html.escape(title)} · {action}</a></li>'
        if links:
            groups.append(f"<h3>Klasse {int(klasse[-2:])}</h3><ul>{''.join(links.values())}</ul>")
    if not groups:
        return ""
    return "<details><summary>Folien und Dokumente</summary>" + "".join(groups) + "</details>"


def katalog_page(request: Request, app) -> HTMLResponse:
    """Vorschau für Gäste, integrierte Auswahl und eigene Aufträge für Lehrkräfte."""
    _v = asset_version()
    user = _cr_user(request, app)
    account = _lehrer(app.state.db, user) if user else None
    eingeloggt = bool(account and account["aktiv"])
    neu = bool(request.query_params.get("neu"))
    if neu and not eingeloggt:
        return RedirectResponse("/classroom/login", status_code=303)
    if eingeloggt:
        request.state.lehrer_id = account["id"]
    reader = classroom_reader(app.state.settings)
    filter_html, karten = _auswahl(request, app, checkbox=eingeloggt, reader=reader)
    if eingeloggt:
        karten = _material_links(app.state.settings.webroot, request.query_params, reader=reader) + karten
        auftraege = list_auftraege(app.state.db, account["id"])
        # kompakte Umschaltung statt dominanter Tab-Leiste; Aufträge siehe Anker #auftraege
        # Filter und Themen über bzw. neben den Karten, der neue Auftrag als Leiste am unteren Rand
        body = (seitenwechsel(auftrag_count=len(auftraege), katalog=True,
                             views=app.state.settings.product == "classroom")
                + _meine_auftraege_html(auftraege)
                + "<section id='katalog'><h1>Übungskatalog</h1>"
                + f"<div class='katalog-layout'>{filter_html}<div class='karten-spalte'>{karten}</div></div>"
                + _neu_auftrag_form(account['id'])
                + f"</section><script src='/classroom-katalog.js?v={_v}' defer></script>")
    else:
        body = ('<h1>Übungskatalog</h1>'
                f"<div class='katalog-layout'>{filter_html}<div class='karten-spalte'>{karten}</div></div>")
    body += f"<script src='/classroom-filter.js?v={_v}' defer></script>"
    return HTMLResponse(_cr_page("Katalog", body, request, app), headers={"Cache-Control": "no-cache"})
