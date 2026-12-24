"""Konten, die nur einzelne Bereiche öffnen (z. B. ein gemeinsames Lernstand-Konto).

Sie haben eigene Tabellen, ein eigenes Cookie und keine Lehrkraftrechte. Ein neuer Bereich
braucht einen Eintrag in BEREICHE und ``verlangen`` an seinen Routen.
"""

import asyncio
import hashlib
import html
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from classroom_core.classroom_basis import LOG

# Recht -> (Bezeichnung, Startseite)
BEREICHE = {"lernstand": ("Lernstandserhebung", "/classroom/lernstand/")}
COOKIE = "om_cr_bereich"
TAGE = 30


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def konto(request: Request, app, recht: str | None = None):
    """(id, username) des angemeldeten Bereichskontos, optional nur mit diesem Recht."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return app.state.db.execute(
        """SELECT k.id,k.username FROM classroom_bereichssitzungen s
           JOIN classroom_bereichskonten k ON k.id=s.konto
           WHERE s.token_hash=? AND s.exp>? AND (? IS NULL OR EXISTS
                 (SELECT 1 FROM classroom_bereichsrechte r WHERE r.konto=k.id AND r.recht=?))""",
        (_hash(token), datetime.now(timezone.utc).isoformat(), recht, recht)).fetchone()


def verlangen(request: Request, app, recht: str):
    """None für Lehrkräfte und Bereichskonten mit ``recht``, sonst die Ablehnung."""
    from .classroom_konten import _cr_require
    if konto(request, app, recht):
        return None
    abgelehnt = _cr_require(request, app)
    if abgelehnt is None:
        return None
    if request.method == "GET":
        return RedirectResponse(f"/classroom/login?ziel={recht}", status_code=303)
    return abgelehnt


def startseite(db, ident: int) -> str | None:
    for (recht,) in db.execute("SELECT recht FROM classroom_bereichsrechte WHERE konto=? ORDER BY recht", (ident,)):
        if recht in BEREICHE:
            return BEREICHE[recht][1]
    return None


def zugangsdaten(db, username: str):
    return db.execute("SELECT id,passwort_hash FROM classroom_bereichskonten WHERE username=?",
                      (username,)).fetchone()


def sitzung_setzen(resp, db, ident: int) -> None:
    token = secrets.token_urlsafe(32)
    jetzt = datetime.now(timezone.utc)
    with db:
        db.execute("DELETE FROM classroom_bereichssitzungen WHERE exp<=?", (jetzt.isoformat(),))
        db.execute("INSERT INTO classroom_bereichssitzungen(token_hash,konto,exp) VALUES(?,?,?)",
                   (_hash(token), ident, (jetzt + timedelta(days=TAGE)).isoformat()))
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=True, max_age=TAGE * 86400)


def abmelden(request: Request, resp, db) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        with db:
            db.execute("DELETE FROM classroom_bereichssitzungen WHERE token_hash=?", (_hash(token),))
        resp.delete_cookie(COOKIE, path="/")


# ---------------------------------------------------------------- Verwaltung durch Admins

def verwaltung(db) -> str:
    rechte = {}
    for ident, recht in db.execute("SELECT konto,recht FROM classroom_bereichsrechte ORDER BY recht"):
        rechte.setdefault(ident, []).append(BEREICHE.get(recht, (recht,))[0])
    zeilen = "".join(
        f"<tr><td>{html.escape(name)}</td><td>{html.escape(', '.join(rechte.get(ident, [])))}</td>"
        f"<td>{created[:10]}</td><td><form method='post' class='inline' "
        f"action='/classroom/lehrer/bereichskonten/{ident}/loeschen'><button>entfernen</button></form></td></tr>"
        for ident, name, created in db.execute(
            "SELECT id,username,created FROM classroom_bereichskonten ORDER BY username"))
    haken = "".join(f"<label><input type='checkbox' name='recht' value='{recht}' checked> {titel}</label>"
                    for recht, (titel, _) in BEREICHE.items())
    tabelle = ("<table class='liste'><thead><tr><th>Benutzername</th><th>Berechtigt für</th><th>seit</th>"
               f"<th></th></tr></thead><tbody>{zeilen}</tbody></table>") if zeilen else ""
    return f"""<h2>Bereichskonten</h2>
      <p class='hinweis'>Nur für die angekreuzten Bereiche, ohne Lerngruppen und Schülerdaten. Ein vorhandenes
      Bereichskonto bekommt beim erneuten Speichern das neue Passwort, offene Anmeldungen enden.</p>{tabelle}
      <form method='post' action='/classroom/lehrer/bereichskonten' autocomplete='off'>
        <label><span>Benutzername</span><input name='username' pattern='[A-Za-z0-9_.\\-]{{2,32}}' required></label>
        <label><span>Passwort (min. 8 Zeichen)</span>
          <input type='password' name='password' autocomplete='new-password' minlength='8' required></label>
        <fieldset><legend>Berechtigungen</legend>{haken}</fieldset>
        <p><button type='submit'>Bereichskonto speichern</button></p>
      </form>"""


def _nur_admin(request: Request, app):
    from .classroom_konten import _cr_require, _cr_user, _lehrer
    if abgelehnt := _cr_require(request, app):
        return abgelehnt
    if _lehrer(app.state.db, _cr_user(request, app))["rolle"] != "admin":
        return HTMLResponse("Nur Admins.", status_code=403)
    return None


def registrieren(app) -> None:
    from .classroom_konten import (MIN_PASSWORT, USERNAME_RE, _cr_page, _hash_pass, _lehrer,
                                   _norm_user)

    @app.post("/classroom/lehrer/bereichskonten")
    async def speichern(request: Request):
        if abgelehnt := _nur_admin(request, app):
            return abgelehnt
        db = app.state.db
        form = await request.form(max_files=0)
        username = _norm_user(str(form.get("username") or ""))
        passwort = str(form.get("password") or "")
        rechte = set(form.getlist("recht"))
        fehler = None
        if not USERNAME_RE.fullmatch(username) or _lehrer(db, username):
            fehler = "Benutzername ungültig oder schon für eine Lehrkraft vergeben."
        elif len(passwort) < MIN_PASSWORT or len(passwort.encode()) > 72:
            fehler = f"Passwort: mindestens {MIN_PASSWORT} Zeichen, höchstens 72 UTF-8-Bytes."
        elif not rechte or rechte - set(BEREICHE):
            fehler = "Mindestens eine Berechtigung wählen."
        if fehler:
            return HTMLResponse(_cr_page("Lehrkräfte", f"<p class='fehler'>{fehler}</p>"
                                         "<a href='/classroom/lehrer'>Zurück</a>", request, app), status_code=400)
        passwort_hash = await asyncio.to_thread(_hash_pass, passwort)
        with db:
            db.execute("""INSERT INTO classroom_bereichskonten(username,passwort_hash,created) VALUES(?,?,?)
                ON CONFLICT(username) DO UPDATE SET passwort_hash=excluded.passwort_hash""",
                       (username, passwort_hash, datetime.now(timezone.utc).isoformat(timespec="seconds")))
            ident = zugangsdaten(db, username)[0]
            db.execute("DELETE FROM classroom_bereichssitzungen WHERE konto=?", (ident,))
            db.execute("DELETE FROM classroom_bereichsrechte WHERE konto=?", (ident,))
            db.executemany("INSERT INTO classroom_bereichsrechte(konto,recht) VALUES(?,?)",
                           [(ident, recht) for recht in rechte])
        LOG.info("classroom bereichskonto gespeichert: %s (%s)", username, ",".join(sorted(rechte)))
        return RedirectResponse("/classroom/lehrer", status_code=303)

    @app.post("/classroom/lehrer/bereichskonten/{ident}/loeschen")
    async def loeschen(request: Request, ident: int):
        if abgelehnt := _nur_admin(request, app):
            return abgelehnt
        if not 0 < ident < 2**63:
            return JSONResponse({"detail": "Nicht gefunden."}, status_code=404)
        with app.state.db:
            app.state.db.execute("DELETE FROM classroom_bereichskonten WHERE id=?", (ident,))
        return RedirectResponse("/classroom/lehrer", status_code=303)
