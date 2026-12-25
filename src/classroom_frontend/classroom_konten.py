from __future__ import annotations

import asyncio
import hashlib
import html
import math
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import bcrypt
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from classroom_core import anmeldebremse, totp
from classroom_core.config import Settings
from classroom_core.classroom_basis import (
    LOG,
    asset_version,
    list_auftraege,
)
from . import bereichskonten
from .erweiterungspunkte import menueziel


# ---------------------------------------------------------------- Lehrkraft-Bereich
# Der Card-Katalog (GET /classroom) ist öffentlich — auch ausgeloggt sichtbar.

CR_SESSION_COOKIE = "om_cr_session"
CR_PENDING_COOKIE = "om_cr_2fa"
CR_SESSION_DAYS = 30   # Anmeldung bleibt bis zu 30 Tage bestehen (auch über Neustarts)
CR_PENDING_MINUTES = 5
CR_PENDING_VERSUCHE = 5
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{2,32}$")
MIN_PASSWORT = 8


def _norm_user(u) -> str:
    return (u or "").strip().lower()


def _cr_sessions(app) -> dict:
    if not hasattr(app.state, "cr_sessions"):
        app.state.cr_sessions = {}
    return app.state.cr_sessions


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _cr_session(app, token: str) -> dict | None:
    """Sitzung aus dem Speicher oder, z. B. nach einem Neustart, aus der Datenbank."""
    s = _cr_sessions(app).get(token)
    if s is None:
        row = app.state.db.execute("SELECT username, exp FROM classroom_sessions WHERE token_hash = ?",
                                   (_token_hash(token),)).fetchone()
        if row:
            try:
                s = {"user": row[0], "exp": datetime.fromisoformat(row[1])}
            except ValueError:
                return None
            _cr_sessions(app)[token] = s
    return s


def _sitzungen_bereinigen(app, username=None, behalten=None):
    jetzt = datetime.now(timezone.utc)
    for speicher in (_cr_sessions(app), getattr(app.state, 'cr_pending', {})):
        for token, daten in list(speicher.items()):
            if daten['exp'] <= jetzt or (daten['user'] == username and token != behalten):
                speicher.pop(token)
    db = app.state.db
    with db:
        db.execute("DELETE FROM classroom_sessions WHERE exp <= ?", (jetzt.isoformat(),))
        if username:
            db.execute("DELETE FROM classroom_sessions WHERE username = ? AND token_hash != ?",
                       (username, _token_hash(behalten or "")))


def _cr_user(request: Request, app) -> str | None:
    """Eingeloggter Classroom-Lehrer (Username) oder None."""
    token = request.cookies.get(CR_SESSION_COOKIE)
    if not token:
        return None
    s = _cr_session(app, token)
    if not s or s["exp"] < datetime.now(timezone.utc):
        _cr_sessions(app).pop(token, None)
        return None
    return s["user"]


def _cr_require(request: Request, app, auftrag_id=None):
    account = _lehrer(app.state.db, _cr_user(request, app) or "")
    if account and account["aktiv"]:
        request.state.lehrer_id = account["id"]
        if auftrag_id is not None:
            row = app.state.db.execute(
                "SELECT a.lehrer_id, l.rolle FROM classroom_auftraege a"
                " JOIN classroom_lehrer l ON l.id = a.lehrer_id WHERE a.id=?",
                (auftrag_id,)).fetchone()
            # Eigentümer sieht den Auftrag; Admins zusätzlich Deep-Linking-Aufträge
            # (deren System-Konto lti:* niemand einloggen kann). Fremde Aufträge bleiben 404.
            if not row or (row[0] != account["id"] and not (account["rolle"] == "admin" and row[1] == "lti")):
                return HTMLResponse("Auftrag nicht gefunden.", status_code=404)
        return None
    if request.method == "GET":
        return RedirectResponse("/classroom/login", status_code=303)
    return JSONResponse({"detail": "nicht angemeldet"}, status_code=401)


# ---------------------------------------------------------------- Konten (DB)

def _lehrer(db: sqlite3.Connection, username: str) -> dict | None:
    row = db.execute("SELECT id, username, passwort_hash, rolle, aktiv FROM classroom_lehrer"
                     " WHERE username = ?", (_norm_user(username),)).fetchone()
    if not row:
        return None
    return {"id": row[0], "username": row[1], "passwort_hash": row[2], "rolle": row[3], "aktiv": row[4]}


def _lehrer_alle(db: sqlite3.Connection) -> list[dict]:
    return [{"id": r[0], "username": r[1], "rolle": r[2], "aktiv": r[3], "created": r[4]}
            for r in db.execute("SELECT id, username, rolle, aktiv, created FROM classroom_lehrer"
                                " ORDER BY id")]


def _anzahl_admins(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) FROM classroom_lehrer WHERE rolle='admin' AND aktiv=1").fetchone()[0]


def _hash_pass(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def _check_pass(pw: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), h.encode())
    except ValueError:
        return False


@lru_cache
def _leerhash() -> str:
    """Vergleichswert für unbekannte Namen: Der Login rechnet immer gleich lange."""
    return _hash_pass(secrets.token_urlsafe(16))


def _totp_key(username: str) -> str:
    return f"classroom_totp:{_norm_user(username)}"


def _cr_secret(db: sqlite3.Connection, username: str) -> str:
    row = db.execute("SELECT value FROM teacher_settings WHERE key = ?", (_totp_key(username),)).fetchone()
    return row[0] if row else ""


# ---------------------------------------------------------------- Seiten

# Inline-SVG-Icons (nur Markup, kein Style/Script — passt zur CSP default-src 'self').
ICON_ZAHNRAD = ("<svg viewBox='0 0 16 16' aria-hidden='true'><g fill='none' stroke='currentColor'"
               " stroke-width='1.7'><circle cx='8' cy='8' r='3.1'/>"
               "<line x1='8' y1='1.2' x2='8' y2='3.4'/><line x1='8' y1='12.6' x2='8' y2='14.8'/>"
               "<line x1='1.2' y1='8' x2='3.4' y2='8'/><line x1='12.6' y1='8' x2='14.8' y2='8'/>"
               "<line x1='3.2' y1='3.2' x2='4.8' y2='4.8'/><line x1='11.2' y1='11.2' x2='12.8' y2='12.8'/>"
               "<line x1='12.8' y1='3.2' x2='11.2' y2='4.8'/><line x1='4.8' y1='11.2' x2='3.2' y2='12.8'/>"
               "</g></svg>")
ICON_KONTO = ("<svg viewBox='0 0 16 16' aria-hidden='true'><g fill='none' stroke='currentColor'"
              " stroke-width='1.7'><circle cx='8' cy='5' r='3'/>"
              "<path d='M2.6 14.2c.8-2.9 3-4.4 5.4-4.4s4.6 1.5 5.4 4.4'/></g></svg>")


def _konto_menue(name: str, links: str = "") -> str:
    return ("<div class='menu'><button type='button' class='iconbtn' aria-haspopup='true'"
            f" aria-label='Konto von {html.escape(name)}'>{ICON_KONTO}"
            f"<span class='kmeta'>{html.escape(name)}</span></button>"
            f"<div class='submenu'>{links}"
            "<form method='post' action='/classroom/logout' class='logout-form'>"
            "<button type='submit'>Abmelden</button></form></div></div>")


def _cr_page(title: str, body: str, request: Request, app) -> str:
    # Kein Inline-<style>/<script> (nginx-CSP default-src 'self'); Styles in /classroom-katalog.css.
    user = _cr_user(request, app)
    spiele = f"<a href='{html.escape(ziel)}'>Live-Spiele</a>" if (ziel := menueziel("spiele")) else ""
    nav = f"<a href='/classroom#katalog'>Katalog</a>{spiele}"
    if user:
        from .classroom_ansichten import seitenwechsel
        nav = ""
        if "aria-label='Ansicht'" not in body and 'id="beamer"' not in body:
            route = request.url.path
            aktiv = next((key for path, key in [("auftraege", "auftraege"), ("spiele", "spiele"),
                          ("ansichten", "material"), ("kurs", "course"), ("gruppen", "gruppen"),
                                       ("diagnose", "lernstand")] if route.startswith("/classroom/" + path)), "")
            if "/erhebungen" in route:
                aktiv = "lernstand"
            konto = _lehrer(app.state.db, user)
            body = seitenwechsel(aktiv, len(list_auftraege(app.state.db, konto["id"])) if konto else None,
                                 views=app.state.settings.product == "classroom") + body
        from .rueckmeldungen import melde_link
        # Zahnrad: Verwaltung (Lehrer-Zugänge nur für Admins, Schüler-Zugänge = Aufträge/Beitrittscodes)
        zugaenge = "<a href='/classroom/plugins'>Plugins</a><a href='/classroom#auftraege'>Schüler-Zugänge</a>"
        if app.state.settings.product == "classroom":
            zugaenge = ("<a href='/classroom/blaetter'>Meine Arbeitsblätter</a>"
                        "<a href='/classroom/kopien'>Meine Folien</a>") + zugaenge
        db = app.state.db
        if _lehrer(db, user) and _lehrer(db, user)["rolle"] == "admin":
            zugaenge = "<a href='/classroom/lehrer'>Lehrer-Zugänge</a>" + zugaenge
        nav += ("<div class='menu'><button type='button' class='iconbtn' aria-haspopup='true'"
                f" aria-label='Verwaltung'>{ICON_ZAHNRAD}</button>"
                f"<div class='submenu'>{zugaenge}</div></div>")
        # ganz rechts: Account-Symbol mit Anmeldename, darunter Passwort ändern / Abmelden
        nav += _konto_menue(user, f"<a href='{html.escape(melde_link(request.url.path))}'>Problem melden</a>"
                                   "<a href='/classroom/konto'>Passwort ändern</a>")
    elif bereich := bereichskonten.konto(request, app):
        nav += _konto_menue(bereich[1])
    else:
        nav += "<a href='/classroom/login'>Lehrkraft-Login</a>"
    return ("<!doctype html><html lang='de'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{html.escape(title)} · Classroom</title>"
            f"<link rel='stylesheet' href='/classroom-katalog.css?v={asset_version()}'></head><body>"
            "<header class='top'><a class='brand' href='/classroom'>Classroom</a>"
            f"<nav>{nav}</nav></header><main class='wrap'>" + body + "</main></body></html>")


CR_LOGIN_FORM = """
      <div class="login">
        <h1>Classroom-Lehrkraft</h1>
        <form method="post" action="/classroom/login">
          <label><span>Benutzername</span>
            <input name="username" autocomplete="username" required autofocus></label>
          <label><span>Passwort</span>
            <input type="password" name="password" autocomplete="current-password" required></label>
          <p><button type="submit">Anmelden</button></p>
        </form>
      </div>"""

def _cr_set_session(resp, app, username: str) -> None:
    token = secrets.token_urlsafe(32)
    exp = datetime.now(timezone.utc) + timedelta(days=CR_SESSION_DAYS)
    _cr_sessions(app)[token] = {"user": _norm_user(username), "exp": exp}
    with app.state.db:
        app.state.db.execute("INSERT INTO classroom_sessions(token_hash, username, exp) VALUES (?,?,?)",
                             (_token_hash(token), _norm_user(username), exp.isoformat()))
    resp.set_cookie(CR_SESSION_COOKIE, token, httponly=True, samesite="lax", secure=True,
                    max_age=CR_SESSION_DAYS * 86400)


BREMSE = "classroom"      # Zweck der Zähler in anmeldebremse


def _zu_viele(warten: int) -> JSONResponse:
    return JSONResponse({"detail": "Zu viele Fehlversuche. Bitte warten."}, status_code=429,
                        headers={"Retry-After": str(warten)})


async def _body(request: Request):
    ctype = request.headers.get("content-type") or ""
    if "application/json" in ctype:
        try:
            daten = await request.json()
            return (daten if isinstance(daten, dict) else None), True
        except (ValueError, RecursionError):
            return None, True
    form = await request.form()
    return {k: form.get(k) for k in form.keys()}, False


def _zweiter_faktor(db, username, code):
    konto = _lehrer(db, username)
    if not konto or not konto['aktiv']:
        return False
    wert = str(code or '').strip().replace(' ', '')
    with db:
        if re.fullmatch('[a-f0-9]{20}', wert):
            return db.execute('DELETE FROM classroom_recovery WHERE lehrer_id=? AND digest=?',
                              (konto['id'], hashlib.sha256(wert.encode()).hexdigest())).rowcount == 1
        secret = _cr_secret(db, username)
        if not secret or not re.fullmatch('[0-9]{6}', wert):
            return False
        counter = totp.match(secret, wert)
        return counter is not None and db.execute(
            'UPDATE classroom_lehrer SET totp_counter=? WHERE id=? AND totp_counter<?',
            (counter, konto['id'], counter)).rowcount == 1


async def cr_login(request: Request, app):
    _sitzungen_bereinigen(app)
    db: sqlite3.Connection = app.state.db
    body, json_mode = await _body(request)
    if body is None:
        return JSONResponse({"detail": "Body ist kein JSON."}, status_code=400)
    username = _norm_user(str(body.get("username") or ""))
    password = str(body.get("password") or "")
    code = body.get("totp")
    lehrer = _lehrer(db, username)
    bereich = None if lehrer else bereichskonten.zugangsdaten(db, username)
    versuch = anmeldebremse.konto(app, request, BREMSE, username, lehrkraft=not bereich)
    if warten := versuch.wartezeit():
        return _zu_viele(warten)
    versuch.vorab()
    ziel = bereichskonten.BEREICHE.get(str(body.get("ziel") or ""), (None, "/classroom"))[1]
    if bereich:
        return await _bereich_login(request, app, username, password, bereich, json_mode, versuch)
    aktiv = bool(lehrer and lehrer["aktiv"])
    # Auch bei unbekannten und gesperrten Konten rechnen: Die Antwortzeit verrät sonst, wen es gibt.
    stimmt = await asyncio.to_thread(lambda: _check_pass(password, lehrer["passwort_hash"] if aktiv else _leerhash()))
    if not (aktiv and stimmt) or _lehrer(db, username) != lehrer:
        LOG.warning("classroom login fehlgeschlagen: user=%s",
                    re.sub(r"[\x00-\x1f\x7f]", "?", username or "?"))
        return JSONResponse({"detail": "Falscher Benutzername oder Passwort."}, status_code=401)
    secret = _cr_secret(db, username)
    if secret and code is None:
        token = secrets.token_urlsafe(24)
        if not hasattr(app.state, "cr_pending"):
            app.state.cr_pending = {}
        app.state.cr_pending[token] = {"user": username, "exp": datetime.now(timezone.utc) + timedelta(minutes=CR_PENDING_MINUTES),
                                       "versuche": CR_PENDING_VERSUCHE, "ziel": ziel}
        resp = JSONResponse({"pending": "2fa"}) if json_mode else RedirectResponse("/classroom/2fa", status_code=303)
        resp.set_cookie(CR_PENDING_COOKIE, token, httponly=True, samesite="lax", secure=True,
                        max_age=CR_PENDING_MINUTES * 60)
        return resp
    if secret:
        zweiter = anmeldebremse.zwei_faktor(app, request, BREMSE, username)
        if warten := zweiter.wartezeit():
            return _zu_viele(warten)
        if not _zweiter_faktor(db, username, code):
            zweiter.fehlschlag()
            return JSONResponse({"detail": "Falscher Code."}, status_code=401)
        zweiter.erfolg()
    versuch.erfolg()
    resp = JSONResponse({"ok": True, "user": username}) if json_mode else RedirectResponse(ziel, status_code=303)
    bereichskonten.abmelden(request, resp, db)
    _cr_set_session(resp, app, username)
    return resp


async def _bereich_login(request: Request, app, username, password, bereich, json_mode, versuch):
    db = app.state.db
    ident, passwort_hash = bereich
    if (not await asyncio.to_thread(_check_pass, password, passwort_hash)
            or bereichskonten.zugangsdaten(db, username) != bereich):
        LOG.warning("classroom login fehlgeschlagen: user=%s",
                    re.sub(r"[\x00-\x1f\x7f]", "?", username))
        return JSONResponse({"detail": "Falscher Benutzername oder Passwort."}, status_code=401)
    versuch.erfolg()
    ziel = bereichskonten.startseite(db, ident) or "/classroom"
    resp = JSONResponse({"ok": True, "user": username}) if json_mode else RedirectResponse(ziel, status_code=303)
    # Ein Bereichskonto ersetzt eine auf dem Gerät offene Lehrkraft-Anmeldung.
    _lehrer_abmelden(request, app, resp)
    bereichskonten.sitzung_setzen(resp, db, ident)
    return resp


def _angemeldet_ziel(request: Request, app, ziel: str | None) -> str | None:
    """Wohin mit jemandem, der schon angemeldet ist; None ohne gültige Anmeldung."""
    bereich_start = bereichskonten.BEREICHE.get(ziel or "", (None, None))[1]
    account = _lehrer(app.state.db, _cr_user(request, app) or "")
    if account and account["aktiv"]:
        return bereich_start or "/classroom"
    if konto := bereichskonten.konto(request, app):
        if bereich_start and bereichskonten.konto(request, app, ziel):
            return bereich_start
        return bereichskonten.startseite(app.state.db, konto[0]) or "/classroom"
    return None


def cr_login_page(request: Request, app) -> HTMLResponse:
    formular = CR_LOGIN_FORM
    ziel = request.query_params.get("ziel")
    if weiter := _angemeldet_ziel(request, app, ziel):
        return RedirectResponse(weiter, status_code=303)
    if ziel in bereichskonten.BEREICHE:
        formular = formular.replace("<p><button", f'<input type="hidden" name="ziel" value="{ziel}"><p><button')
    # no-store: Zurück im Browser darf nach dem Anmelden nicht wieder das Formular zeigen.
    return HTMLResponse(_cr_page("Anmelden", formular, request, app), headers={"Cache-Control": "no-store"})


def _cr_pending(request: Request, app) -> tuple[str, dict] | None:
    token = request.cookies.get(CR_PENDING_COOKIE) or ""
    p = getattr(app.state, "cr_pending", {}).get(token)
    if not p or p["exp"] < datetime.now(timezone.utc):
        return None
    return token, p


def cr_2fa_page(request: Request, app) -> HTMLResponse:
    if not _cr_pending(request, app):
        return RedirectResponse("/classroom/login", status_code=303)
    form = """
      <div class="login"><h1>Bestätigungscode</h1>
        <form method="post" action="/classroom/2fa">
          <label><span>Authenticator- oder Wiederherstellungscode</span>
            <input name="code" autocomplete="one-time-code" maxlength="20" required autofocus></label>
          <p><button type="submit">Bestätigen</button></p>
        </form></div>"""
    return HTMLResponse(_cr_page("Zwei-Faktor", form, request, app))


async def cr_2fa(request: Request, app):
    form = await request.form()
    pend = _cr_pending(request, app)
    if not pend:
        return RedirectResponse("/classroom/login", status_code=303)
    token, p = pend
    zweiter = anmeldebremse.zwei_faktor(app, request, BREMSE, p["user"])
    if warten := zweiter.wartezeit():
        text = f"Zu viele falsche Codes. Bitte {math.ceil(warten / 60)} Minuten warten."
        return HTMLResponse(_cr_page("Zwei-Faktor", f"<p class='fehler'>{text}</p>", request, app), status_code=429,
                            headers={"Retry-After": str(warten)})
    if p["versuche"] <= 0 or not _zweiter_faktor(app.state.db, p["user"], form.get("code")):
        p["versuche"] -= 1
        zweiter.fehlschlag()
        return HTMLResponse(_cr_page("Zwei-Faktor", "<p class='fehler'>Falscher Code.</p>", request, app), status_code=401)
    app.state.cr_pending.pop(token, None)
    zweiter.erfolg()
    anmeldebremse.konto(app, request, BREMSE, p["user"]).erfolg()
    resp = RedirectResponse(p.get("ziel", "/classroom"), status_code=303)
    bereichskonten.abmelden(request, resp, app.state.db)
    resp.delete_cookie(CR_PENDING_COOKIE)
    _cr_set_session(resp, app, p["user"])
    return resp


def cr_einrichten_page(request: Request, app) -> HTMLResponse:
    user = _cr_user(request, app)
    denied = _cr_require(request, app)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    if _cr_secret(db, user):
        body = """<p>Zwei-Faktor ist aktiv. Neue Einmalcodes ersetzen alle bisherigen.</p>
            <form method="post" action="/classroom/2fa/einrichten">
              <label>Aktueller Authenticator-Code <input name="code" inputmode="numeric"
                autocomplete="one-time-code" pattern="[0-9 ]{6,7}" required></label>
              <button name="erneuern" value="ja">Einmalcodes erneuern</button>
            </form>"""
        return HTMLResponse(_cr_page('Zwei-Faktor', body, request, app))
    secret = totp.new_secret()
    session = _cr_session(app, request.cookies[CR_SESSION_COOKIE])
    session['setup'] = (secret, time.time() + 600)
    body = f"""
      <h1>Zwei-Faktor für {html.escape(user)}</h1>
      <p>Secret in die Authenticator-App eintragen (Base32):</p>
      <p class='code-anzeige'><code>{html.escape(secret)}</code></p>
      <form method='post' action='/classroom/2fa/einrichten'>
        <label><span>Aktueller Code zum Bestätigen</span>
          <input name='code' inputmode='numeric' autocomplete='one-time-code' pattern='[0-9 ]{{6,7}}' maxlength='7' required></label>
        <p><button type='submit'>Aktivieren</button></p>
      </form>"""
    return HTMLResponse(_cr_page("Zwei-Faktor", body, request, app), headers={'Cache-Control': 'no-store'})


async def cr_einrichten(request: Request, app) -> HTMLResponse:
    user = _cr_user(request, app)
    denied = _cr_require(request, app)
    if denied:
        return denied
    form = await request.form()
    db = app.state.db
    session = _cr_session(app, request.cookies[CR_SESSION_COOKIE])
    secret, ende = session.get('setup', ('', 0))
    code = str(form.get('code') or '').replace(' ', '')
    aktiv = bool(_cr_secret(db, user))
    counter = None
    if aktiv:
        zweiter = anmeldebremse.zwei_faktor(app, request, BREMSE, user)
        if warten := zweiter.wartezeit():
            return _zu_viele(warten)
        gueltig = (form.get('erneuern') == 'ja' and re.fullmatch('[0-9]{6}', code)
                   and _zweiter_faktor(db, user, code))
        zweiter.erfolg() if gueltig else zweiter.fehlschlag()
    else:
        if ende > time.time() and re.fullmatch('[0-9]{6}', code):
            counter = totp.match(secret, code)
        gueltig = counter is not None
    if not gueltig:
        return HTMLResponse(_cr_page("Zwei-Faktor", "<p class='fehler'>Falscher Code.</p>", request, app),
                            status_code=401)
    ersatz = [secrets.token_hex(10) for _ in range(8)]
    with db:
        if not aktiv:
            db.execute('INSERT INTO teacher_settings(key,value) VALUES (?,?)', (_totp_key(user), secret))
            db.execute('UPDATE classroom_lehrer SET totp_counter=? WHERE id=?', (counter, request.state.lehrer_id))
        db.execute('DELETE FROM classroom_recovery WHERE lehrer_id=?', (request.state.lehrer_id,))
        db.executemany('INSERT INTO classroom_recovery(lehrer_id,digest) VALUES (?,?)',
                       [(request.state.lehrer_id, hashlib.sha256(code.encode()).hexdigest()) for code in ersatz])
    session.pop('setup', None)
    _sitzungen_bereinigen(app, user, request.cookies[CR_SESSION_COOKIE])
    body = '<p>Zwei-Faktor ist aktiv. Einmalcodes jetzt sicher aufbewahren:</p><pre>' + '\n'.join(ersatz) + '</pre>'
    return HTMLResponse(_cr_page('Zwei-Faktor', body, request, app), headers={'Cache-Control': 'no-store'})


def cr_logout(request: Request, app) -> HTMLResponse:
    resp = RedirectResponse("/classroom", status_code=303)
    bereichskonten.abmelden(request, resp, app.state.db)
    _lehrer_abmelden(request, app, resp)
    return resp


def _lehrer_abmelden(request: Request, app, resp) -> None:
    token = request.cookies.get(CR_SESSION_COOKIE) or ""
    _cr_sessions(app).pop(token, None)
    with app.state.db:
        app.state.db.execute("DELETE FROM classroom_sessions WHERE token_hash = ?", (_token_hash(token),))
    resp.delete_cookie(CR_SESSION_COOKIE, path="/")
    for abmelden in app.state.erweiterung.abmelden:
        abmelden(resp)


# ---------------------------------------------------------------- Konto / Einladungen

CR_KONTO_FORM = """
      <a href="/classroom/2fa/einrichten">Zwei-Faktor-Anmeldung einrichten</a>
      <div class="login"><h1>Passwort ändern</h1>
        <form method="post" action="/classroom/konto">
          <label><span>Altes Passwort</span>
            <input type="password" name="alt" autocomplete="current-password" required></label>
          <label><span>Neues Passwort (min. 8 Zeichen)</span>
            <input type="password" name="neu" autocomplete="new-password" minlength="8" required></label>
          <label><span>Neues Passwort wiederholen</span>
            <input type="password" name="neu2" autocomplete="new-password" minlength="8" required></label>
          <p><button type="submit">Speichern</button></p>
        </form></div>"""


def cr_konto_page(request: Request, app) -> HTMLResponse:
    denied = _cr_require(request, app)
    if denied:
        return denied
    return HTMLResponse(_cr_page("Konto", CR_KONTO_FORM, request, app))


async def cr_konto(request: Request, app) -> HTMLResponse:
    user = _cr_user(request, app)
    denied = _cr_require(request, app)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    form = await request.form()
    lehrer = _lehrer(db, user)
    neu, neu2, alt = str(form.get("neu") or ""), str(form.get("neu2") or ""), str(form.get("alt") or "")
    if not await asyncio.to_thread(_check_pass, alt, lehrer["passwort_hash"]):
        return HTMLResponse(_cr_page("Konto", CR_KONTO_FORM + "<p class='fehler'>Altes Passwort falsch.</p>",
                                     request, app), status_code=401)
    if len(neu) < MIN_PASSWORT or len(neu.encode()) > 72 or neu != neu2:
        return HTMLResponse(_cr_page("Konto", CR_KONTO_FORM + f"<p class='fehler'>Neues Passwort: mindestens {MIN_PASSWORT} Zeichen, höchstens 72 UTF-8-Bytes und identisch wiederholen.</p>",
                                     request, app), status_code=400)
    passwort_hash = await asyncio.to_thread(_hash_pass, neu)
    with db:
        cur = db.execute("UPDATE classroom_lehrer SET passwort_hash = ? WHERE username = ? AND aktiv=1 AND passwort_hash=?",
                         (passwort_hash, user, lehrer['passwort_hash']))
    if not cur.rowcount:
        return HTMLResponse('Konto geändert. Bitte erneut anmelden.', status_code=409)
    _sitzungen_bereinigen(app, user, request.cookies[CR_SESSION_COOKIE])
    LOG.info("classroom passwort geändert: %s", user)
    return HTMLResponse(_cr_page("Konto", "<p>Passwort geändert.</p>", request, app))


def cr_lehrer_page(request: Request, app) -> HTMLResponse:
    user = _cr_user(request, app)
    denied = _cr_require(request, app)
    if denied:
        return denied
    if not _lehrer(app.state.db, user) or _lehrer(app.state.db, user)["rolle"] != "admin":
        return HTMLResponse(_cr_page("Lehrer", "<p>Nur Admins dürfen Lehrkräfte verwalten.</p>",
                                     request, app), status_code=403)
    rows = "".join(
        f"<tr><td>{html.escape(l['username'])}</td><td>{html.escape(l['rolle'])}</td>"
        f"<td>{'aktiv' if l['aktiv'] else 'gesperrt'}</td><td>{l['created'][:10]}</td>"
        + (f"<td><form method='post' action='/classroom/lehrer/{l['id']}/loeschen' class='inline'>"
           f"<button type='submit'>entfernen</button></form></td>" if l["username"] != user else "<td></td>")
        + "</tr>" for l in _lehrer_alle(app.state.db))
    body = f"""
      <h1>Lehrkräfte</h1>
      <table class='liste'><thead><tr><th>Benutzername</th><th>Rolle</th><th>Status</th><th>seit</th><th></th></tr></thead>
      <tbody>{rows}</tbody></table>
      <h2>Einladen</h2>
      <form method='post' action='/classroom/lehrer/einladen'>
        <label><span>Benutzername der neuen Lehrkraft</span>
          <input name='username' pattern='[A-Za-z0-9_.\\-]{{2,32}}' required></label>
        <label><span>Rolle</span><select name='rolle'><option value='lehrer'>Lehrkraft</option>
          <option value='admin'>Admin</option></select></label>
        <p><button type='submit'>Einladung erzeugen</button></p>
      </form>
      <p class='hinweis'>Die Einladung ist ein Einmal-Link (24 h gültig); die Lehrkraft setzt darüber ihr Passwort.</p>"""
    body += bereichskonten.verwaltung(app.state.db)
    return HTMLResponse(_cr_page("Lehrkräfte", body, request, app))


async def cr_einladen(request: Request, app) -> HTMLResponse:
    user = _cr_user(request, app)
    denied = _cr_require(request, app)
    if denied:
        return denied
    if not _lehrer(app.state.db, user) or _lehrer(app.state.db, user)["rolle"] != "admin":
        return HTMLResponse(_cr_page("Lehrer", "<p>Nur Admins dürfen einladen.</p>", request, app),
                            status_code=403)
    db: sqlite3.Connection = app.state.db
    settings: Settings = app.state.settings
    form = await request.form()
    username = _norm_user(str(form.get("username") or ""))
    rolle = str(form.get("rolle") or "lehrer")
    if rolle not in ("admin", "lehrer"):
        rolle = "lehrer"
    if (not USERNAME_RE.fullmatch(username) or _lehrer(db, username)
            or bereichskonten.zugangsdaten(db, username)):
        return HTMLResponse(_cr_page("Lehrer", "<p class='fehler'>Benutzername ungültig oder schon vergeben.</p>",
                                     request, app), status_code=400)
    token = secrets.token_urlsafe(24)
    expires = (date.today() + timedelta(days=1)).isoformat()
    with db:
        db.execute("INSERT INTO classroom_einladungen(token_hash, username, rolle, expires, created)"
                   " VALUES (?,?,?,?,?)",
                   (hashlib.sha256((token + "\x1f" + settings.code_pepper).encode()).hexdigest(),
                    username, rolle, expires, datetime.now(timezone.utc).isoformat(timespec="seconds")))
    link = f"/classroom/einladung/{token}"
    LOG.info("classroom einladung: %s als %s von %s", username, rolle, user)
    body = f"<h1>Einladung für {html.escape(username)}</h1><p>Einmal-Link (24 h):</p>" \
           f"<p class='code-anzeige'><code>{html.escape(link)}</code></p>" \
           "<p><a href='/classroom/lehrer'>Zurück</a></p>"
    return HTMLResponse(_cr_page("Einladung", body, request, app))


def _einladung(db: sqlite3.Connection, settings: Settings, token: str) -> dict | None:
    row = db.execute("SELECT id, username, rolle, expires, used FROM classroom_einladungen WHERE token_hash = ?",
                     (hashlib.sha256((token + "\x1f" + settings.code_pepper).encode()).hexdigest(),)).fetchone()
    if not row or row[4] or row[3] < date.today().isoformat():
        return None
    return {"id": row[0], "username": row[1], "rolle": row[2]}


CR_EINLADUNG_FORM = """
      <div class="login"><h1>Passwort setzen</h1>
        <form method="post">
          <label><span>Benutzername</span><input value="{user}" disabled></label>
          <label><span>Passwort (min. 8 Zeichen)</span>
            <input type="password" name="password" autocomplete="new-password" minlength="8" required autofocus></label>
          <label><span>Passwort wiederholen</span>
            <input type="password" name="password2" autocomplete="new-password" minlength="8" required></label>
          <p><button type="submit">Konto aktivieren</button></p>
        </form></div>"""


def cr_einladung_page(request: Request, app, token: str) -> HTMLResponse:
    ein = _einladung(app.state.db, app.state.settings, token)
    if not ein:
        return HTMLResponse(_cr_page("Einladung", "<p class='fehler'>Einladung ungültig oder abgelaufen.</p>",
                                     request, app), status_code=404)
    return HTMLResponse(_cr_page("Einladung", CR_EINLADUNG_FORM.replace("{user}", html.escape(ein["username"])),
                                 request, app))


async def cr_einladung_post(request: Request, app, token: str) -> HTMLResponse:
    db: sqlite3.Connection = app.state.db
    ein = _einladung(db, app.state.settings, token)
    if not ein:
        return HTMLResponse(_cr_page("Einladung", "<p class='fehler'>Einladung ungültig oder abgelaufen.</p>",
                                     request, app), status_code=404)
    form = await request.form()
    password, password2 = str(form.get("password") or ""), str(form.get("password2") or "")
    if len(password) < MIN_PASSWORT or len(password.encode()) > 72 or password != password2:
        return HTMLResponse(_cr_page("Einladung", CR_EINLADUNG_FORM.replace("{user}", html.escape(ein["username"]))
                                     + f"<p class='fehler'>Passwort: mindestens {MIN_PASSWORT} Zeichen, höchstens 72 UTF-8-Bytes und identisch wiederholen.</p>",
                                     request, app), status_code=400)
    passwort_hash = await asyncio.to_thread(_hash_pass, password)
    if (_lehrer(db, ein["username"]) or bereichskonten.zugangsdaten(db, ein["username"])) or not _einladung(db, app.state.settings, token):
        return HTMLResponse(_cr_page("Einladung", "<p class='fehler'>Konto existiert bereits.</p>",
                                     request, app), status_code=409)
    with db:
        db.execute("INSERT INTO classroom_lehrer(username, passwort_hash, rolle, created, aktiv) VALUES (?,?,?,?,1)",
                   (ein["username"], passwort_hash, ein["rolle"],
                    datetime.now(timezone.utc).isoformat(timespec="seconds")))
        db.execute("UPDATE classroom_einladungen SET used = 1 WHERE id = ?", (ein["id"],))
    LOG.info("classroom einladung eingelöst: %s (%s)", ein["username"], ein["rolle"])
    resp = RedirectResponse("/classroom/login", status_code=303)
    return resp


async def cr_lehrer_loeschen(request: Request, app, lehrer_id: int) -> HTMLResponse:
    user = _cr_user(request, app)
    denied = _cr_require(request, app)
    if denied:
        return denied
    db: sqlite3.Connection = app.state.db
    if not _lehrer(db, user) or _lehrer(db, user)["rolle"] != "admin":
        return HTMLResponse(_cr_page("Lehrer", "<p>Nur Admins.</p>", request, app), status_code=403)
    ziel = db.execute("SELECT username, rolle FROM classroom_lehrer WHERE id = ?", (lehrer_id,)).fetchone()
    if not ziel:
        return RedirectResponse("/classroom/lehrer", status_code=303)
    if ziel[0] == user:
        return HTMLResponse(_cr_page("Lehrer", "<p class='fehler'>Sich selbst kann man nicht entfernen.</p>",
                                     request, app), status_code=400)
    if ziel[1] == "admin" and _anzahl_admins(db) <= 1:
        return HTMLResponse(_cr_page("Lehrer", "<p class='fehler'>Der letzte Admin bleibt.</p>",
                                     request, app), status_code=400)
    with db:
        db.execute("UPDATE classroom_lehrer SET aktiv = 0 WHERE id = ?", (lehrer_id,))
    _sitzungen_bereinigen(app, ziel[0])
    LOG.info("classroom lehrer gesperrt: %s (durch %s)", ziel[0], user)
    return RedirectResponse("/classroom/lehrer", status_code=303)
