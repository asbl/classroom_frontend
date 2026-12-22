"""Verwaltung der eigenen Lerngruppen und ihrer Kursraum-Ergebnisse."""
from html import escape
import re
import sqlite3

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.catalog.release import ReleaseError
from classroom_core.classroom_basis import MAX_PSEUDONYM, PSEUDONYM_RE
from classroom_core.gruppen import neuer_code
from classroom_core.view_store import list_views, permitted

from .classroom_konten import _cr_page, _cr_require
from .h5p_import import aktivitaeten

BASIS = "/classroom/gruppen"


def gruppen(db, owner):
    return db.execute("SELECT id,name FROM classroom_gruppen WHERE lehrer_id=? ORDER BY name",
                      (owner,)).fetchall()


def zuordnungen(db, owner):
    result = {}
    for vid, gid, name in db.execute("""SELECT a.ansicht,g.id,g.name FROM classroom_gruppen g
        JOIN classroom_gruppenansichten a ON a.gruppe=g.id WHERE g.lehrer_id=? ORDER BY g.name""", (owner,)):
        result.setdefault(vid, []).append((gid, name))
    return result


def verknuepfungen(db, view, liste):
    verbunden = dict(zuordnungen(db, view.owner_id).get(view.id, []))
    ziel = "lernstand" if view.kind == "course" else "inhalte"
    teile = ['<details class="zuordnung"><summary>Lerngruppen · ' + str(len(verbunden)) + '</summary>',
             '<p>Die Zuordnung gilt auf allen Geräten. Zugangsrechte bleiben unverändert.</p>']
    for gid, name in liste:
        if gid in verbunden:
            label = "H5P-Lernstände" if view.kind == "course" else "Zur Gruppe"
            teile.append(f'<p><a href="{BASIS}/{gid}#{ziel}">{escape(name)} · {label} →</a></p>')
        else:
            teile.append(f'<form method="post" action="{BASIS}/{gid}#inhalte" class="inline">'
                         f'<input type="hidden" name="id" value="{view.id}">'
                         f'<button name="aktion" value="verbinden">{escape(name)} zuordnen</button></form>')
    return "".join(teile) + f'<p><a href="{BASIS}">Lerngruppen verwalten</a></p></details>'


def gruppenfeld(liste, vorauswahl=""):
    if not liste:
        return ""
    options = "".join(f'<option value="{gid}"{" selected" if str(gid) == vorauswahl else ""}>{escape(name)}</option>'
                      for gid, name in liste)
    return (f'<label>Lerngruppe<select name="lerngruppe"><option value="">Offen für Auftragscode oder Moodle</option>'
            f'{options}</select><small>In einer Lerngruppe brauchen alle zusätzlich ihren persönlichen Code.</small></label>')


def _sichtbar(db, owner):
    return [v for kind in ("material", "course") for v in list_views(db, owner_id=owner, kind=kind)
            if permitted(db, owner, kind, v.scope, "read")]


def _aktion(aktion, label, ident=None, *, warnung=""):
    hidden = f'<input type="hidden" name="id" value="{ident}">' if ident else ""
    button = (f'<form class="inline" method="post">{hidden}<input type="hidden" name="aktion" value="{aktion}">'
              + ('<label><input type="checkbox" required name="bestaetigt" value="ja"> ' + warnung + '</label>'
                 if warnung else "") + f'<button>{label}</button></form>')
    return f'<details class="gefahr"><summary>{label}</summary>{button}</details>' if warnung else button


def _ergebnisse(db, settings, gid, view):
    imports = db.execute("""SELECT id,importiert,kurs FROM classroom_h5p_quellen
        WHERE gruppe=? AND ansicht=? ORDER BY id""", (gid, view.id)).fetchall()
    if not imports:
        return '<p>Noch kein Import für diesen Kurs.</p>'
    try:
        slug, erlaubt = aktivitaeten(settings, view)
    except ReleaseError:
        return '<p>Kursversion derzeit nicht verfügbar.</p>'
    teile = []
    for sid, zeit, kurs in imports:
        rows, verborgen = [], 0
        for alias, ident, paket, geloest, fertig, score, maximum, versuche, stand in db.execute("""
            SELECT m.kuerzel,s.aktivitaet,s.paket,s.geloest,s.abgeschlossen,s.punkte,s.maximum,
                   s.versuche,s.aktualisiert FROM classroom_h5p_stand s
            JOIN classroom_h5p_personen p ON p.quelle=s.quelle AND p.person=s.person
            JOIN classroom_mitglieder m ON m.id=p.mitglied AND m.gruppe=?
            WHERE s.quelle=? ORDER BY m.kuerzel,s.aktivitaet""", (gid, sid)):
            if kurs != slug or (ident, paket) not in erlaubt:
                verborgen += 1
                continue
            kapitel, titel = erlaubt[ident, paket]
            punkte = "–" if score is None else f"{score:g}" + (f" / {maximum:g}" if maximum is not None else "")
            rows.append(f"<tr><td>{escape(alias)}</td><td>{escape(kapitel)} · {escape(titel)}</td>"
                        f"<td>{'Ja' if geloest else 'Nein'}</td><td>{'Ja' if fertig else 'Nein'}</td>"
                        f"<td>{punkte}</td><td>{versuche}</td><td>{stand[:10]}</td></tr>")
        teile.append(f"<p>Import vom {zeit[:10]} · {len(rows)} Lernstände · {verborgen} aus anderen Versionen</p>")
        if rows:
            teile.append('<div class="tablewrap"><table class="liste"><thead><tr><th>Kürzel</th>'
                         '<th>Aktivität</th><th>Gelöst</th><th>Abgeschlossen</th><th>Punkte</th>'
                         '<th>Versuche</th><th>Stand</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>')
    return "".join(teile)


def _detail(db, settings, owner, gid, name):
    mitglieder = db.execute("""SELECT id,kuerzel,code_hash IS NOT NULL,gesperrt FROM classroom_mitglieder
        WHERE gruppe=? ORDER BY kuerzel""", (gid,)).fetchall()
    auftraege = db.execute("""SELECT a.id,a.titel FROM classroom_gruppenauftraege g
        JOIN classroom_auftraege a ON a.id=g.auftrag WHERE g.gruppe=? AND a.lehrer_id=? ORDER BY a.id DESC""",
                           (gid, owner)).fetchall()
    ansichten = {row[0] for row in db.execute("SELECT ansicht FROM classroom_gruppenansichten WHERE gruppe=?", (gid,))}
    teile = [f"""<a href="{BASIS}">← Lerngruppen</a><h1>{escape(name)}</h1>
      <p>Gruppe {gid} · {len(mitglieder)} Teilnehmer · {len(auftraege)} Aufträge</p>
      <nav class="seitenwechsel"><a href="#personen">Teilnehmer</a><a href="#inhalte">Material und Kurse</a>
        <a href="#aufgaben">Aufträge</a><a href="#lernstand">H5P-Lernstände</a></nav>
      <h2 id="personen">Teilnehmer</h2>
      <form class="view-form" method="post"><input type="hidden" name="aktion" value="hinzufuegen">
      <label>Kürzel, eines pro Zeile<textarea name="kuerzel" placeholder="Fuchs 17" rows="3" required></textarea></label>
      <small>Keine echten Namen eingeben. Die persönlichen Codes werden einmalig angezeigt.</small>
      <button>Teilnehmer anlegen</button></form>"""]
    if any(not aktiv and not gesperrt for _, _, aktiv, gesperrt in mitglieder):
        teile.append(_aktion("ausgeben", "Erstcodes für neue Teilnehmer erstellen"))
    for mid, alias, aktiv, gesperrt in mitglieder:
        teile.append(f'<article class="mitglied"><div><strong>{escape(alias)}</strong> · ID {mid} · '
                     f'{"Code aktiv" if aktiv else "Gesperrt" if gesperrt else "Noch kein Zugang"}</div><div>')
        teile.append(_aktion("code", "Code erneuern" if aktiv else "Freischalten" if gesperrt else "Code erstellen", mid,
                             warnung="Bisheriger Code und Sitzungen verfallen." if aktiv else ""))
        if aktiv:
            teile.append(_aktion("sperren", "Zugang sperren", mid, warnung="Auch laufende Sitzungen sperren."))
        teile.append(_aktion("entfernen", "Teilnehmer löschen", mid,
                             warnung="Alle zugehörigen Gruppenauftragsdaten und importierten Lernstände löschen."))
        teile.append('</div></article>')
    teile.append('<h2 id="inhalte">Material und Kurse</h2><p>Die Zuordnung dient der Unterrichtsplanung. '
                 'Materialcodes und Kursraum-Zugänge bleiben separat.</p>')
    kurse = []
    for view in _sichtbar(db, owner):
        path = "kurse" if view.kind == "course" else "ansichten"
        teile.append(f'<article class="mitglied"><a href="/classroom/{path}/{view.id}">{escape(view.name)}</a>'
                     f'<small>{"Kurs" if view.kind == "course" else "Material"} · Ansicht {view.id}</small>')
        if view.id in ansichten:
            if view.kind == "course":
                kurse.append(view)
            teile.append(_aktion("trennen", "Zuordnung lösen", view.id,
                                 warnung="Auch die importierten Lernstände für diese Zuordnung löschen."))
        else:
            teile.append(_aktion("verbinden", "Zuordnen", view.id))
        teile.append('</article>')
    teile.append(f'<h2 id="aufgaben">Aufträge</h2><a class="knopf" href="/classroom?neu=1&amp;lerngruppe={gid}#katalog">Neuer Gruppenauftrag</a>')
    for aid, titel in auftraege:
        teile.append(f'<p><a href="/classroom/auftraege/{aid}">{escape(titel)}</a> · '
                     f'<a href="/classroom/auftraege/{aid}#auswertung">Auswertung</a></p>')
    teile.append('<h2 id="lernstand">H5P-Lernstände</h2><p>Stand der letzten Übernahme aus dem Kursraum. '
                 'Die Übernahme erfolgt lokal über die Administration.</p>')
    if not kurse:
        teile.append('<p>Ordne zuerst einen Kurs zu.</p>')
    for view in kurse:
        teile.append(f'<h3>{escape(view.name)} · Ansicht {view.id}</h3>')
        teile.append(_ergebnisse(db, settings, gid, view))
    teile.append('<h2>Gruppe verwalten</h2>')
    if auftraege:
        teile.append('<p>Zum Löschen zuerst die zugehörigen Aufträge löschen oder deren Ablauf abwarten.</p>')
    else:
        teile.append(_aktion("loeschen", "Gruppe löschen", warnung="Teilnehmer, Zuordnungen und importierte Lernstände löschen."))
    return "".join(teile)


def _aendern(db, settings, owner, gid, form):
    aktion = form.get("aktion")
    ident = int(str(form.get("id", "0")))
    codes = []
    if not 0 <= ident < 2**63:
        raise ValueError
    if aktion in ("trennen", "entfernen", "loeschen", "sperren") and form.get("bestaetigt") != "ja":
        raise ValueError
    if aktion == "hinzufuegen":
        namen = [n.strip() for n in str(form.get("kuerzel", "")).splitlines() if n.strip()]
        if not 1 <= len(namen) <= 100 or any(len(n) > MAX_PSEUDONYM or not PSEUDONYM_RE.fullmatch(n) for n in namen):
            raise ValueError
        for name in namen:
            mid = db.execute("INSERT INTO classroom_mitglieder(gruppe,kuerzel) VALUES(?,?)", (gid, name)).lastrowid
            codes.append((name, neuer_code(db, settings, gid, mid)))
    elif aktion == "ausgeben":
        for mid, alias in db.execute("SELECT id,kuerzel FROM classroom_mitglieder WHERE gruppe=? AND code_hash IS NULL AND gesperrt=0",
                                     (gid,)).fetchall():
            codes.append((alias, neuer_code(db, settings, gid, mid)))
    elif aktion in ("code", "sperren", "entfernen"):
        row = db.execute("SELECT kuerzel,code_hash IS NOT NULL FROM classroom_mitglieder WHERE id=? AND gruppe=?",
                         (ident, gid)).fetchone()
        if not row:
            raise ValueError
        if aktion == "code":
            if row[1] and form.get("bestaetigt") != "ja":
                raise ValueError
            codes.append((row[0], neuer_code(db, settings, gid, ident)))
        elif aktion == "sperren":
            db.execute("UPDATE classroom_mitglieder SET code_hash=NULL,ticket=NULL,gesperrt=1 WHERE id=?", (ident,))
        else:
            db.execute("DELETE FROM classroom_mitglieder WHERE id=?", (ident,))
    elif aktion in ("verbinden", "trennen"):
        if ident not in {v.id for v in _sichtbar(db, owner)}:
            raise ValueError
        if aktion == "verbinden":
            db.execute("INSERT INTO classroom_gruppenansichten VALUES(?,?)", (gid, ident))
        else:
            db.execute("DELETE FROM classroom_gruppenansichten WHERE gruppe=? AND ansicht=?", (gid, ident))
    elif aktion == "loeschen":
        db.execute("DELETE FROM classroom_gruppen WHERE id=?", (gid,))
    else:
        raise ValueError
    return codes


def registrieren(app):
    @app.get(BASIS)
    @app.post(BASIS)
    async def alle(request: Request):
        if app.state.settings.product != "classroom":
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        if request.method == "POST":
            name = str((await request.form()).get("name", "")).strip()
            if not re.fullmatch(r"[\w .-]{1,24}", name):
                return HTMLResponse("Bitte ein Gruppenkürzel mit höchstens 24 Zeichen eingeben.", 400)
            try:
                with db:
                    gid = db.execute("INSERT INTO classroom_gruppen(lehrer_id,name) VALUES(?,?)", (owner, name)).lastrowid
            except sqlite3.IntegrityError:
                return HTMLResponse("Diese Gruppe besteht bereits.", 409)
            return RedirectResponse(f"{BASIS}/{gid}", 303)
        cards = "".join(f'<a class="startlink" href="{BASIS}/{gid}"><strong>{escape(name)} →</strong>'
                        f'<small>Gruppe {gid}</small></a>' for gid, name in gruppen(db, owner))
        body = ('<h1>Lerngruppen</h1><p>Teilnehmer, Materialien, Kurse und Aufträge gemeinsam verwalten.</p>'
                f'<div class="startkarten">{cards}</div><h2>Neue Lerngruppe</h2>'
                '<form method="post" class="view-form"><label>Gruppenkürzel<input name="name" required '
                'maxlength="24" placeholder="6a"></label><button>Gruppe anlegen</button></form>')
        return HTMLResponse(_cr_page("Lerngruppen", body, request, app), headers={"Cache-Control": "no-store"})

    @app.get(BASIS + "/{gid}")
    @app.post(BASIS + "/{gid}")
    async def detail(request: Request, gid: int):
        if app.state.settings.product != "classroom" or not 0 < gid < 2**63:
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        form = await request.form() if request.method == "POST" else None
        try:
            with db:
                row = db.execute("SELECT name FROM classroom_gruppen WHERE id=? AND lehrer_id=?", (gid, owner)).fetchone()
                if not row:
                    return HTMLResponse("Nicht gefunden.", 404)
                if form is not None:
                    codes = _aendern(db, app.state.settings, owner, gid, form)
                    if not codes:
                        return RedirectResponse(BASIS if form.get("aktion") == "loeschen" else f"{BASIS}/{gid}", 303)
        except (ValueError, sqlite3.IntegrityError):
            return HTMLResponse("Bitte Kürzel, Zuordnung und Bestätigung prüfen. Keine Änderungen übernommen.", 409)
        if form is None:
            body = _detail(db, app.state.settings, owner, gid, row[0])
        else:
            cards = "".join(f'<article>{escape(row[0])} · <strong>{escape(alias)}</strong><br>Persönlicher Code '
                            f'<code>{code[:6]}-{code[6:]}</code></article>' for alias, code in codes)
            body = (f'<h1>Persönliche Codes · {escape(row[0])}</h1><p>Nur jetzt sichtbar. Einzeln und vertraulich verteilen. '
                    f'Diese Seite kann gedruckt werden.</p><div class="codekarten">{cards}</div>'
                    f'<a href="{BASIS}/{gid}">Zur Gruppe</a>')
        return HTMLResponse(_cr_page(row[0], body, request, app), headers={"Cache-Control": "no-store"})
