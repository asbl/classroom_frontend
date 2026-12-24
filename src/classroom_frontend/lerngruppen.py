"""Verwaltung der eigenen Lerngruppen und ihrer Kursraum-Ergebnisse."""
from html import escape
import secrets
import re
import sqlite3

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.catalog.release import ReleaseError
from classroom_core.classroom_basis import MAX_PSEUDONYM, PSEUDONYM_RE
from classroom_core.gruppen import neuer_code
from classroom_core.view_store import list_views, permitted

from .classroom_konten import _cr_page, _cr_require
from .erweiterungspunkte import GRUPPENLINKS, arten
from .h5p_aktivitaeten import aktivitaeten
from .qr import qr_svg
from .cockpit import cockpit
from .dateiabgabe import HINWEIS
from . import materialstatistik

BASIS = "/classroom/gruppen"


def gruppen(db, owner):
    return db.execute("SELECT id,name FROM classroom_gruppen WHERE lehrer_id=? AND id NOT IN (SELECT gruppe FROM classroom_archiv) ORDER BY name",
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
             '<p>Öffentliche Links erscheinen auf der Schülerstartseite. Geschützte Inhalte behalten ihre Zugangsregeln.</p>']
    for gid, name in liste:
        if gid in verbunden:
            label = "H5P-Lernstände" if view.kind == "course" else "Zur Gruppe"
            teile.append(f'<p><a href="{BASIS}/{gid}#{ziel}">{escape(name)} · {label} →</a></p>')
        else:
            teile.append(f'<form method="post" action="{BASIS}/{gid}#inhalte" class="inline">'
                         f'<input type="hidden" name="id" value="{view.id}">'
                         f'<button name="aktion" value="verbinden">{escape(name)} zuordnen</button></form>')
    return "".join(teile) + f'<p><a href="{BASIS}">Lerngruppen verwalten</a></p></details>'


def gruppenfeld(liste, vorauswahl="", db=None):
    if not liste:
        return ""
    options = "".join(f'<option value="{gid}"{" selected" if str(gid) == vorauswahl else ""}>{escape(name)}</option>'
                      for gid, name in liste)
    return (f'<label>Lerngruppe<select name="lerngruppe"><option value="">Offen für Auftragscode oder Moodle</option>'
            f'{options}</select><small>In einer Lerngruppe brauchen alle zusätzlich ihren persönlichen Code.</small></label>'
            + (zuweisung(db, liste) if db is not None else ""))


def zuweisung(db, liste):
    felder = []
    if liste:
        for gid, name in liste:
            personen = db.execute("SELECT id,kuerzel FROM classroom_mitglieder WHERE gruppe=? ORDER BY kuerzel", (gid,))
            checks = "".join(f'<label><input type="checkbox" name="ziel" value="{mid}"> {escape(alias)}</label>'
                             for mid, alias in personen)
            felder.append(f'<fieldset data-gruppe-id="{gid}" disabled hidden><legend>{escape(name)} · Zuweisung</legend>'
                          '<label><input type="checkbox" name="portal" value="ja"> Auf der Schülerstartseite zeigen</label>'
                          '<small>Mit persönlichem Code ohne weiteren Auftragscode erreichbar.</small>'
                          '<label>Niveau (nur für dich)<select name="niveau"><option value="">Ohne Einstufung</option>'
                          '<option>Basis</option><option>Standard</option><option>Erweiterung</option><option>Förderung</option></select></label>'
                          '<label>Fällig am (optional)<input type="date" name="faellig"></label>'
                          '<label>Abgabeauftrag (optional)<textarea name="aufgabe" maxlength="2000" '
                          'placeholder="Welche Frage sollen die Schüler beantworten?"></textarea></label>'
                          '<label><input type="checkbox" name="datei" value="ja"> Datei als Antwort erlauben</label>'
                          f'<small>{HINWEIS}. Abgabeauftrag und Schülerstartseite erforderlich.</small>'
                          '<details><summary>Teilgruppe auswählen</summary><p>Ohne Auswahl gilt der Auftrag für alle. '
                          'Für jedes Niveau einen eigenen Auftrag erstellen.</p>' + checks + '</details></fieldset>')
    return "".join(felder)


def _sichtbar(db, owner):
    return [v for kind in arten() for v in list_views(db, owner_id=owner, kind=kind)
            if permitted(db, owner, kind, v.scope, "read")]


def _aktion(aktion, label, ident=None, *, warnung=""):
    hidden = f'<input type="hidden" name="id" value="{ident}">' if ident else ""
    button = (f'<form class="inline" method="post">{hidden}<input type="hidden" name="aktion" value="{aktion}">'
              + ('<label><input type="checkbox" required name="bestaetigt" value="ja"> ' + warnung + '</label>'
                 if warnung else "") + f'<button>{label}</button></form>')
    return f'<details class="gefahr"><summary>{label}</summary>{button}</details>' if warnung else button


def _ergebnisse(db, settings, gid, view, jobs):
    imports = db.execute("""SELECT id,importiert,kurs,quelle FROM classroom_h5p_quellen
        WHERE gruppe=? AND ansicht=? ORDER BY id""", (gid, view.id)).fetchall()
    if not imports:
        return '<p>Noch kein Import für diesen Kurs.</p>'
    try:
        slug, erlaubt = aktivitaeten(settings, view)
    except ReleaseError:
        return '<p>Kursversion derzeit nicht verfügbar.</p>'
    teile = []
    for sid, zeit, kurs, quelle in imports:
        automatisch = jobs.get(sid, (None,))[0] == quelle
        status = "Manuell"
        if automatisch:
            sync = db.execute("SELECT datetime(versuch,'unixepoch'),status FROM classroom_h5p_sync WHERE quelle=?",
                              (sid,)).fetchone()
            status = f"Automatisch · {sync[0]} UTC · {escape(sync[1])}" if sync else "Automatisch · wartet auf ersten Lauf"
        teile.append(f"<p><strong>Import {sid}</strong> · {status}</p>")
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
        teile.append(f"<p>Letzte Übernahme {zeit[:10]} {zeit[11:16]} UTC · {len(rows)} Lernstände · {verborgen} aus anderen Versionen</p>")
        if rows:
            teile.append('<div class="tablewrap"><table class="liste"><thead><tr><th>Kürzel</th>'
                         '<th>Aktivität</th><th>Gelöst</th><th>Abgeschlossen</th><th>Punkte</th>'
                         '<th>Versuche</th><th>Stand</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>')
    return "".join(teile)


def _detail(db, settings, owner, gid, name, jobs):
    mitglieder = db.execute("""SELECT id,kuerzel,code_hash IS NOT NULL,gesperrt FROM classroom_mitglieder
        WHERE gruppe=? ORDER BY kuerzel""", (gid,)).fetchall()
    auftraege = db.execute("""SELECT a.id,a.titel,g.sitzung,x.portal FROM classroom_gruppenauftraege g
        JOIN classroom_auftraege a ON a.id=g.auftrag LEFT JOIN classroom_ausgaben x ON x.auftrag=g.auftrag WHERE g.gruppe=? AND a.lehrer_id=? ORDER BY a.id DESC""",
                           (gid, owner)).fetchall()
    ansichten = {row[0] for row in db.execute("SELECT ansicht FROM classroom_gruppenansichten WHERE gruppe=?", (gid,))}
    if db.execute("SELECT 1 FROM classroom_archiv WHERE gruppe=?", (gid,)).fetchone():
        from .stunden import uebersicht
        return (f'<a href="{BASIS}">← Lerngruppen</a><h1>{escape(name)} · Archiv</h1>'
                '<p>Zugänge gesperrt. Du kannst Stunden für eine neue Gruppe kopieren.</p>'
                + _aktion("reaktivieren", "Gruppe wiederherstellen") + uebersicht(db, gid, owner))
    sichtbar = _sichtbar(db, owner)
    material = materialstatistik.abschnitt(db, settings, owner, name,
                                           {v.scope for v in sichtbar if v.kind == "material" and v.id in ansichten})
    sprung = '<a href="#material">Materialstatistik</a>' if material else ""
    plugins = "".join(f'<a href="{BASIS}/{gid}/{pfad}">{escape(label)}</a>' for pfad, label in GRUPPENLINKS)
    mit_kursen = "course" in arten()
    h5p = '<a href="#lernstand">H5P-Lernstände</a>' if mit_kursen else ""
    leer = "" if mitglieder else "<p>Lege zuerst Kürzel an. Danach druckst du die Codekarten für die Gruppe.</p>"
    personen = f"""<h2 id="personen">Teilnehmer</h2>{leer}
      <form class="view-form" method="post"><input type="hidden" name="aktion" value="hinzufuegen">
      <label>Kürzel, eines pro Zeile<textarea name="kuerzel" placeholder="Fuchs 17" rows="{3 if mitglieder else 6}" required></textarea></label>
      <small>Keine echten Namen eingeben. Die persönlichen Codes werden einmalig angezeigt.</small>
      <button>Teilnehmer anlegen</button></form>"""
    bereich = cockpit(db, settings, gid, owner, mitglieder)
    teile = [f"""<a href="{BASIS}">← Lerngruppen</a><h1>{escape(name)}</h1>
      <p>Gruppe {gid} · {len(mitglieder)} Teilnehmer · {len(auftraege)} Aufträge</p>
      {bereich if mitglieder else personen + bereich}
      <nav class="seitenwechsel">{sprung}<a href="#personen">Teilnehmer</a><a href="#inhalte">Material und Kurse</a>
        <a href="#aufgaben">Aufträge</a>{plugins}{h5p}</nav>
      {material}
      {personen if mitglieder else ""}"""]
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
                             warnung="Alle zugehörigen Gruppenauftragsdaten und Lernstände einschließlich Lernstand 5 löschen."))
        teile.append('</div></article>')
    teile.append('<h2 id="inhalte">Material und Kurse</h2><p>Veröffentlichte Ansichten erscheinen auf der Schülerstartseite. '
                 'Materialcodes und Kursraum-Zugänge bleiben separat.</p>')
    kurse = []
    offen = [v for v in sichtbar if v.id not in ansichten]
    if len(offen) > 1:
        checks = "".join(f'<label><input type="checkbox" name="ansicht" value="{v.id}"> {escape(v.name)}</label>'
                         for v in offen)
        teile.append('<details class="profil"><summary>Mehrere Inhalte zuordnen</summary>'
                     '<form method="post" class="view-form">' + checks +
                     '<button name="aktion" value="sammeln">Auswahl zuordnen</button></form></details>')
    for view in sichtbar:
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
    teile.append('<h2 id="aufgaben">Aufträge</h2>')
    if not auftraege:
        teile.append('<p>Noch keine Aufträge.</p>')
    for aid, titel, nonce, portal in auftraege:
        teile.append(f'<p><a href="/classroom/auftraege/{aid}">{escape(titel)}</a> · '
                     f'<a href="/classroom/auftraege/{aid}#auswertung">Auswertung</a></p>')
        label = "Von der Schülerstartseite nehmen" if portal else "Auf Schülerstartseite freigeben"
        teile.append(f'<form method="post" class="inline"><input type="hidden" name="id" value="{aid}">'
                     f'<input type="hidden" name="stand" value="{nonce}">'
                     f'<button name="aktion" value="{"zurueck" if portal else "freigabe"}">{label}</button></form>')
    if auftraege:
        teile.append('<p><small>Mit Freigabe genügt der persönliche Code. Beim Zurückziehen enden laufende Sitzungen '
                     'dieses Auftrags. Bisherige Abgaben und Rückmeldungen bleiben gespeichert.</small></p>')
    if mit_kursen:
        teile.append('<h2 id="lernstand">H5P-Lernstände</h2><p>Stand der letzten Übernahme aus dem Kursraum. '
                     'Die Administration richtet den automatischen Abgleich pro Import ein.</p>')
    if mit_kursen and not kurse:
        teile.append('<p>Ordne zuerst einen Kurs zu.</p>')
    for view in kurse:
        teile.append(f'<h3>{escape(view.name)} · Ansicht {view.id}</h3>')
        teile.append(_ergebnisse(db, settings, gid, view, jobs))
    teile.append('<h2>Gruppe verwalten</h2>')
    teile.append(_aktion("archivieren", "Gruppe archivieren", warnung="Gruppenzugänge und Vertretungslinks sperren."))
    if auftraege:
        teile.append('<p>Zum Löschen zuerst die zugehörigen Aufträge löschen oder deren Ablauf abwarten.</p>')
    else:
        teile.append(_aktion("loeschen", "Gruppe löschen", warnung="Teilnehmer, Zuordnungen und importierte Lernstände löschen."))
    return "".join(teile)


def _material(db, owner):
    """Neueste eigene Materialansicht je Klasse."""
    return {v.scope: v for v in sorted(_sichtbar(db, owner), key=lambda v: v.id) if v.kind == "material"}


def _codekarten(db, owner):
    """Materialcode-Gruppen, für die noch keine Lerngruppe mit zugeordnetem Material besteht."""
    ansichten = _material(db, owner)
    eigene = db.execute("""SELECT id,name,EXISTS(SELECT 1 FROM classroom_archiv WHERE gruppe=id)
        FROM classroom_gruppen WHERE lehrer_id=?""", (owner,)).fetchall()
    zugeordnet = {(gid, v_scope) for gid, v_scope in db.execute(
        "SELECT a.gruppe,v.scope FROM classroom_gruppenansichten a JOIN classroom_views v ON v.id=a.ansicht "
        "WHERE v.kind='material'")}
    karten = []
    for klasse, name in materialstatistik.codegruppen(db, owner):
        passend = [(gid, archiv) for gid, gname, archiv in eigene if materialstatistik.gleicher_name(gname, name)]
        if klasse not in ansichten or any(archiv or (gid, klasse) in zugeordnet for gid, archiv in passend):
            continue
        karten.append(f'<article class="mitglied"><div><strong>{escape(name)}</strong> · '
                      f'{escape(materialstatistik.kurzinfo(db, klasse, name))}</div>'
                      f'<form method="post" class="inline"><input type="hidden" name="klasse" value="{escape(klasse)}">'
                      f'<input type="hidden" name="codegruppe" value="{escape(name)}">'
                      '<button>Statistik anzeigen</button></form></article>')
    if not karten:
        return ""
    return ('<h2>Aus Materialcodes</h2><p>Für diese Codes gibt es noch keine Lerngruppe. '
            '„Statistik anzeigen“ legt sie mit gleichem Namen an und ordnet das Material zu.</p>' + "".join(karten))


def _aus_codes(db, owner, klasse, name):
    view = _material(db, owner).get(klasse)
    if not view or (klasse, name) not in materialstatistik.codegruppen(db, owner):
        raise ValueError
    gid = next((gid for gid, gname in gruppen(db, owner) if materialstatistik.gleicher_name(gname, name)), None)
    if gid is None:
        gid = db.execute("INSERT INTO classroom_gruppen(lehrer_id,name) VALUES(?,?)", (owner, name.strip())).lastrowid
    db.execute("INSERT OR IGNORE INTO classroom_gruppenansichten VALUES(?,?)", (gid, view.id))
    return gid


def _aendern(db, settings, owner, gid, form):
    aktion = form.get("aktion")
    ident = int(str(form.get("id", "0")))
    codes = []
    if aktion not in ("reaktivieren", "loeschen") and db.execute(
            "SELECT 1 FROM classroom_archiv WHERE gruppe=?", (gid,)).fetchone():
        raise ValueError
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
    elif aktion in ("freigabe", "zurueck"):
        portal = aktion == "freigabe"
        if not db.execute("""SELECT 1 FROM classroom_gruppenauftraege g
                LEFT JOIN classroom_ausgaben x ON x.auftrag=g.auftrag
                WHERE g.auftrag=? AND g.gruppe=? AND g.sitzung=? AND coalesce(x.portal,0)!=?""",
                (ident, gid, str(form.get("stand")), portal)).fetchone():
            raise ValueError
        db.execute("""INSERT INTO classroom_ausgaben(auftrag,teilgruppe,portal,faellig,aufgabe)
                      VALUES(?,0,?,'','') ON CONFLICT(auftrag) DO UPDATE SET portal=excluded.portal""",
                   (ident, portal))
        if not portal:
            db.execute("UPDATE classroom_gruppenauftraege SET sitzung=? WHERE auftrag=?",
                       (secrets.token_hex(16), ident))
    elif aktion == "sammeln":
        ids = {str(v.id): v.id for v in _sichtbar(db, owner)}
        auswahl = set(form.getlist("ansicht"))
        if not auswahl or not auswahl <= ids.keys():
            raise ValueError
        for key in auswahl:
            db.execute("INSERT OR IGNORE INTO classroom_gruppenansichten VALUES(?,?)", (gid, ids[key]))
    elif aktion in ("verbinden", "trennen"):
        if ident not in {v.id for v in _sichtbar(db, owner)}:
            raise ValueError
        if aktion == "verbinden":
            db.execute("INSERT INTO classroom_gruppenansichten VALUES(?,?)", (gid, ident))
        else:
            db.execute("DELETE FROM classroom_gruppenansichten WHERE gruppe=? AND ansicht=?", (gid, ident))
    elif aktion == "archivieren" and form.get("bestaetigt") == "ja":
        db.execute("INSERT INTO classroom_archiv VALUES(?)", (gid,))
        db.execute("UPDATE classroom_stunden SET gast=NULL,bis=NULL WHERE gruppe=?", (gid,))
    elif aktion == "reaktivieren":
        db.execute("DELETE FROM classroom_archiv WHERE gruppe=?", (gid,))
    elif aktion == "loeschen":
        db.execute("DELETE FROM classroom_gruppen WHERE id=?", (gid,))
    else:
        raise ValueError
    return codes


def registrieren(app):
    from . import schuelerportal, stunden
    if getattr(getattr(app.state, "settings", None), "product", None) == "classroom":
        schuelerportal.registrieren(app)
        stunden.registrieren(app)

    @app.get(BASIS)
    @app.post(BASIS)
    async def alle(request: Request):
        if app.state.settings.product != "classroom":
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        if request.method == "POST":
            form = await request.form()
            if form.get("codegruppe") is not None:
                try:
                    with db:
                        gid = _aus_codes(db, owner, str(form.get("klasse")), str(form.get("codegruppe")))
                except (ValueError, sqlite3.IntegrityError):
                    return HTMLResponse("Diese Codegruppe ist nicht verfügbar.", 409)
                return RedirectResponse(f"{BASIS}/{gid}#material", 303)
            name = str(form.get("name", "")).strip()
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
        archiv = "".join(f'<p><a href="{BASIS}/{gid}">{escape(name)} · Wiederherstellen</a></p>'
                         for gid, name in db.execute("""SELECT id,name FROM classroom_gruppen
                         JOIN classroom_archiv ON gruppe=id WHERE lehrer_id=?""", (owner,)))
        body = ('<h1>Lerngruppen</h1><p>Teilnehmer, Materialien, Kurse und Aufträge gemeinsam verwalten.</p>'
                f'<div class="startkarten">{cards}</div>{_codekarten(db, owner)}<h2>Neue Lerngruppe</h2>'
                '<form method="post" class="view-form"><label>Gruppenkürzel<input name="name" required '
                'maxlength="24" placeholder="6a"></label><button>Gruppe anlegen</button></form>' + ('<h2>Archiv</h2>' + archiv if archiv else ''))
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
            body = _detail(db, app.state.settings, owner, gid, row[0], getattr(app.state, "h5p_jobs", {}))
        else:
            start = app.state.settings.base_url.rstrip("/")
            cards = "".join(
                f'<article>{escape(row[0])} · <strong>{escape(alias)}</strong>'
                f'<div role="img" aria-label="QR-Code für {escape(alias)}">'
                f'{qr_svg(start + "/classroom.html#code=" + code)}</div>'
                f'Scannen oder eingeben auf<br><strong>{escape(start)}/classroom.html</strong>'
                f'<code>{code[:6]}-{code[6:]}</code></article>' for alias, code in codes)
            body = (f'<h1>Persönliche Codes · {escape(row[0])}</h1><p>Nur jetzt sichtbar. Einzeln und vertraulich verteilen. '
                    f'Diese Seite kann gedruckt werden.</p><div class="codekarten">{cards}</div>'
                    f'<a href="{BASIS}/{gid}">Zur Gruppe</a>')
        return HTMLResponse(_cr_page(row[0], body, request, app), headers={"Cache-Control": "no-store"})
