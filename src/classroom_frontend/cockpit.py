"""Gemeinsame Projektion für Lehrkraft, persönliche Startseite und Vorschau."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from html import escape as e
import json

from classroom_core.catalog.release import ReleaseError
from classroom_core.gruppen import ZUGEWIESEN
from classroom_core.view_store import get_view, permitted, public_view

from .erweiterungspunkte import arten, menueziel
from .h5p_aktivitaeten import aktivitaeten
from .dateiabgabe import anzeige


def inhalte(db, gid, owner):
    result = {}
    for vid, in db.execute("SELECT ansicht FROM classroom_gruppenansichten WHERE gruppe=?", (gid,)):
        v = get_view(db, vid, owner_id=owner)
        if v and v.kind in arten() and permitted(db, owner, v.kind, v.scope, "read"):
            result[vid] = v
    return result


def oeffentlich(db, v):
    if not v or not v.published or not v.public_id or public_view(db, v.kind, v.public_id) != v:
        return ""
    art = "kurs" if v.kind == "course" else "ansicht"
    return f'<a href="/classroom/{art}/{v.public_id}">{e(v.name)}</a>'


def h5p(db, settings, gid, views, mid=None):
    daten = defaultdict(list)
    for v in views.values():
        if v.kind != "course":
            continue
        try:
            slug, aktiv = aktivitaeten(settings, v)
        except ReleaseError:
            continue
        for person, ident, paket, geloest, fertig, score, maximum, versuche, zeit in db.execute("""
            SELECT p.mitglied,s.aktivitaet,s.paket,s.geloest,s.abgeschlossen,s.punkte,s.maximum,
                   s.versuche,s.aktualisiert FROM classroom_h5p_quellen q
            JOIN classroom_h5p_personen p ON p.quelle=q.id
            JOIN classroom_h5p_stand s ON s.quelle=q.id AND s.person=p.person
            WHERE q.gruppe=? AND q.ansicht=? AND q.kurs=? AND (? IS NULL OR p.mitglied=?)
            ORDER BY s.aktualisiert DESC""", (gid, v.id, slug, mid, mid)):
            if (ident, paket) in aktiv:
                kap, titel = aktiv[ident, paket]
                punkte = "–" if score is None else f"{score:g}" + (f" / {maximum:g}" if maximum is not None else "")
                daten[person].append((v.name, kap, titel, geloest, fertig, punkte, versuche, zeit))
    return daten


def aufgaben(db, gid, mid=None):
    """Einschließlich noch nicht begonnener Zuweisungen. Keine Verknüpfung freier Kürzel."""
    result = defaultdict(list)
    rows = db.execute("""SELECT m.id,a.id,a.titel,a.expires,a.positionen,x.portal,x.faellig,x.aufgabe,
        b.antwort,b.rueckmeldung,b.erstellt,b.version,p.id,d.auftrag,f.name,length(f.inhalt),g.sitzung FROM classroom_mitglieder m
        JOIN classroom_gruppenauftraege g ON g.gruppe=m.gruppe
        JOIN classroom_auftraege a ON a.id=g.auftrag
        LEFT JOIN classroom_ausgaben x ON x.auftrag=g.auftrag
        LEFT JOIN classroom_abgaben b ON b.auftrag=g.auftrag AND b.mitglied=m.id
        LEFT JOIN classroom_dateiaufgaben d ON d.auftrag=g.auftrag
        LEFT JOIN classroom_dateien f ON f.auftrag=g.auftrag AND f.mitglied=m.id
        LEFT JOIN classroom_pseudonyme p ON p.auftrag_id=a.id AND p.quelle='gruppe' AND p.pseudonym=m.kuerzel
        WHERE m.gruppe=? AND (? IS NULL OR m.id=?) AND """ + ZUGEWIESEN +
        " ORDER BY nullif(x.faellig,'') IS NULL,x.faellig,a.id DESC", (gid, mid, mid))
    staende = defaultdict(dict)
    for pid, pos, status, zahlen, zeit in db.execute("""SELECT f.pseudonym_id,f.pos,f.status,f.zaehler,f.updated
        FROM classroom_fortschritt f JOIN classroom_pseudonyme p ON p.id=f.pseudonym_id
        JOIN classroom_gruppenauftraege g ON g.auftrag=p.auftrag_id
        JOIN classroom_mitglieder m ON m.gruppe=g.gruppe AND m.kuerzel=p.pseudonym
        WHERE p.quelle='gruppe' AND g.gruppe=? AND (? IS NULL OR m.id=?)""", (gid, mid, mid)):
        staende[pid][pos] = (status, json.loads(zahlen), zeit[:10])
    for person, aid, titel, ende, pos, portal, frist, text, antwort, feedback, zeit, version, pid, datei, name, size, nonce in rows:
        details = []
        fertig = 0
        for i, eintrag in enumerate(json.loads(pos)):
            status, z, stand = staende[pid].get(i, ("offen", {}, ""))
            fertig += status == "erledigt"
            details.append((eintrag["titel"], status, z, stand))
        result[person].append(dict(id=aid, titel=titel, ende=ende, portal=portal, frist=frist, text=text,
                                   datei=bool(datei), dateiname=name, bytes=size, nonce=nonce,
                                   antwort=antwort, feedback=feedback, zeit=zeit, version=version or 0,
                                   fertig=fertig, details=details, offen=ende >= date.today().isoformat() and (fertig < len(details) or bool(text and not zeit))))
    return result


def frist(a):
    if not a["frist"]:
        return ""
    flag = " · überfällig" if a["offen"] and a["frist"] < date.today().isoformat() else ""
    return " · bis " + ".".join(reversed(a["frist"].split("-"))) + flag


STAND = {"offen": "offen", "in_arbeit": "angefangen", "erledigt": "fertig"}


def fortschritt(a):
    return f'{a["fertig"]} / {len(a["details"])} fertig' + frist(a)


def profil(daten, kurse):
    teile = []
    for a in daten:
        teile.append(f'<h3>{e(a["titel"])}</h3><p>{fortschritt(a)}</p><ul>')
        for titel, status, z, tag in a["details"]:
            werte = " · ".join(f"{label} {z[key]}" for key, label in
                [("selbst", "selbstständig"), ("geloest", "gelöst"), ("falsch", "falsch")] if key in z)
            teile.append(f'<li>{e(titel)} · {e(STAND.get(status, status))} {e(tag)} {e(werte)}</li>')
        teile.append("</ul>")
        if a["text"]:
            teile.append(f'<p>Abgabe · {e(a["zeit"] or "offen")}</p>')
        if a["feedback"]:
            teile.append(f'<p>Rückmeldung · {e(a["feedback"])}</p>')
    if kurse:
        teile.append('<h3>H5P · importierte Ergebnisse</h3>')
    for kurs, kap, titel, geloest, fertig, punkte, versuche, zeit in kurse:
        teile.append(f'<p>{e(kurs)} · {e(kap)} · {e(titel)}<br>{punkte} Punkte · {versuche} Versuche · '
                     f'{"gelöst" if geloest else "nicht gelöst"} · {"abgeschlossen" if fertig else "offen"} · {zeit[:10]}</p>')
    return "".join(teile) or "<p>Noch keine Ergebnisse.</p>"


def wochen(db, gid):
    """Aggregierte Übungsrunden der aktuellen und fünf vorherigen Kalenderwochen."""
    heute = date.today()
    seit = heute - timedelta(days=heute.weekday() + 35)
    wochen = defaultdict(lambda: defaultdict(Counter))
    fehler = defaultdict(Counter)
    for mid, zeit, jsontext in db.execute("""SELECT m.id,r.erstellt,r.daten FROM classroom_runden r
            JOIN classroom_pseudonyme p ON p.id=r.pseudonym_id
            JOIN classroom_gruppenauftraege g ON p.auftrag_id=g.auftrag
            JOIN classroom_mitglieder m ON m.gruppe=g.gruppe AND m.kuerzel=p.pseudonym
            WHERE g.gruppe=? AND p.quelle='gruppe' AND r.erstellt>=? AND """ + ZUGEWIESEN,
            (gid, seit.isoformat())):
        tag = date.fromisoformat(zeit[:10])
        werte = json.loads(jsontext)
        zaehler = wochen[mid][tag - timedelta(days=tag.weekday())]
        for key in ("selbst", "geloest", "falsch"):
            zaehler[key] += werte[key]
        fehler[mid].update(werte.get("fehler", {}))
    html = {}
    for mid, daten in wochen.items():
        zeilen = []
        for montag, z in sorted(daten.items()):
            zeilen.append(f'<tr><th>ab {montag:%d.%m.}</th><td>{z["selbst"]}</td>'
                          f'<td>{z["geloest"]-z["selbst"]}</td><td>{z["falsch"]}</td></tr>')
        codes = ", ".join(f"{e(typ)} ({n})" for typ, n in fehler[mid].most_common(3))
        html[mid] = ('<h3>Letzte sechs Wochen · erfasste Übungsrunden</h3><div class="tablewrap">'
                     '<table class="liste"><thead><tr><th>Woche</th><th>Ohne Hilfe</th><th>Mit Hilfe</th>'
                     '<th>Falsch</th></tr></thead><tbody>' + "".join(zeilen) + '</tbody></table></div>'
                     + (f"<p>Häufige Fehler · {codes}</p>" if codes else ""))
    return html


def cockpit(db, settings, gid, owner, personen):
    from .stunden import uebersicht
    basis = f"/classroom/gruppen/{gid}"
    views = inhalte(db, gid, owner)
    daten, kurse = aufgaben(db, gid), h5p(db, settings, gid, views)
    verlauf = wochen(db, gid)
    zeilen, abgaben, profile = [], [], []
    offen = 0
    for mid, alias, *_ in personen:
        liste, h = daten[mid], kurse[mid]
        name = e(alias)
        anzahl = sum(bool(a["offen"]) for a in liste)
        offen += anzahl
        texte = [a for a in liste if a["text"]]
        zeilen.append(f'<tr><th><a href="#profil-{mid}">{name}</a></th><td>{len(liste)-anzahl} / {len(liste)}</td>'
                      f'<td>{sum(k[3] for k in h)} / {len(h) if h else "–"}</td>'
                      f'<td>{sum(bool(a["zeit"]) for a in texte)} / {len(texte)}</td>'
                      f'<td><a href="{basis}/vorschau/{mid}">Vorschau</a></td></tr>')
        profile.append(f'<details id="profil-{mid}" class="profil"><summary>{name} · {anzahl} offen</summary>'
                       + verlauf.get(mid, "") + profil(liste, h) + '</details>')
        for a in texte:
            if not a["zeit"]:
                continue
            aid = a["id"]
            inhalt = anzeige(a, f"{basis}/datei/{aid}/{mid}")
            abgaben.append(f"""<details class="profil"><summary>{name} · {e(a['titel'])} ·
              {"Beantwortet" if a['feedback'] else "Rückmeldung offen"} · {e(a['zeit'][:10])}</summary>
              <p>{e(a['text'])}</p>{inhalt}
              <form class="view-form" method="post" action="{basis}/feedback">
              <input type="hidden" name="auftrag" value="{aid}"><input type="hidden" name="mitglied" value="{mid}">
              <input type="hidden" name="version" value="{a['version']}">
              <label>Persönliche Rückmeldung<textarea required maxlength="2000" name="text">{e(a['feedback'])}</textarea></label>
              <button>Rückmeldung senden</button></form></details>""")
    letzte = "".join(f'<p><a href="/classroom/auftraege/{aid}">{e(titel)}</a> · '
                     f'{e(niveau or "Übung")} · {e(faellig or "ohne Abgabefrist")}</p>'
                     for aid, titel, niveau, faellig in db.execute("""SELECT a.id,a.titel,x.niveau,x.faellig
                         FROM classroom_auftraege a JOIN classroom_gruppenauftraege b ON b.auftrag=a.id
                         LEFT JOIN classroom_ausgaben x ON x.auftrag=a.id
                         WHERE b.gruppe=? ORDER BY a.created DESC,a.id DESC LIMIT 3""", (gid,)))
    from classroom_core.classroom_basis import asset_version
    spiel = f'<a href="{e(ziel)}">Live-Spiel</a>' if (ziel := menueziel("spiele")) else ""
    neu = f"/classroom?neu=1&amp;lerngruppe={gid}#katalog"
    zahlen = f"""<div class="zahlen"><a href="#stand"><strong>{offen}</strong>Offene Zuweisungen</a>
      <a href="#abgaben"><strong>{len(abgaben)}</strong>Abgaben</a>
      <a href="#inhalte"><strong>{len(views)}</strong>Material &amp; Kurse</a></div>"""
    aktuell = ('<h2>Zuletzt vergeben</h2>' + letzte) if letzte else ""
    eingang = f"""<details class="profil" id="abgaben"><summary>Abgaben &amp; Feedback ({len(abgaben)})</summary>
      {''.join(abgaben) or '<p>Noch keine Abgaben.</p>'}</details>"""
    stand = f"""<details class="profil" id="stand" open><summary>Gemeinsamer Lernstand</summary>
      <p>Erledigte Aufträge inklusive Abgaben · gelöste H5P-Aktivitäten unter den importierten Ständen.
      Übungsstatus kann selbst gesetzt werden.</p>
      <div class="tablewrap"><table class="liste"><thead><tr><th>Kürzel</th><th>Aufträge</th>
      <th>H5P</th><th>Abgaben</th><th>Schülersicht</th></tr></thead><tbody>{''.join(zeilen)}</tbody></table></div>
      {''.join(profile)}</details>"""
    if not personen:
        zahlen = eingang = stand = ""
    return f"""<script src="/classroom-ansichten.js?v={asset_version()}" defer></script>
      <section class="cockpit"><nav class="werkzeuge">
      <a class="knopf" href="{neu}">Neuer Gruppenauftrag</a>
      <a href="{basis}/stunden/0">Stunde planen</a>
      {spiel}<a href="/classroom/mein">Schülerstart</a></nav>
      {zahlen}{aktuell}{eingang}
      {uebersicht(db, gid, owner)}
      {stand}</section>"""


def suche(db, owner, begriff, views):
    """Ergänzt die normale Katalogsuche um eigene Unterrichtsinhalte."""
    q = begriff.strip().casefold()
    if not q:
        return ""
    treffer = []
    for v in views:
        if q in (v.name + " " + v.scope).casefold():
            art = "kurse" if v.kind == "course" else "ansichten"
            treffer.append((f"/classroom/{art}/{v.id}", "Kurs" if v.kind == "course" else "Material", v.name))
    for aid, titel in db.execute("SELECT id,titel FROM classroom_auftraege WHERE lehrer_id=?", (owner,)):
        if q in titel.casefold():
            treffer.append((f"/classroom/auftraege/{aid}", "Auftrag", titel))
    for gid, name in db.execute("SELECT id,name FROM classroom_gruppen WHERE lehrer_id=?", (owner,)):
        if q in name.casefold():
            treffer.append((f"/classroom/gruppen/{gid}", "Gruppe", name))
    for gid, sid, titel, name in db.execute("""SELECT g.id,s.id,s.titel,g.name FROM classroom_stunden s
            JOIN classroom_gruppen g ON g.id=s.gruppe WHERE g.lehrer_id=?""", (owner,)):
        if q in (titel + " " + name).casefold():
            treffer.append((f"/classroom/gruppen/{gid}/stunden/{sid}", "Stunde · " + name, titel))
    return ('<section><h2>Mein Unterricht</h2>' +
            ("".join(f'<p><a href="{url}">{e(titel)}</a> · {e(art)}</p>' for url, art, titel in treffer)
             or '<p>Keine passenden eigenen Inhalte.</p>') + '</section>')
