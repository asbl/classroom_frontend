"""Persönlicher Gruppenbereich. Die Sitzung enthält weder Kürzel noch Gruppencode."""
import asyncio
from datetime import date, datetime, timezone
from hashlib import sha256
from html import escape as e
from http import HTTPStatus
import secrets
import time

from fastapi import Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.exceptions import HTTPException

from classroom_core import anmeldebremse
from classroom_core.classroom_basis import asset_version, hash_join_code, make_token, token_ablauf
from classroom_core.gruppen import eintragen
from .classroom_konten import _cr_require
from . import dateiabgabe, virenpruefung
from .cockpit import aufgaben, fortschritt, h5p, inhalte, oeffentlich, profil

URL = "/classroom/mein"
COOKIE = "cr_gruppenportal"
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}


def seite(body, status=200):
    return HTMLResponse(f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1"><title>Mein Unterricht</title>
      <link rel="stylesheet" href="/classroom-katalog.css?v={asset_version()}">
      <script src="/classroom-portal.js?v={asset_version()}" defer></script></head><body>
      <main class="wrap portal">{body}</main></body></html>""", status, headers=HEADERS)


def _kopf(rechts=""):
    return f'<div class="portal-kopf"><strong>Classroom</strong>{rechts}</div>'


def _login(fehler="", status=200):
    meldung = f'<p class="fehler" role="alert" id="code-fehler">{fehler}</p>' if fehler else ""
    return seite(f"""{_kopf()}<div class="portal-anmeldung"><h1>Mein Unterricht</h1>
        <p>Deine Aufträge, Materialien und Rückmeldungen.</p>
        <form class="view-form" method="post" action="{URL}/login">
        <label for="portal-code">Dein Code</label>
        <input id="portal-code" class="codefeld" name="code" type="password" maxlength="20" required autocomplete="off"
          autocapitalize="characters" spellcheck="false">
        {meldung}<label class="code-zeigen" hidden><input type="checkbox"> Code anzeigen</label>
        <small>Auf gemeinsam genutzten Geräten nach der Stunde abmelden.</small>
        <button>Anmelden</button></form>
        <p><a href="/classroom.html">Ohne Karte starten</a></p></div>""", status)


def _hinweis(text, aid=None, status=400, entwurf=False):
    """Verständliche Fehlerseite mit Rückweg zum Auftrag."""
    erhalten = "<p>Dein getippter Text bleibt erhalten. Eine Datei musst du neu auswählen.</p>" if entwurf else ""
    return seite(f"""{_kopf()}<h1>Das hat nicht geklappt</h1><p class="fehler" role="alert">{text}</p>{erhalten}
        <p><a class="portal-knopf" href="{URL}{f"#a{aid}" if aid else ""}">Zurück zu Mein Unterricht</a></p>""", status)


def _neue_rueckmeldungen(db, mid, liste, merken):
    """Aufträge mit noch nicht gezeigter Rückmeldung; ``merken`` hält sie als gesehen fest."""
    db.execute("""CREATE TABLE IF NOT EXISTS classroom_rueckmeldung_gelesen (
        auftrag INTEGER NOT NULL, mitglied INTEGER NOT NULL, version INTEGER NOT NULL,
        PRIMARY KEY (auftrag, mitglied), FOREIGN KEY (auftrag, mitglied)
        REFERENCES classroom_abgaben(auftrag, mitglied) ON DELETE CASCADE)""")
    gelesen = dict(db.execute("SELECT auftrag,version FROM classroom_rueckmeldung_gelesen WHERE mitglied=?", (mid,)))
    neu = [a for a in liste if a["feedback"] and gelesen.get(a["id"]) != a["version"]]
    if merken and neu:
        with db:
            db.executemany("INSERT OR REPLACE INTO classroom_rueckmeldung_gelesen VALUES(?,?,?)",
                           [(a["id"], mid, a["version"]) for a in neu])
    return neu


def person_zu(db, digest):
    return db.execute("""SELECT m.id,m.gruppe,m.kuerzel,g.lehrer_id FROM classroom_portal s
        JOIN classroom_mitglieder m ON m.id=s.mitglied JOIN classroom_gruppen g ON g.id=m.gruppe
        JOIN classroom_lehrer l ON l.id=g.lehrer_id
        WHERE l.aktiv=1 AND m.ticket IS NOT NULL AND s.digest=? AND s.bis>unixepoch()
        AND NOT EXISTS(SELECT 1 FROM classroom_archiv WHERE gruppe=m.gruppe)""", (digest,)).fetchone()


def _session(db, request):
    digest = sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()
    return digest, person_zu(db, digest)


def _liste(db, gid, mid):
    return [a for a in aufgaben(db, gid, mid)[mid] if a["portal"] and a["ende"] >= date.today().isoformat()]


def _auftrag(a, mid, neu, vorschau):
    aid = a["id"]
    marke = ' <span class="neu-marke">Neue Rückmeldung</span>' if aid in neu else ""
    teile = [f'<article class="profil" id="a{aid}"><h3>{e(a["titel"])}{marke}</h3><p>{fortschritt(a)}</p>']
    if not vorschau:
        teile.append(f'<form method="post" action="{URL}/start/{aid}"><button>Übungen öffnen</button></form>')
    if a["text"]:
        teile.append('<h4>Abgabe</h4>' + f'<p>{e(a["text"])}</p>')
        if a["zeit"]:
            teile.append(f'<div data-abgegeben="{mid}-{aid}">'
                         + dateiabgabe.anzeige(a, "" if vorschau else f"{URL}/datei/{aid}") + '</div>')
        elif vorschau and a["datei"]:
            teile.append(f"<p>Text oder Datei · {dateiabgabe.HINWEIS}</p>")
        elif not vorschau:
            upload = (f'<label>Datei auswählen<input type="file" name="datei" accept="{dateiabgabe.ACCEPT}" '
                      f'data-limit="{dateiabgabe.LIMIT}"></label>'
                      f'<small>{dateiabgabe.HINWEIS}. Keine Namen oder persönlichen Metadaten verwenden.</small>'
                      if a["datei"] else "")
            teile.append(f"""<form method="post" enctype="multipart/form-data" class="view-form" action="{URL}/abgabe/{aid}">
              <label>{"Text oder Datei" if upload else "Deine Abgabe"}
              <textarea name="text" data-entwurf="{mid}-{aid}" {"" if upload else "required"} maxlength="6000" rows="5"></textarea></label>{upload}
              <small>Nur du und deine Lehrkraft sehen die Abgabe. Nach dem Absenden ist sie verbindlich.</small>
              <button>Abgeben</button></form>""")
    if a["feedback"]:
        teile.append(f'<h4>Rückmeldung deiner Lehrkraft</h4><blockquote>{e(a["feedback"])}</blockquote>')
    teile.append('</article>')
    return "".join(teile)


def start(db, settings, person, vorschau=False, abschnitte=()):
    from .stunden import tagesplan
    mid, gid, alias, owner = person
    views = inhalte(db, gid, owner)
    liste = _liste(db, gid, mid)
    links = [link for v in views.values() if (link := oeffentlich(db, v))]
    neu = _neue_rueckmeldungen(db, mid, liste, not vorschau)
    ids = {a["id"] for a in neu}
    top = (f'<p>Schülervorschau · <a href="/classroom/gruppen/{gid}">Zur Gruppe</a></p>' if vorschau else
           _kopf(f'<form method="post" action="{URL}/logout" data-abmelden><button class="leise">Abmelden</button></form>'))
    teile = [top, f'<h1>Hallo {e(alias)}</h1>']
    if neu:
        ziele = ", ".join(f'<a href="#a{a["id"]}">{e(a["titel"])}</a>' for a in neu)
        teile.append(f'<p class="neu-hinweis" role="status">Neue Rückmeldung zu: {ziele}</p>')
    teile.append(tagesplan(db, gid, views, liste))
    offen = [a for a in liste if a["offen"]]
    fertig = [a for a in liste if not a["offen"]]
    teile.append('<h2>Deine Aufträge</h2>' if offen else '<p>Gerade ist kein Auftrag offen.</p>')
    teile.extend(_auftrag(a, mid, ids, vorschau) for a in offen)
    teile.extend(abschnitt(db, person) for abschnitt in abschnitte)
    if fertig:
        teile.append('<h2>Fertig</h2>')
        teile.extend(_auftrag(a, mid, ids, vorschau) for a in fertig)
    if links:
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
        code = str((await request.form()).get("code", ""))
        versuch = anmeldebremse.beitritt(app, request)
        if versuch.wartezeit():
            return _login("Zu viele Versuche. Warte ein paar Minuten und versuche es dann noch einmal.", 429)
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
                versuch.fehlschlag()
                return _login("Diesen Code gibt es nicht oder er ist gesperrt. Prüfe deine Karte oder frag deine Lehrkraft.", 403)
            alt, _ = _session(db, request)
            db.execute("DELETE FROM classroom_portal WHERE digest=? OR bis<=unixepoch()", (alt,))
            db.execute("INSERT INTO classroom_portal VALUES(?,?,?)",
                       (sha256(token.encode()).hexdigest(), row[0], int(time.time()) + 8*3600))
        versuch.erfolg()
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
                return _login("Du bist nicht mehr angemeldet. Gib deinen Code noch einmal ein.", 401)
            auftrag = next((a for a in _liste(db, vorher[1], vorher[0]) if a["id"] == aid), None)
            if not auftrag:
                return _hinweis("Diesen Auftrag gibt es nicht mehr oder die Frist ist vorbei.", status=404)
            if not auftrag["text"] or auftrag["zeit"]:
                return _hinweis("Dieser Auftrag nimmt keine Abgabe mehr an. Vielleicht hast du schon abgegeben.", aid, 409)
            try:
                text, datei = await dateiabgabe.lesen(request, auftrag["datei"])
                if datei:
                    await virenpruefung.pruefen(datei[1], scanplaetze)
            except virenpruefung.Fund:
                return _hinweis("Die Virenprüfung hat die Datei abgelehnt. Die Abgabe wurde nicht gespeichert. Prüfe die Datei "
                                "oder gib nur Text ab.", aid, 422, True)
            except virenpruefung.NichtVerfuegbar:
                return _hinweis("Die Virenprüfung ist gerade nicht erreichbar. Die Abgabe wurde nicht gespeichert. Versuche es "
                                "später noch einmal oder gib nur Text ab.", aid, 503, True)
            except dateiabgabe.ZuGross:
                return _hinweis("Die Datei ist zu groß. Erlaubt sind höchstens 5 MiB.", aid, 413, True)
            except (ValueError, dateiabgabe.MultiPartException):
                return _hinweis(f"Diese Datei kann nicht angenommen werden. Prüfe Dateiname, Format und Inhalt. "
                                f"{dateiabgabe.HINWEIS}.", aid, 400, True)
        with db:
            digest, person = _session(db, request)
            if not person:
                return _login("Du bist nicht mehr angemeldet. Gib deinen Code noch einmal ein.", 401)
            mid, gid, alias, _ = person
            a = next((a for a in _liste(db, gid, mid) if a["id"] == aid), None)
            if not a:
                return _hinweis("Diesen Auftrag gibt es nicht mehr oder die Frist ist vorbei.", status=404)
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
                return _hinweis("Deine Abgabe wurde nicht angenommen. Öffne den Auftrag neu und gib sie noch einmal ab.",
                                aid, 409, True)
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
                return _login("Du bist nicht mehr angemeldet. Gib deinen Code noch einmal ein.", 401)
            mid, gid, *_ = person
            if not any(a["id"] == aid for a in _liste(db, gid, mid)):
                return _hinweis("Diese Datei gibt es nicht mehr.", status=404)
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
                return _hinweis("Diese Datei gibt es nicht mehr.", status=404)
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


_STANDARD = {400: "Diese Anfrage war unvollständig. Lade die Seite neu und versuche es noch einmal.",
             403: "Dafür hast du keinen Zugang.",
             404: "Diese Seite gibt es nicht oder sie ist nicht mehr freigegeben.",
             410: "Diese Seite ist abgelaufen."}


async def fehlerseite(request: Request, fehler: HTTPException):
    """Im Browser statt roher JSON-Antwort eine verständliche Seite mit Rückweg; APIs bleiben unverändert."""
    pfad = request.url.path
    if not pfad.startswith("/classroom") or "text/html" not in request.headers.get("accept", ""):
        return await http_exception_handler(request, fehler)
    eigen = isinstance(fehler.detail, str) and fehler.detail != HTTPStatus(fehler.status_code).phrase
    text = fehler.detail if eigen else _STANDARD.get(
        fehler.status_code, "Das hat gerade nicht geklappt. Versuche es später noch einmal.")
    ziel, name = ((URL, "Zu Mein Unterricht") if pfad.startswith(URL) else ("/classroom", "Zur Startseite"))
    antwort = seite(f"""{_kopf()}<h1>Das hat nicht geklappt</h1><p class="fehler" role="alert">{e(text)}</p>
        <p><a class="portal-knopf" href="{ziel}">{name}</a></p>""", fehler.status_code)
    antwort.headers.update(fehler.headers or {})
    return antwort
