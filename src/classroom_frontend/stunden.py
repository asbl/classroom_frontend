"""Planung und Weitergabe von Stunden ohne Übertragung von Teilnehmerdaten."""
from datetime import date
from html import escape as e
import secrets
import time

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .classroom_konten import _cr_page, _cr_require
from .cockpit import inhalte, oeffentlich
from .erweiterungspunkte import menueziel
from .schuelerportal import HEADERS, seite


def _phasen(db, sid):
    return db.execute("""SELECT titel,minuten,art,ansicht,auftrag FROM classroom_phasen
                         WHERE stunde=? ORDER BY pos""", (sid,)).fetchall()


def _ablauf(db, sid, views, *, liste=None, gast=False):
    items = []
    minuten = 0
    for titel, dauer, art, vid, aid in _phasen(db, sid):
        link = ""
        if art == "Ansicht":
            link = oeffentlich(db, views.get(vid))
            if not link and not gast and liste is None and vid in views:
                v = views[vid]
                pfad = "kurse" if v.kind == "course" else "ansichten"
                link = f'<a href="/classroom/{pfad}/{vid}">{e(v.name)} · privat</a>'
        elif art == "Auftrag":
            if liste is not None:
                if not any(a["id"] == aid for a in liste):
                    continue
                link = f'<a href="#a{aid}">Zum Auftrag</a>'
            elif not gast and aid:
                link = f'<a href="/classroom/auftraege/{aid}">Live-Matrix</a>'
        elif art == "Spiel":
            link = f'<a href="{e(ziel)}">Live-Spiele</a>' if (ziel := menueziel("spiele")) else ""
        minuten += dauer
        items.append(f'<li><b>{dauer} min</b> · {e(titel)} {link}</li>')
    return f'<p>{minuten} Minuten</p><ol class="phasen">{"".join(items)}</ol>'


def tagesplan(db, gid, views, liste):
    return "".join(f'<article class="profil"><h2>Heute · {e(titel)}</h2>'
                   + _ablauf(db, sid, views, liste=liste) + '</article>' for sid, titel in db.execute(
                       "SELECT id,titel FROM classroom_stunden WHERE gruppe=? AND tag=? AND status='Aktiv'",
                       (gid, date.today().isoformat())))


def uebersicht(db, gid, owner):
    heute = date.today().isoformat()
    links, archiv, checks = [], [], []
    for sid, titel, tag, status, revision in db.execute("""SELECT id,titel,tag,status,revision FROM classroom_stunden
            WHERE gruppe=? ORDER BY tag=? DESC,tag>=? DESC,abs(julianday(tag)-julianday(?)),id DESC""",
            (gid, heute, heute, heute)):
        checks.append(f'<label><input type="checkbox" name="stunden" value="{sid}-{revision}"> '
                      f'{tag} · {e(titel)} ({status})</label>')
        ziel = archiv if status == "Archiv" else links
        ziel.append(f'<a class="startlink" href="/classroom/gruppen/{gid}/stunden/{sid}">'
                    f'<strong>{e(titel)}</strong><small>{"Heute" if tag == heute else tag} · {status}</small></a>')
    optionen = "".join(f'<option value="{ident}">{e(label)}</option>' for ident, label in db.execute(
        """SELECT id,name FROM classroom_gruppen WHERE lehrer_id=? AND id!=?
           AND id NOT IN (SELECT gruppe FROM classroom_archiv) ORDER BY name""", (owner, gid)))
    kopie = (f'<label>Zielgruppe<select name="ziel">{optionen}</select></label>'
             '<p>Beim Schuljahreswechsel bleiben Datumsangaben zunächst erhalten. '
             'Fehlende Inhalte und Aufträge werden zu Textphasen. Die Kopien sind Entwürfe.</p>'
             '<button name="aktion" value="kopie">In andere Gruppe kopieren</button>' if optionen else "")
    auswahl = (f'<details class="profil"><summary>Mehrere Stunden verwalten</summary>'
               f'<form class="view-form" method="post" action="/classroom/gruppen/{gid}/auswahl">'
               + "".join(checks) + '<button name="aktion" value="Archiv">Archivieren</button>'
               '<button name="aktion" value="Entwurf">Als Entwurf wiederherstellen</button>' + kopie
               + '</form></details>') if checks else ""
    return (f'<h2>Stundenplan</h2><a href="/classroom/gruppen/{gid}/woche">Wochenplan drucken</a>{auswahl}<div class="startkarten">' + ("".join(links) or '<p>Noch keine Stunde geplant.</p>')
            + '</div>' + ('<details><summary>Archiv</summary>' + "".join(archiv) + '</details>' if archiv else ""))


def _quellen(db, gid, views):
    auswahl = {"Text": "Arbeitsphase", "Spiel": "Live-Spiel"}
    for vid, v in views.items():
        art = "Kurs" if v.kind == "course" else "Material"
        auswahl[f"Ansicht-{vid}"] = f"{art} · {v.name}" + ("" if oeffentlich(db, v) else " (privat)")
    for aid, titel, portal in db.execute("""SELECT a.id,a.titel,x.portal FROM classroom_gruppenauftraege g
            JOIN classroom_auftraege a ON a.id=g.auftrag LEFT JOIN classroom_ausgaben x ON x.auftrag=g.auftrag
            WHERE g.gruppe=? AND a.expires>=? ORDER BY a.id DESC""", (gid, date.today().isoformat())):
        auswahl[f"Auftrag-{aid}"] = "Auftrag · " + titel + ("" if portal else " (nur mit Code)")
    return auswahl


def _formular(db, gruppe, sid, row, views, base):
    gid, name, owner = gruppe
    titel, tag, notiz, status, revision, gast, bis = row
    phasen = _phasen(db, sid)
    auswahl = _quellen(db, gid, views)
    teile = [f'<a href="/classroom/gruppen/{gid}">← {e(name)}</a><h1>{e(titel) or "Neue Stunde"}</h1>']
    rev = f'<input type="hidden" name="revision" value="{revision}">'
    if sid:
        teile.append(f'<section class="druckplan"><h2>{tag} · {e(titel)} · {status}</h2>'
                     + _ablauf(db, sid, views) + '</section>')
        teile.append(f'<form method="post" class="werkzeuge">{rev}')
        if status != "Archiv":
            teile.append('<button name="aktion" value="Entwurf">Zurückziehen</button>' if status == "Aktiv" else
                         '<button name="aktion" value="Aktiv">Für den Unterrichtstag freigeben</button>')
            teile.append('<button name="aktion" value="Archiv">Archivieren</button>')
        else:
            teile.append('<button name="aktion" value="Entwurf">Wiederherstellen</button>')
        teile.append('</form><p>Freigegebene Stunden erscheinen am gewählten Datum im Schülerbereich. '
                     'Aufträge und Material behalten ihre eigenen Zugangsregeln. Drucken über das Browsermenü.</p>')
        teile.append(f'<details class="profil"><summary>Als Vorlage verwenden</summary><form method="post" class="view-form">{rev}'
                     '<label>Zielgruppe<select name="ziel">')
        for ident, label in db.execute("""SELECT id,name FROM classroom_gruppen WHERE lehrer_id=?
                AND id NOT IN (SELECT gruppe FROM classroom_archiv) ORDER BY name""", (owner,)):
            teile.append(f'<option value="{ident}" {"selected" if ident == gid else ""}>{e(label)}</option>')
        teile.append(f'</select></label><label>Datum<input name="tag" type="date" required value="{date.today()}"></label>'
                     '<p>Die Kopie ist ein Entwurf. In anderen Gruppen werden Aufträge und nicht zugeordnete Inhalte '
                     'zu Textphasen. Bitte passende Inhalte auswählen.</p><button name="aktion" value="kopie">'
                     'Stunde kopieren</button></form></details>')
        if status == "Aktiv":
            teile.append(f'<details class="profil"><summary>Vertretung</summary><form method="post">{rev}'
                         '<p>Der Link zeigt 24 Stunden lang Phasentitel, Zeiten und öffentliche Links. '
                         'Keine Kürzel oder vertraulichen Angaben in die Titel schreiben.</p>')
            if gast and bis > time.time():
                teile.append(f'<input readonly aria-label="Vertretungslink" value="{e(base)}/classroom/vertretung/{gast}">'
                             '<button name="aktion" value="widerruf">Link sperren</button>')
            else:
                teile.append('<button name="aktion" value="gast">Vertretungslink erzeugen</button>')
            teile.append('</form></details>')
    teile.append(f"""<h2>Plan bearbeiten</h2><form method="post" class="view-form">{rev}
        <label>Titel<input name="titel" required maxlength="100" value="{e(titel)}"></label>
        <label>Unterrichtstag<input type="date" name="tag" required value="{tag}"></label>
        <p>Phasentitel sind für die Gruppe sichtbar. Unbenutzte Zeilen leer lassen. Bei einer Teilgruppe
        werden Auftragsphasen nur den zugewiesenen Personen angezeigt.</p>""")
    for pos in range(8):
        text, dauer, art, vid, aid = phasen[pos] if pos < len(phasen) else ("", "", "Text", None, None)
        key = art + ("-" + str(vid or aid) if art in ("Auftrag", "Ansicht") else "")
        options = "".join(f'<option value="{k}" {"selected" if k == key else ""}>{e(v)}</option>'
                          for k, v in auswahl.items())
        if key not in auswahl:
            options = '<option selected disabled value="">Quelle entfallen · neu wählen</option>' + options
        teile.append(f"""<fieldset class="phase"><legend>Phase {pos+1}</legend>
          <label>Aktivität<input name="p{pos}" maxlength="160" value="{e(text)}"></label>
          <label>Minuten<input name="m{pos}" type="number" min="1" max="240" value="{dauer}"></label>
          <label>Inhalt<select required name="q{pos}">{options}</select></label></fieldset>""")
    teile.append(f'<label>Private Notizen und Lösungen<textarea name="notiz" maxlength="4000">{e(notiz)}</textarea></label>'
                 '<button name="aktion" value="speichern">Als Entwurf speichern</button></form>')
    return "".join(teile)


def _schreiben(db, gruppe, sid, row, views, form):
    gid, _, owner = gruppe
    aktion = form.get("aktion")
    if str(row[4]) != form.get("revision") or (not sid and aktion != "speichern"):
        raise ValueError
    if aktion in ("Aktiv", "gast") and db.execute(
            "SELECT 1 FROM classroom_archiv WHERE gruppe=?", (gid,)).fetchone():
        raise ValueError
    if aktion in ("Aktiv", "Entwurf", "Archiv"):
        db.execute("UPDATE classroom_stunden SET status=?,revision=revision+1,gast=NULL,bis=NULL WHERE id=?",
                   (aktion, sid))
    elif aktion in ("gast", "widerruf") and row[3] == "Aktiv":
        db.execute("UPDATE classroom_stunden SET gast=?,bis=?,revision=revision+1 WHERE id=?",
                   (secrets.token_urlsafe(24) if aktion == "gast" else None, int(time.time()) + 86400, sid))
    elif aktion in ("speichern", "kopie"):
        tag = date.fromisoformat(str(form.get("tag"))).isoformat()
        if aktion == "kopie":
            ziel = db.execute("""SELECT id FROM classroom_gruppen WHERE id=? AND lehrer_id=?
                AND id NOT IN (SELECT gruppe FROM classroom_archiv)""", (str(form.get("ziel")), owner)).fetchone()
            if not ziel:
                raise ValueError
            titel, notiz = row[0], row[2]
            gid = ziel[0]
            quellen = _quellen(db, gid, inhalte(db, gid, owner))
            phasen = [(t, m, art, vid, aid) if f"{art}-{vid or aid}" in quellen or art == "Spiel"
                      else (t, m, "Text", None, None) for t, m, art, vid, aid in _phasen(db, sid)]
            sid = 0
        else:
            titel, notiz = str(form.get("titel", "")).strip(), str(form.get("notiz", "")).strip()
            phasen = []
            quellen = _quellen(db, gid, views)
            for i in range(8):
                t = str(form.get(f"p{i}", "")).strip()
                if not t:
                    continue
                key = str(form.get(f"q{i}"))
                m = int(str(form.get(f"m{i}")))
                if not 1 <= m <= 240 or len(t) > 160 or key not in quellen:
                    raise ValueError
                art, _, ident = key.partition("-")
                phasen.append((t, m, art, ident if art == "Ansicht" else None, ident if art == "Auftrag" else None))
        if not phasen or not 1 <= len(titel) <= 100 or len(notiz) > 4000:
            raise ValueError
        if sid:
            db.execute("""UPDATE classroom_stunden SET titel=?,tag=?,notiz=?,status='Entwurf',
                revision=revision+1,gast=NULL,bis=NULL WHERE id=?""", (titel, tag, notiz, sid))
            db.execute("DELETE FROM classroom_phasen WHERE stunde=?", (sid,))
        else:
            sid = db.execute("INSERT INTO classroom_stunden(gruppe,titel,tag,notiz) VALUES(?,?,?,?)",
                             (gid, titel, tag, notiz)).lastrowid
        for pos, phase in enumerate(phasen):
            db.execute("INSERT INTO classroom_phasen VALUES(?,?,?,?,?,?,?)", (sid, pos, *phase))
    else:
        raise ValueError
    return RedirectResponse(f"/classroom/gruppen/{gid}/stunden/{sid}", 303)


def registrieren(app):
    @app.get("/classroom/gruppen/{gid}/stunden/{sid}")
    @app.post("/classroom/gruppen/{gid}/stunden/{sid}")
    async def stunde(request: Request, gid: int, sid: int):
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        form = await request.form() if request.method == "POST" else None
        with db:
            gruppe = db.execute("SELECT id,name,lehrer_id FROM classroom_gruppen WHERE id=? AND lehrer_id=?",
                                (str(gid), owner)).fetchone()
            row = db.execute("""SELECT titel,tag,notiz,status,revision,gast,bis FROM classroom_stunden
                      WHERE id=? AND gruppe=?""", (str(sid), str(gid))).fetchone() if sid else (
                          "", date.today().isoformat(), "", "Entwurf", 0, None, None)
            if not gruppe or not row:
                return seite("Nicht verfügbar.", 404)
            views = inhalte(db, gid, owner)
            if form is not None:
                try:
                    return _schreiben(db, gruppe, sid, row, views, form)
                except ValueError:
                    return seite("Bitte Datum, Phasen und aktuellen Stand der Stunde prüfen.", 409)
            body = _formular(db, gruppe, sid, row, views, app.state.settings.base_url)
        return HTMLResponse(_cr_page("Stunde", body, request, app), headers=HEADERS)

    @app.get("/classroom/vertretung/{token}")
    async def vertretung(token: str):
        db = app.state.db
        row = db.execute("""SELECT s.id,s.gruppe,g.lehrer_id,s.titel,s.tag FROM classroom_stunden s
            JOIN classroom_gruppen g ON g.id=s.gruppe JOIN classroom_lehrer l ON l.id=g.lehrer_id
            WHERE s.gast=? AND s.bis>unixepoch() AND s.status='Aktiv' AND l.aktiv=1
            AND s.gruppe NOT IN (SELECT gruppe FROM classroom_archiv)""", (token,)).fetchone()
        if not row:
            return seite("Link nicht verfügbar.", 404)
        sid, gid, owner, titel, tag = row
        return seite(f'<h1>{e(titel)}</h1><p>{tag}</p>' + _ablauf(db, sid, inhalte(db, gid, owner), gast=True))

    @app.post("/classroom/favorit")
    async def favorit(request: Request):
        if denied := _cr_require(request, app):
            return denied
        form = await request.form()
        wert = str(form.get("wert", ""))
        if not 1 <= len(wert) <= 500 or form.get("aktiv") not in ("1", "0"):
            return seite("Ungültige Auswahl.", 400)
        db = app.state.db
        with db:
            db.execute("INSERT OR IGNORE INTO classroom_favoriten VALUES(?,?)" if form["aktiv"] == "1"
                       else "DELETE FROM classroom_favoriten WHERE lehrer=? AND wert=?",
                       (request.state.lehrer_id, wert))
        return HTMLResponse("", 204)

    @app.get("/classroom/gruppen/{gid}/woche")
    async def woche(request: Request, gid: int, tag: date | None = None):
        from datetime import timedelta
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        gruppe = db.execute("SELECT name FROM classroom_gruppen WHERE id=? AND lehrer_id=?",
                            (str(gid), owner)).fetchone()
        if not gruppe:
            return seite("Nicht verfügbar.", 404)
        tag = tag or date.today()
        if not 2 <= tag.year <= 9998:
            return seite("Datum prüfen.", 400)
        montag = tag - timedelta(days=tag.weekday())
        ende = montag + timedelta(days=6)
        views = inhalte(db, gid, owner)
        basis = f"/classroom/gruppen/{gid}"
        body = [f'<a href="{basis}">← Zur Gruppe</a><nav class="werkzeuge">'
                f'<a href="?tag={montag-timedelta(days=7)}">Vorige Woche</a>'
                f'<a href="?tag={montag+timedelta(days=7)}">Nächste Woche</a></nav>'
                f'<section class="druckplan"><h1>{e(gruppe[0])} · Wochenplan</h1>'
                f'<p>{montag:%d.%m.%Y} – {ende:%d.%m.%Y}</p>']
        for sid, titel, datum, status in db.execute("""SELECT id,titel,tag,status FROM classroom_stunden
            WHERE gruppe=? AND tag BETWEEN ? AND ? AND status!='Archiv' ORDER BY tag,id""",
            (gid, montag.isoformat(), ende.isoformat())):
            body.append(f'<h2>{datum} · {e(titel)} · {status}</h2>' + _ablauf(db, sid, views))
        body.append("<h2>Fällige Aufträge</h2>")
        for titel, datum in db.execute("""SELECT a.titel,x.faellig FROM classroom_ausgaben x
                JOIN classroom_gruppenauftraege g ON g.auftrag=x.auftrag JOIN classroom_auftraege a ON a.id=g.auftrag
                WHERE g.gruppe=? AND x.faellig BETWEEN ? AND ? ORDER BY x.faellig""",
                (gid, montag.isoformat(), ende.isoformat())):
            body.append(f'<p>{datum} · {e(titel)}</p>')
        body.append('</section>')
        return HTMLResponse(_cr_page("Wochenplan", "".join(body), request, app), headers=HEADERS)

    @app.post("/classroom/gruppen/{gid}/auswahl")
    async def auswahl(request: Request, gid: int):
        """Stunden gemeinsam archivieren, als Entwurf zurückholen oder in eine neue Klasse kopieren."""
        if denied := _cr_require(request, app):
            return denied
        db, owner, form = app.state.db, request.state.lehrer_id, await request.form()
        aktion = form.get("aktion")
        ids = set(form.getlist("stunden"))
        if not ids or aktion not in ("Archiv", "Entwurf", "kopie"):
            return seite("Bitte Stunden auswählen.", 400)
        with db:
            orig = db.execute("SELECT id,name,lehrer_id FROM classroom_gruppen WHERE id=? AND lehrer_id=?",
                              (str(gid), owner)).fetchone()
            if not orig:
                return seite("Nicht verfügbar.", 404)
            rows = {f"{r[0]}-{r[5]}": r for r in db.execute("""SELECT id,titel,tag,notiz,status,revision,gast,bis
                        FROM classroom_stunden WHERE gruppe=?""", (gid,))}
            if not ids <= rows.keys():
                return seite("Die Auswahl hat sich geändert. Bitte neu laden.", 409)
            if aktion == "kopie":
                ziel = db.execute("""SELECT id FROM classroom_gruppen WHERE id=? AND lehrer_id=? AND id!=?
                    AND id NOT IN (SELECT gruppe FROM classroom_archiv)""", (str(form.get("ziel")), owner, gid)).fetchone()
                if not ziel:
                    return seite("Andere Zielgruppe auswählen.", 400)
                gid = ziel[0]
            for key in sorted(ids):
                sid, *row = rows[key]
                _schreiben(db, orig, sid, row, {}, dict(aktion=aktion, revision=str(row[4]),
                           ziel=gid, tag=row[1]))
        return RedirectResponse(f"/classroom/gruppen/{gid}", 303)

    @app.post("/classroom/zuletzt/{vid}")
    async def besucht(request: Request, vid: int):
        from classroom_core.view_store import get_view, permitted
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        with db:
            v = get_view(db, vid, owner_id=owner) if 0 < vid < 2**63 else None
            if not v or not permitted(db, owner, v.kind, v.scope, "read"):
                return seite("Nicht verfügbar.", 404)
            db.execute("INSERT OR REPLACE INTO classroom_zuletzt VALUES(?,?)", (vid, time.time_ns()))
        return HTMLResponse("", 204)
