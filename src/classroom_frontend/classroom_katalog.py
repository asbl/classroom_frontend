from __future__ import annotations

from collections import Counter, defaultdict
from statistics import median
from datetime import date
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
from .unterricht import leselink, startkarten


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


def _karte(varianten, klasse, checkbox):
    thumb = varianten[0]["thumb"]
    bild = (f"<img src='{html.escape(thumb)}' alt='' loading='lazy' decoding='async'>" if thumb
            else "<span class='platzhalter' aria-hidden='true'></span>")
    einzeln = len(varianten) == 1
    teile = ["<div class='karte appkarte'>", "" if einzeln else bild]
    for variante in varianten:
        text = (bild if einzeln else "") + html.escape(variante["titel"])
        if checkbox:
            wert = html.escape(f"{klasse}|{variante['stunde']}|{variante['set']}")
            teile.append(f"<label><input type='checkbox' name='pos' form='auftrag-form' value='{wert}'>{text}</label>")
            teile.append(f"<a target='_blank' rel='noopener' href='{html.escape(variante['href'])}'>Ausprobieren ↗</a>")
        else:
            teile.append(f"<a href='{html.escape(variante['href'])}'>{text}</a>")
    teile.append(f"<span class='kmeta'>{html.escape(klasse)}</span>")
    return "".join(teile) + "</div>"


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


def _app_karte(karte, mode, checkbox):
    datei = mode.get("bild") or karte["bild"]
    bild = (f"<img src='/klasse-katalog/apps/{html.escape(datei)}' alt='' loading='lazy' decoding='async'>"
            if datei else "<span class='platzhalter' aria-hidden='true'></span>")
    klassen = html.escape(", ".join(map(str, mode.get('klassen', karte['klassen']))))
    titel = html.escape(f"{karte['titel']} · {mode['titel']}")
    aktion = "Frei üben" if mode["frei"] else "Stufe wählen"
    kopf = f"{bild}<strong>{titel}</strong><span class='kmeta'>Klasse {klassen}</span>"
    stufen = mode["stufen"]
    if sammlung := _sammlungen_text(karte, stufen):
        kopf += f"<span class='kmeta'>{html.escape(sammlung)}</span>"
    if len(stufen) == 1:
        # nur eine Stufe (z. B. Frei-Modus): direkt klickbare Karte statt einklappbarer Ebene
        level = stufen[0]
        href = f"/klasse-katalog/{html.escape(level['url'])}"
        text = html.escape(level["titel"])
        if checkbox:
            wert = html.escape(f"app|{karte['app']}|{mode['id']}|{level['id']}")
            aktion_html = (f"<label><input type='checkbox' name='pos' form='auftrag-form' value='{wert}'>{text}</label>"
                           f"<a target='_blank' rel='noopener' href='{href}'>Ausprobieren ↗</a>")
        else:
            aktion_html = f"<a href='{href}'>{text}</a>"
        return f"<div class='karte appkarte'>{kopf}{aktion_html}</div>"
    teile = [f"<details class='karte appkarte'><summary>{kopf}<span>{aktion}</span></summary>"]
    for level in stufen:
        text = html.escape(level["titel"])
        if checkbox:
            wert = html.escape(f"app|{karte['app']}|{mode['id']}|{level['id']}")
            teile.append(f"<label><input type='checkbox' name='pos' form='auftrag-form' value='{wert}'>{text}</label>")
            teile.append(f"<a target='_blank' rel='noopener' href='/klasse-katalog/{html.escape(level['url'])}'>Ausprobieren ↗</a>")
        else:
            teile.append(f"<a href='/klasse-katalog/{html.escape(level['url'])}'>{text}</a>")
    return "".join(teile) + "</details>"


def _auswahl(request, app, checkbox=False, filter_action="/classroom", extra_hidden="", *, reader=None, sichtbar_werte=None):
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

    # Themen-Dropdown: nur Themen, für die es in der gewählten Klasse auch Übungen gibt
    themen = {st["thema"] for k in kat if not klasse_f or k["klasse"] == klasse_f
              for st in k["stunden"] if st["thema"]}
    themen |= {karte["thema"] for karte in apps.values() if not klasse_f or deckt_klasse(karte, klasse_f)}
    if thema_f:
        themen.add(thema_f)   # aktiver Themen-Filter bleibt als Option sichtbar
    themen = sorted(themen)

    def sichtbar(k, st, u):
        if sammlung or not fachfilter(u):      # Sammlungen kennzeichnen nur App-Karten
            return False
        if klasse_f and k["klasse"] != klasse_f:
            return False
        if thema_f and st["thema"] != thema_f:
            return False
        if suche:
            hay = " ".join([u["titel"], st["thema"]]).lower()
            if suche not in hay:
                return False
        return True

    teile = []
    n = 0
    # eine Ebene pro Thema: App-Karten und Klassenpaket-Karten landen im selben Block
    bloecke = {}
    for karte in sorted(apps.values(), key=lambda item: item["titel"].lower()):
        if not fachfilter(karte):
            continue
        if klasse_f and klasse_f not in {f"klasse-{nr:02d}" for nr in karte["klassen"]}:
            continue
        if thema_f and karte["thema"] != thema_f:
            continue
        for mode in karte["modi"]:
            stufen = [level for level in mode['stufen'] if not klasse_f or klasse_f in {
                f'klasse-{nr:02d}' for nr in level.get('klassen', karte['klassen'])}]
            stufen = [level for level in stufen if _in_sammlung(level, sammlung)]
            if not stufen:
                continue
            begriffe = [karte["titel"], mode["titel"], karte["thema"]] + [level["titel"] for level in stufen] + mode.get("stichworte", [])
            if not suche or suche in " ".join(begriffe).lower():
                bloecke.setdefault(karte['thema'], []).append(('app', karte, dict(mode, stufen=stufen)))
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
            for varianten in nach_bild.values():
                bloecke.setdefault(thema, []).append(('paket', k["klasse"], varianten))
    for thema, block in sorted(bloecke.items()):
        offen = ' open' if thema_f or suche or teil or sammlung else ''
        teile.append(f"<details class='themenblock'{offen}><summary>{html.escape(thema)} ({len(block)})</summary><div class='karten'>")
        for eintrag in block:
            if eintrag[0] == 'app':
                _, karte, mode = eintrag
                if sichtbar_werte is not None:
                    sichtbar_werte.update(f"app|{karte['app']}|{mode['id']}|{level['id']}" for level in mode['stufen'])
                teile.append(_app_karte(karte, mode, checkbox))
                n += len(mode["stufen"])      # zählbare Optionen: eine pro Stufe
            else:
                _, klasse, varianten = eintrag
                if sichtbar_werte is not None:
                    sichtbar_werte.update(f"{klasse}|{v['stunde']}|{v['set']}" for v in varianten)
                teile.append(_karte(varianten, klasse, checkbox))
                n += len(varianten)
        teile.append('</div></details>')
    # Filter bleiben auf derselben zusammengeführten Ansicht; im Erstellungsmodus (neu=1) mitnehmen.
    filter_aktiv = any((klasse_f, thema_f, suche_raw, fach, teil, sammlung))
    reset_url = filter_action + ("#katalog" if checkbox and filter_action == "/classroom" else "")
    zuruecksetzen = (f"<a class='filter-reset' href='{html.escape(reset_url)}'>Zurücksetzen</a>"
                     if filter_aktiv else "")
    mengenlabel = "Übung" if n == 1 else "Übungen"
    filter_html = (
        f"<form method='get' action='{html.escape(filter_action)}' class='filter'>"
        + ("<input type='hidden' name='neu' value='1'>" if checkbox and filter_action == "/classroom" else "")
        + extra_hidden
        + f"<input name='q' aria-label='Übungen suchen' value='{html.escape(suche_raw)}' placeholder='Übungen suchen …'>"
        + f"<div class='filter-felder'>{fachwahl}"
        "<select name='klasse' aria-label='Klasse'><option value=''>Alle Klassen</option>"
        + "".join(f"<option value='{html.escape(kl)}'{' selected' if kl == klasse_f else ''}>Klasse {html.escape(kl.removeprefix('klasse-').lstrip('0'))}</option>"
                  for kl in klassen)
        + "</select>"
        "<select name='thema' aria-label='Thema'><option value=''>Alle Themen</option>"
        + "".join(f"<option{' selected' if t == thema_f else ''}>{html.escape(t)}</option>" for t in themen)
        + "</select>"
        f"{teilwahl}{sammlungwahl}</div>"
        "<div class='filter-aktionen'><button type='submit'>Filtern</button>"
        + zuruecksetzen
        + f"<span class='kmeta filter-anzahl'>{n} {mengenlabel}</span></div>"
        + "</form>")
    return filter_html, "".join(teile) or "<p>Keine Treffer.</p>"


MODI = {"code": "Mit Beitrittscode", "lti": "Über Moodle", "beide": "Beitrittscode und Moodle"}


def _wert(p):
    if not p.get("klasse") or not p.get("set"):
        return ""
    if p["klasse"] == "klasse-katalog":
        return p["set"]
    return "|".join((p["klasse"], p.get("stunde", ""), p["set"]))


def _gruppe(titel):
    treffer = re.match(r"^\[([^\[\]]{1,24})\] (.+)$", titel)
    return treffer.groups() if treffer else ("", titel)


def _dauer(db, lehrer_id, auftraege, sichtbar):
    """Median der gemessenen letzten Runden für die eigenen, sichtbaren Übungen."""
    positionen = {a["id"]: a["positionen"] for a in auftraege}
    if not positionen or not sichtbar:
        return {}
    zeiten = defaultdict(list)
    for aid, pos, ms in db.execute("""
        SELECT a.id, f.pos, json_extract(f.zaehler, '$.ms')
        FROM classroom_auftraege a JOIN classroom_pseudonyme p ON p.auftrag_id=a.id
        JOIN classroom_fortschritt f ON f.pseudonym_id=p.id
        WHERE a.lehrer_id=? AND json_extract(f.zaehler, '$.ms') > 0
    """, (lehrer_id,)):
        if not 0 <= pos < len(positionen.get(aid, [])):
            continue
        wert = _wert(positionen[aid][pos])
        if wert in sichtbar and isinstance(ms, int):
            zeiten[wert].append(ms)
    return {wert: max(1, round(median(ms) / 1000)) for wert, ms in zeiten.items() if len(ms) >= 3}


def _meine_auftraege_html(auftraege, db, lehrer_id, karten=""):
    # Ein gemeinsamer Abruf statt einer vollständigen Matrix pro Auftrag.
    fertig = Counter()
    groessen = {a["id"]: len(a["positionen"]) for a in auftraege}
    ergebnisse = db.execute("""
        SELECT a.id, COUNT(*) FROM classroom_auftraege a
        JOIN classroom_pseudonyme p ON p.auftrag_id=a.id
        JOIN classroom_fortschritt f ON f.pseudonym_id=p.id
        WHERE a.lehrer_id=? AND f.status='erledigt' GROUP BY a.id, p.id
    """, (lehrer_id,)) if auftraege else ()
    for aid, n in ergebnisse:
        if n == groessen.get(aid):
            fertig[aid] += 1
    heute = date.today().isoformat()
    rows = []
    gebunden = {row[0] for row in db.execute("""SELECT b.auftrag FROM classroom_gruppenauftraege b
        JOIN classroom_gruppen g ON g.id=b.gruppe WHERE g.lehrer_id=?""", (lehrer_id,))} if auftraege else set()
    gruppen = sorted({html.escape(_gruppe(a["titel"])[0]) for a in auftraege} - {""})
    optionen = "".join(f"<option>{gruppe}</option>" for gruppe in gruppen)
    for a in auftraege:
        aid = a["id"]
        abgelaufen = a["expires"] < heute
        ende = ".".join(reversed(a["expires"].split("-")))
        rows.append(f"""<tr data-gruppe="{html.escape(_gruppe(a['titel'])[0])}" data-ende="{html.escape(a['expires'])}" data-aktiv="{int(not abgelaufen)}">
          <td><a href="/classroom/auftraege/{aid}">{html.escape(a['titel'])}</a><br>
          <small>{"Auftragscode + persönlicher Code" if aid in gebunden else MODI[a['modus']]} · {groessen[aid]} Übungen</small></td>
          <td>{a['teilnehmer']}</td><td>{fertig[aid]}</td>
          <td>{'Abgelaufen' if abgelaufen else 'Aktiv'} · {ende}</td>
          <td><a href="/classroom?neu=1&amp;kopie={aid}#auswahl">Duplizieren</a></td></tr>""")
    return f"""<section id='auftraege' data-owner="{lehrer_id}"><h1>Mein Unterricht</h1>
      <a class="knopf" href="/classroom?neu=1#katalog">+ Neuer Auftrag</a>
      <label class="gruppenauswahl">Lerngruppe
        <select id="gruppen" aria-label="Klasse oder Lerngruppe"><option value="">Alle Gruppen</option>{optionen}</select>
      </label>
      {karten}
      <h2>Meine Aufträge</h2>
      <div class="werkzeuge">
        <input type="search" id="suche" placeholder="Aufträge suchen" aria-label="Aufträge suchen">
        <datalist id="gruppenliste">{optionen}</datalist>
        <select id="laufzeit" aria-label="Gültigkeit"><option value="">Alle Aufträge</option>
          <option value="1">Aktiv</option><option value="0">Abgelaufen</option></select>
        <select id="sortierung" aria-label="Sortierung"><option value="">Neueste zuerst</option>
          <option value="titel">Titel A–Z</option><option value="ende">Enddatum</option></select>
      </div>
      <div class="tablewrap"><table class='liste'><thead><tr><th>Titel</th><th>Beigetreten</th>
        <th>Fertig</th><th>Gültigkeit</th><th>Aktion</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
      <p id="leer" {'hidden' if rows else ''}>{'Keine Treffer.' if rows else 'Noch keine Aufträge. Wähle im Katalog deine ersten Übungen aus.'}</p>
    </section>"""


def _neu_auftrag_form(lehrer_id: int, gruppenwahl="") -> str:
    # eingeklappt; klappt per JS auf, sobald der Korb Einträge hat oder #auswahl angesprungen wird
    return f"""
      <details id='auswahl'>
        <summary title='Auswahl und Eingaben bleiben beim Filtern in diesem Tab erhalten.'>Neuer Auftrag <span class='korb-badge' id='korb-anzahl'></span></summary>
        <form method='post' action='/classroom/auftraege' id='auftrag-form' data-korb='{lehrer_id}'>
          <p id='korb-hinweis' role='status'>Übungen links auswählen.</p>
          <ol id='korb' aria-label='Ausgewählte Übungen'></ol>
          <label><span>Titel</span><input name='titel' maxlength='{MAX_TITEL}' required></label>
          {gruppenwahl}
          <label><span>Zusatz im Titel (optional)</span><input name="gruppe" list="gruppenliste"
            maxlength="24" placeholder="z. B. 6a"></label>
          <small>Ein Titelzusatz allein beschränkt den Zugang nicht.</small>
          <label><span>Zugang</span><select name='modus'>
            <option value='code'>Mit Beitrittscode</option>
            <option value='lti'>Über Moodle</option>
            <option value='beide'>Beitrittscode und Moodle</option></select></label>
          <label class='tage-feld'><span>Automatisch löschen nach</span>
            <span class='tage-eingabe'><input name='tage' type='number' inputmode='numeric' min='1'
              max='{MAX_EXPIRES_DAYS}' value='{DEFAULT_EXPIRES_DAYS}' title='1 bis {MAX_EXPIRES_DAYS} Tage'
              aria-label='Löschfrist in Tagen'><span>Tage</span></span></label>
          <button class='auftrag-submit' type='submit'>Auftrag anlegen</button>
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
                href = leselink(klasse, item)
                if not href:
                    continue
                action = "Präsentieren" if item["kind"] == "presentation" else "Lesen"
                links[href] = f'<li><a href="{html.escape(href)}">{html.escape(title)} · {action}</a></li>'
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
    werte = set()
    filter_html, karten = _auswahl(request, app, checkbox=eingeloggt, reader=reader, sichtbar_werte=werte)
    if eingeloggt:
        karten = _material_links(app.state.settings.webroot, request.query_params, reader=reader) + karten
        auftraege = list_auftraege(app.state.db, account["id"])
        kopie = next((a for a in auftraege if str(a["id"]) == request.query_params.get("kopie")), None)
        daten = {"zuletzt": list(dict.fromkeys(_wert(p) for a in auftraege[:5] for p in a["positionen"] if _wert(p) in werte))}
        daten["dauer"] = _dauer(app.state.db, account["id"], auftraege, werte)
        globale_suche = ""
        if app.state.settings.product == "classroom":
            from .cockpit import suche
            from .lerngruppen import _sichtbar
            globale_suche = ('<form action="/classroom#katalog" class="werkzeuge" role="search">'
                             '<input type="search" name="q" required maxlength="120" aria-label="Unterricht durchsuchen" '
                             'placeholder="Material, Kurse, Stunden, Übungen …"><button>Suchen</button></form>')
            if q := request.query_params.get("q"):
                karten = suche(app.state.db, account["id"], q, _sichtbar(app.state.db, account["id"])) + karten
            daten["favoriten"] = [r[0] for r in app.state.db.execute(
                "SELECT wert FROM classroom_favoriten WHERE lehrer=?", (account["id"],))]
        if kapitel := request.query_params.get("kapitel"):
            daten["kapitel"] = kapitel[:MAX_TITEL]
        if kopie and any(_wert(p) not in werte for p in kopie["positionen"]):
            return HTMLResponse(_cr_page("Kopie nicht verfügbar",
                "<p>Einige Übungen sind nicht mehr verfügbar. Bitte stelle einen neuen Auftrag zusammen.</p>"
                "<a href='/classroom#katalog'>Zum Katalog</a>", request, app), status_code=409)
        from .lerngruppen import gruppen, gruppenfeld
        liste = gruppen(app.state.db, account["id"]) if app.state.settings.product == "classroom" else []
        vorauswahl = request.query_params.get("lerngruppe", "")
        if vorauswahl and vorauswahl not in {str(gid) for gid, _ in liste}:
            return HTMLResponse("Lerngruppe nicht verfügbar.", 404)
        if vorauswahl:
            daten["lerngruppe"] = vorauswahl
        if kopie:
            bindung = app.state.db.execute("SELECT gruppe FROM classroom_gruppenauftraege WHERE auftrag=?",
                                           (kopie["id"],)).fetchone()
            if bindung:
                quelle = app.state.db.execute("SELECT teilgruppe,portal,aufgabe,niveau FROM classroom_ausgaben WHERE auftrag=?",
                                              (kopie["id"],)).fetchone()
                if quelle:
                    datei = app.state.db.execute("SELECT 1 FROM classroom_dateiaufgaben WHERE auftrag=?",
                                                 (kopie["id"],)).fetchone()
                    daten["vorlage"] = {"datei": bool(datei), "niveau": quelle[3], "portal": quelle[1], "aufgabe": quelle[2], "teilgruppe": quelle[0],
                        "ziel": [str(r[0]) for r in app.state.db.execute(
                            "SELECT mitglied FROM classroom_zielgruppe WHERE auftrag=?", (kopie["id"],))]}
            gruppe, titel = _gruppe(kopie["titel"])
            daten["kopie"] = {"lerngruppe": str(bindung[0]) if bindung else "", "gruppe": gruppe, "titel": ("Kopie – " + titel)[:MAX_TITEL - (len(gruppe) + 3 if gruppe else 0)], "modus": kopie["modus"],
                              "liste": [{"wert": _wert(p), "titel": p["titel"]} for p in kopie["positionen"]]}
        start = "katalog" if request.query_params else "auftraege"
        # kompakte Umschaltung statt dominanter Tab-Leiste; Aufträge siehe Anker #auftraege
        # Filter nur in der Seitenleiste rechts, dazu das eingeklappte Neu-Auftrag-Panel
        body = (seitenwechsel(auftrag_count=len(auftraege), katalog=True,
                             views=app.state.settings.product == "classroom")
                + _meine_auftraege_html(auftraege, app.state.db, account["id"],
                    globale_suche + startkarten(app.state.db, account["id"]) if app.state.settings.product == "classroom" else "")
                + f"<section id='katalog' data-start='{start}' data-katalog='{html.escape(json.dumps(daten))}'><h1>Übungskatalog</h1>"
                + """<div class="werkzeuge"><select id="sammlung" aria-label="Übungsauswahl">
                  <option value="">Alle Übungen</option><option value="favoriten">Meine Favoriten</option>
                  <option value="zuletzt">Zuletzt verwendet</option></select>
                  <button id="kompakt" aria-pressed="false">Listenansicht</button>
                  <small id="favoriten-hinweis">Favoriten für den schnellen Zugriff.</small></div>
                  <dialog id="vorschau" aria-label="Übung ausprobieren"><form method="dialog">
                    <button>← Zum Katalog</button></form></dialog>
                  <p id="keine-karten" hidden>Keine passenden Übungen. Prüfe auch die Filter.</p>"""
                + "<a class='korb-link' href='#auswahl'>Zum Auftrag</a>"
                + "<div class='katalog-layout'><div class='karten-spalte'>" + karten + "</div>"
                + f"<aside class='seitenleiste'>{filter_html}" + _neu_auftrag_form(account['id'], gruppenfeld(liste, vorauswahl, app.state.db))
                + f"</aside></div></section><script src='/classroom-katalog.js?v={_v}' defer></script>")
    else:
        # auch öffentlich zweispaltig: Karten links, Filter nur in der Seitenleiste rechts
        body = ('<h1>Übungskatalog</h1>'
                + "<div class='katalog-layout'><div class='karten-spalte'>" + karten + "</div>"
                + f"<aside class='seitenleiste'>{filter_html}</aside></div>")
    body += f"<script src='/classroom-filter.js?v={_v}' defer></script>"
    return HTMLResponse(_cr_page("Katalog", body, request, app), headers={"Cache-Control": "private, no-store" if eingeloggt else "no-cache"})
