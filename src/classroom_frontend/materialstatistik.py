"""Statistik der Material-Zugangscodes (Klassen- und Einzelcodes) je Lerngruppe.

Materialcodes gehören keiner Lehrkraft. Sichtbar sind sie nur mit Veröffentlichungsrecht
für die Klasse; einer Lerngruppe werden sie über denselben Namen und das zugeordnete
Material zugerechnet.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from html import escape as e
import json

from classroom_core.catalog import classroom_reader
from classroom_core.catalog.release import ReleaseError
from classroom_core.stats import (SCHULZEIT, err_codes, load_manifest, lokalzeit, manifest_index, num,
                                  runden_fehler, runden_zahlen)
from classroom_core.view_learning import group_matches
from classroom_core.view_store import permitted


def gleicher_name(a, b):
    return group_matches(a, b) and group_matches(b, a)


def codegruppen(db, owner):
    """[(klasse, lerngruppe)] aller aktiven Codes, deren Statistik die Lehrkraft sehen darf."""
    rows = db.execute("SELECT DISTINCT klasse,lerngruppe FROM codes WHERE revoked=0 ORDER BY klasse,lerngruppe")
    return [(klasse, name) for klasse, name in rows.fetchall()
            if name.strip() and permitted(db, owner, "material", klasse, "publish")]


def _codes(db, klasse, name):
    rows = db.execute("SELECT id,label,kind,lerngruppe FROM codes WHERE revoked=0 AND klasse=? ORDER BY id",
                      (klasse,)).fetchall()
    return [(cid, label, kind) for cid, label, kind, lerngruppe in rows if gleicher_name(lerngruppe, name)]


def kurzinfo(db, klasse, name):
    codes = _codes(db, klasse, name)
    ids = [cid for cid, _, _ in codes]
    anmeldungen = db.execute(f"SELECT count(*) FROM events WHERE type='session' AND code_id IN ({','.join('?' * len(ids))})",
                             ids).fetchone()[0]
    art = "Klassencode" if all(kind == "klasse" for _, _, kind in codes) else f"{len(codes)} Codes"
    return f"{klasse} · {art} · {anmeldungen} Anmeldungen"


def _tag(ts):
    try:
        return lokalzeit(ts, "%d.%m.%Y")
    except (OverflowError, OSError, ValueError):
        return "–"


def _auswerten(db, codes, index):
    woche = (datetime.now(SCHULZEIT) - timedelta(days=7)).timestamp()
    gesamt, uebungen, personen, fehler = Counter(), {}, {}, Counter()
    rows_by_code = defaultdict(list)
    if codes:
        placeholders = ",".join("?" for _ in codes)
        rows = db.execute(
            f"SELECT code_id,type,ts,set_id,stunde,data FROM events WHERE code_id IN ({placeholders})"
            " AND type IN ('session','task','round')",
            [cid for cid, _, _ in codes])
        for cid, art, ts, set_id, stunde, text in rows:
            rows_by_code[cid].append((art, ts, set_id, stunde, text))
    for cid, label, kind in codes:
        person = personen[cid] = Counter(zuletzt=0)
        for art, ts, set_id, stunde, text in rows_by_code.get(cid, ()):
            person["zuletzt"] = max(person["zuletzt"], ts)
            if art == "session":
                person["anmeldungen"] += 1
                gesamt["anmeldungen"] += 1
                gesamt["woche"] += ts >= woche
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            werte = Counter()
            if art == "task":
                richtig = data.get("ok") is True or data.get("ok") == 1
                werte["aufgaben"] = 1
                werte["falsch" if not richtig else "mit" if num(data.get("hint"), cap=1000) else "ohne"] = 1
                fehler.update(err_codes(data))
            else:
                zahlen = runden_zahlen(data)
                if not zahlen:
                    continue
                werte["runden"] = 1
                # Nur Runden der Materialansicht haben keine eigenen Aufgaben-Events.
                if data.get("ansicht"):
                    ohne, mit, anzahl = zahlen
                    werte.update(aufgaben=anzahl, ohne=ohne, mit=mit, falsch=anzahl - ohne - mit)
                    fehler.update(runden_fehler(data))
            gesamt.update(werte)
            person.update(werte)
            if set_id:
                meta = index.get((stunde or "", set_id), {})
                schluessel = meta.get("stunde", stunde or ""), set_id
                zeile = uebungen.setdefault(schluessel, {"titel": meta.get("titel", set_id),
                                                         "stunde": meta.get("stundentitel", ""), "werte": Counter()})
                zeile["werte"].update(werte)
    return gesamt, uebungen, personen, fehler


def _tabelle(kopf, zeilen):
    return ('<div class="tablewrap"><table class="liste"><thead><tr>' + "".join(f"<th>{k}</th>" for k in kopf)
            + "</tr></thead><tbody>" + "".join(zeilen) + "</tbody></table></div>")


def _zellen(w):
    quote = f'{w["ohne"] / w["aufgaben"]:.0%}' if w["aufgaben"] >= 3 else "–"
    return (f'<td>{w["runden"]}</td><td>{w["aufgaben"]}</td><td>{w["ohne"]} ({quote})</td>'
            f'<td>{w["mit"]}</td><td>{w["falsch"]}</td>')


def abschnitt(db, settings, owner, name, klassen):
    """HTML für die zugeordneten Materialklassen mit Codes dieses Gruppennamens; sonst leer."""
    teile = []
    for klasse, lerngruppe in codegruppen(db, owner):
        if klasse not in klassen or not gleicher_name(lerngruppe, name):
            continue
        codes = _codes(db, klasse, name)
        try:
            index = manifest_index(load_manifest(classroom_reader(settings, required=True), klasse))
        except (ReleaseError, OSError):
            index = {}
        gesamt, uebungen, personen, fehler = _auswerten(db, codes, index)
        gemeinsam = any(kind == "klasse" for _, _, kind in codes)
        teile.append(f'<h3>{e(klasse)} · {e(lerngruppe)}</h3>'
                     f'<p><strong>{gesamt["anmeldungen"]}</strong> Anmeldungen ({gesamt["woche"]} in 7 Tagen) · '
                     f'<strong>{gesamt["runden"]}</strong> Runden · <strong>{gesamt["aufgaben"]}</strong> Aufgaben · '
                     f'{gesamt["ohne"]} ohne Hilfe, {gesamt["mit"]} mit Hilfe, {gesamt["falsch"]} falsch</p>')
        if gemeinsam:
            teile.append('<p>Beim Klassencode teilen sich alle einen Zugang. Die Zahlen gelten für die ganze '
                         'Gruppe, einzelne Personen sind nicht unterscheidbar.</p>')
        if fehler:
            teile.append("<p>Häufige Fehler · "
                         + ", ".join(f"{e(typ)} ({n})" for typ, n in fehler.most_common(8)) + "</p>")
        kopf = ["Runden", "Aufgaben", "Ohne Hilfe", "Mit Hilfe", "Falsch"]
        if uebungen:
            teile.append(_tabelle(["Übung", "Stunde", *kopf], [
                f'<tr><th>{e(z["titel"])}</th><td>{e(z["stunde"]) or "–"}</td>{_zellen(z["werte"])}</tr>'
                for z in sorted(uebungen.values(), key=lambda z: (z["stunde"], z["titel"]))]))
        else:
            teile.append("<p>Noch keine Übungsergebnisse.</p>")
        if len(codes) > 1:
            teile.append("<h4>Je Code</h4>" + _tabelle(["Code", "Anmeldungen", "Zuletzt", *kopf], [
                f'<tr><th>{e(label)}</th><td>{personen[cid]["anmeldungen"]}</td>'
                f'<td>{_tag(personen[cid]["zuletzt"]) if personen[cid]["zuletzt"] else "–"}</td>'
                f'{_zellen(personen[cid])}</tr>' for cid, label, _ in codes]))
    if not teile:
        return ""
    return ('<h2 id="material">Materialstatistik</h2><p>Ergebnisse der Materialcodes mit diesem Gruppennamen. '
            'Sie sind unabhängig von den Teilnehmern unten.</p>' + "".join(teile))
