"""Persönlicher Gruppenbereich. Die Sitzung enthält weder Kürzel noch Gruppencode."""
import asyncio
from datetime import date, datetime, timezone
from hashlib import sha256
from html import escape as e
import secrets
import time

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.classroom_basis import hash_join_code, make_token, token_ablauf
from classroom_core.gruppen import eintragen
from .classroom_konten import _cr_bremse, _cr_require, _ip
from . import dateiabgabe, virenpruefung
from .cockpit import aufgaben, fortschritt, h5p, inhalte, oeffentlich, profil

URL = "/classroom/mein"
COOKIE = "cr_gruppenportal"
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}


def seite(body, status=200):
    return HTMLResponse(f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1"><title>Mein Unterricht</title>
      <link rel="stylesheet" href="/classroom-katalog.css"></head><body>
      <main class="wrap portal">{body}</main></body></html>""", status, headers=HEADERS)


def _login(fehler="", status=200):
    return seite(f"""<h1>Mein Unterricht</h1><p>Deine Aufgaben, Materialien und Rückmeldungen.</p>
        <form class="view-form" method="post" action="{URL}/login">
        <label>Dein Code<input name="code" type="password" maxlength="20" required autocomplete="off"></label>
        <small>Auf gemeinsam genutzten Geräten nach der Stunde abmelden.</small>
        <p role="alert">{fehler}</p><button>Anmelden</button></form>
        <a href="/classroom.html">Ohne Karte starten</a>""", status)


def _session(db, request):
    digest = sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()
    row = db.execute("""SELECT m.id,m.gruppe,m.kuerzel,g.lehrer_id FROM classroom_portal s
        JOIN classroom_mitglieder m ON m.id=s.mitglied JOIN classroom_gruppen g ON g.id=m.gruppe
        JOIN classroom_lehrer l ON l.id=g.lehrer_id
        WHERE l.aktiv=1 AND m.ticket IS NOT NULL AND s.digest=? AND s.bis>unixepoch()
        AND NOT EXISTS(SELECT 1 FROM classroom_archiv WHERE gruppe=m.gruppe)""", (digest,)).fetchone()
    return digest, row


def _liste(db, gid, mid):
    return [a for a in aufgaben(db, gid, mid)[mid] if a["portal"] and a["ende"] >= date.today().isoformat()]


def start(db, settings, person, vorschau=False, abschnitte=()):
    from .stunden import tagesplan
    mid, gid, alias, owner = person
    views = inhalte(db, gid, owner)
    liste = _liste(db, gid, mid)
    links = [link for v in views.values() if (link := oeffentlich(db, v))]
    top = (f'<p>Schülervorschau · <a href="/classroom/gruppen/{gid}">Zur Gruppe</a></p>' if vorschau else
           f'<form method="post" action="{URL}/logout"><button>Abmelden</button></form>')
    teile = [top, f'<h1>Hallo {e(alias)}</h1>', tagesplan(db, gid, views, liste)]
    for offen, label in [(True, "Deine Aufgaben"), (False, "Erledigt")]:
        teile.append(f'<h2>{label}</h2>')
        block = [a for a in liste if bool(a["offen"]) == offen]
        if not block:
            teile.append('<p>Keine Aufgaben in diesem Bereich.</p>')
        for a in block:
            aid = a["id"]
            teile.append(f'<article class="profil" id="a{aid}"><h3>{e(a["titel"])}</h3><p>{fortschritt(a)}</p>')
            if not vorschau:
                teile.append(f'<form method="post" action="{URL}/start/{aid}"><button>Übungen öffnen</button></form>')
            if a["text"]:
                teile.append(f'<h4>Abgabe</h4><p>{e(a["text"])}</p>')
                if a["zeit"]:
                    teile.append(dateiabgabe.anzeige(a, "" if vorschau else f"{URL}/datei/{aid}"))
                elif vorschau and a["datei"]:
                    teile.append(f"<p>Text oder Datei · {dateiabgabe.HINWEIS}</p>")
                elif not vorschau:
                    upload = (f'<label>Datei auswählen<input type="file" name="datei" accept="{dateiabgabe.ACCEPT}"></label>'
                              f'<small>{dateiabgabe.HINWEIS}. Keine Namen oder persönlichen Metadaten verwenden.</small>'
                              if a["datei"] else "")
                    teile.append(f"""<form method="post" enctype="multipart/form-data" class="view-form" action="{URL}/abgabe/{aid}">
                      <label>{"Text oder Datei" if upload else "Deine Antwort"}
                      <textarea name="text" {"" if upload else "required"} maxlength="6000" rows="5"></textarea></label>{upload}
                      <small>Nur du und deine Lehrkraft sehen die Antwort. Nach dem Absenden ist sie verbindlich.</small>
                      <button>Antwort abgeben</button></form>""")
                if a["feedback"]:
                    teile.append(f'<h4>Rückmeldung deiner Lehrkraft</h4><blockquote>{e(a["feedback"])}</blockquote>')
            teile.append('</article>')
    teile.extend(abschnitt(db, person) for abschnitt in abschnitte)
    teile.append('<h2>Material und Kurse</h2><p>Für geschützte Inhalte brauchst du den jeweiligen Zugang.</p>')
    teile.extend(f'<p>{link}</p>' for link in links)
    teile.append('<details class="profil"><summary>Mein Lernstand</summary>' +
                 profil(liste, h5p(db, settings, gid, {k: v for k, v in views.items() if oeffentlich(db, v)}, mid)[mid])
                 + '</details>')
    return "".join(teile)


def registrieren(app):
    scanplaetze = asyncio.Semaphore(4)

    @app.get(URL)
    async def mein(request: Request):
        db = app.state.db
        _, person = _session(db, request)
        return seite(start(db, app.state.settings, person, abschnitte=app.state.erweiterung.portal)) if person else _login()

    @app.post(URL + "/login")
    async def login(request: Request):
        db, settings = app.state.db, app.state.settings
        key = "portal:" + _ip(request)
        bremse = _cr_bremse(app)
        if bremse.wartezeit(key):
            return _login("Zu viele Versuche. Bitte später erneut versuchen.", 429)
        code = str((await request.form()).get("code", ""))
        tafel = "".join(code.split()).replace("-", "").upper()
        if len(tafel) == 6 and tafel.isascii() and tafel.isalnum():
            return RedirectResponse("/classroom.html#code=" + tafel, 303, headers=HEADERS)
        token = secrets.token_urlsafe(32)
        with db:
            row = db.execute("""SELECT m.id FROM classroom_mitglieder m JOIN classroom_gruppen g ON m.gruppe=g.id
                JOIN classroom_lehrer l ON g.lehrer_id=l.id WHERE m.code_hash=? AND l.aktiv=1
                AND NOT EXISTS(SELECT 1 FROM classroom_archiv WHERE gruppe=m.gruppe)""",
                             (hash_join_code(code, settings.code_pepper),)).fetchone()
            if not row:
                bremse.fehlschlag(key)
                return _login("Code unbekannt oder gesperrt.", 403)
            alt, _ = _session(db, request)
            db.execute("DELETE FROM classroom_portal WHERE digest=? OR bis<=unixepoch()", (alt,))
            db.execute("INSERT INTO classroom_portal VALUES(?,?,?)",
                       (sha256(token.encode()).hexdigest(), row[0], int(time.time()) + 8*3600))
        bremse.erfolg(key)
        response = RedirectResponse(URL, 303, headers=HEADERS)
        response.set_cookie(COOKIE, token, httponly=True, secure=settings.base_url.startswith("https:"),
                            samesite="strict", path=URL)
        return response

    @app.post(URL + "/logout")
    async def logout(request: Request):
        db = app.state.db
        with db:
            digest, _ = _session(db, request)
            db.execute("DELETE FROM classroom_portal WHERE digest=?", (digest,))
        response = RedirectResponse(URL, 303, headers=HEADERS)
        response.delete_cookie(COOKIE, path=URL)
        return response

    @app.post(URL + "/{aktion}/{aid}")
    async def handeln(request: Request, aktion: str, aid: int):
        db, settings = app.state.db, app.state.settings
        text, datei = "", None
        if aktion == "abgabe":
            _, vorher = _session(db, request)
            if not vorher:
                return _login("Bitte neu anmelden.", 401)
            auftrag = next((a for a in _liste(db, vorher[1], vorher[0]) if a["id"] == aid), None)
            if not auftrag:
                return seite("Auftrag nicht verfügbar.", 404)
            if not auftrag["text"] or auftrag["zeit"]:
                return seite("Abgabe nicht möglich.", 409)
            try:
                text, datei = await dateiabgabe.lesen(request, auftrag["datei"])
                if datei:
                    await virenpruefung.pruefen(datei[1], scanplaetze)
            except virenpruefung.Fund:
                return seite(f'<p>Die Virenprüfung hat die Datei abgelehnt. Die Abgabe wurde nicht gespeichert. '
                             f'Bitte prüfe die Datei oder gib nur Text ab.</p><a href="{URL}#a{aid}">Zurück</a>', 422)
            except virenpruefung.NichtVerfuegbar:
                return seite(f'<p>Die Virenprüfung ist gerade nicht verfügbar. Die Abgabe wurde nicht gespeichert. '
                             f'Bitte später erneut versuchen oder nur Text abgeben.</p><a href="{URL}#a{aid}">Zurück</a>', 503)
            except dateiabgabe.ZuGross:
                return seite(f'<p>Maximal 5 MiB pro Datei.</p><a href="{URL}#a{aid}">Zurück</a>', 413)
            except (ValueError, dateiabgabe.MultiPartException):
                return seite(f'<p>Bitte Dateiname, Format und Inhalt prüfen. {dateiabgabe.HINWEIS}.</p>'
                             f'<a href="{URL}#a{aid}">Zurück</a>', 400)
        with db:
            digest, person = _session(db, request)
            if not person:
                return _login("Bitte neu anmelden.", 401)
            mid, gid, alias, _ = person
            a = next((a for a in _liste(db, gid, mid) if a["id"] == aid), None)
            if not a:
                return seite("Auftrag nicht verfügbar.", 404)
            if aktion == "start":
                nonce, bis = db.execute("""SELECT g.sitzung,s.bis FROM classroom_gruppenauftraege g
                    JOIN classroom_portal s ON s.digest=? WHERE g.auftrag=?""", (digest, aid)).fetchone()
                eintragen(db, aid, alias)
                token = make_token(settings, aid, "portal." + digest + nonce,
                                   min(bis, token_ablauf(settings, a["ende"])), "gruppe")
                return RedirectResponse("/classroom.html#cr=" + token, 303, headers=HEADERS)
            if (aktion != "abgabe" or not a["text"] or len(text) > 6000 or a["zeit"]
                    or not (text or datei) or (datei and not a["datei"])
                    or a["nonce"] != auftrag["nonce"]):
                return seite("Abgabe nicht möglich.", 409)
            db.execute("INSERT INTO classroom_abgaben(auftrag,mitglied,antwort,erstellt) VALUES(?,?,?,?)",
                       (aid, mid, text, datetime.now(timezone.utc).isoformat()))
            if datei:
                db.execute("INSERT INTO classroom_dateien VALUES(?,?,?,?)", (aid, mid, *datei))
        return RedirectResponse(f"{URL}#a{aid}", 303, headers=HEADERS)

    @app.get(URL + "/datei/{aid}")
    async def eigene_datei(request: Request, aid: int):
        db = app.state.db
        with db:
            _, person = _session(db, request)
            if not person:
                return _login("Bitte neu anmelden.", 401)
            mid, gid, *_ = person
            if not any(a["id"] == aid for a in _liste(db, gid, mid)):
                return seite("Nicht verfügbar.", 404)
            return dateiabgabe.download(db, aid, mid)

    @app.get("/classroom/gruppen/{gid}/datei/{aid}/{mid}")
    async def abgabe_datei(request: Request, gid: int, aid: int, mid: int):
        if denied := _cr_require(request, app):
            return denied
        db = app.state.db
        with db:
            if not db.execute("""SELECT 1 FROM classroom_gruppen g
                    JOIN classroom_gruppenauftraege b ON b.gruppe=g.id
                    JOIN classroom_mitglieder m ON m.gruppe=g.id
                    WHERE g.lehrer_id=? AND g.id=? AND b.auftrag=? AND m.id=?""",
                    (request.state.lehrer_id, str(gid), str(aid), str(mid))).fetchone():
                return seite("Nicht verfügbar.", 404)
            return dateiabgabe.download(db, aid, mid)

    @app.get("/classroom/gruppen/{gid}/vorschau/{mid}")
    async def vorschau(request: Request, gid: int, mid: int):
        if denied := _cr_require(request, app):
            return denied
        db = app.state.db
        row = db.execute("""SELECT m.id,g.id,m.kuerzel,g.lehrer_id FROM classroom_mitglieder m
            JOIN classroom_gruppen g ON m.gruppe=g.id WHERE g.id=? AND m.id=? AND g.lehrer_id=?""",
                         (str(gid), str(mid), request.state.lehrer_id)).fetchone()
        return seite(start(db, app.state.settings, row, True, app.state.erweiterung.portal)) if row else seite("Nicht verfügbar.", 404)

    @app.post("/classroom/gruppen/{gid}/feedback")
    async def feedback(request: Request, gid: int):
        if denied := _cr_require(request, app):
            return denied
        db, form = app.state.db, await request.form()
        text = str(form.get("text", "")).strip()
        if not 1 <= len(text) <= 2000:
            return seite("Bitte Rückmeldung prüfen.", 400)
        with db:
            cur = db.execute("""UPDATE classroom_abgaben SET rueckmeldung=?,version=version+1
                WHERE auftrag=? AND mitglied=? AND version=? AND auftrag IN (
                SELECT b.auftrag FROM classroom_gruppenauftraege b JOIN classroom_gruppen g ON b.gruppe=g.id
                WHERE g.id=? AND g.lehrer_id=?)""", (text, str(form.get("auftrag")), str(form.get("mitglied")),
                str(form.get("version")), str(gid), request.state.lehrer_id))
            if not cur.rowcount:
                return seite("Abgabe fehlt oder wurde inzwischen bearbeitet.", 409)
        return RedirectResponse(f"/classroom/gruppen/{gid}#abgaben", 303)
