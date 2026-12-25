"""Rechte einer Materialsammlung: Schülercodes und Zugriff anderer Lehrkräfte.

Codes gehören zur Sammlung. Lesezugriff zeigt sie, Schreibzugriff (Recht „publish“) legt neue
an. Löschen darf nur, wer den Code angelegt hat, oder ein Admin. Codes ohne bekannten Autor
(Lehrkraft-Dashboard, Moodle, ältere) löschen nur Admins. Freigaben vergeben nur Admins.
"""
import re
import secrets
from datetime import date
from html import escape as e

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core import admin
from classroom_core.classroom_basis import KLASSE_RE, LOG
from classroom_core.codes import hash_code
from classroom_core.view_store import is_admin, permitted

from .classroom_konten import _cr_page, _cr_require
from .unterricht import bereich

BASIS = "/classroom/ansichten/rechte"
# „manage“ wird nicht mehr neu vergeben, bestehende Freigaben bleiben gültig.
RECHTE = {"read": "Lesen", "manage": "Schreiben ohne Veröffentlichen", "publish": "Schreiben", "none": "Entziehen"}
_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")
_MERKEN = 200


def schema(db) -> None:
    """Wer einen Code angelegt hat. Verschwindet mit dem Code, damit neue Codes nichts erben."""
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS classroom_code_autoren (
            code_id INTEGER PRIMARY KEY REFERENCES codes(id) ON DELETE CASCADE,
            lehrer_id INTEGER NOT NULL REFERENCES classroom_lehrer(id) ON DELETE CASCADE)""")


def _pruefen(request, app, scope, recht):
    if app.state.settings.product != "classroom":
        return HTMLResponse("Nicht gefunden.", status_code=404)
    if denied := _cr_require(request, app):
        return denied
    if not KLASSE_RE.fullmatch(scope) or not permitted(
            app.state.db, request.state.lehrer_id, "material", scope, recht):
        return HTMLResponse("Nicht gefunden.", status_code=404)
    schema(app.state.db)  # hier statt beim Start: auch online-material bindet diese Seiten ein
    return None


def _codes(db, owner, scope, schreiben):
    alle_loeschen = is_admin(db, owner)
    rows = db.execute("""SELECT c.id,c.label,c.lerngruppe,c.kind,c.expires,a.lehrer_id,l.username
        FROM codes c LEFT JOIN classroom_code_autoren a ON a.code_id=c.id
        LEFT JOIN classroom_lehrer l ON l.id=a.lehrer_id
        WHERE c.klasse=? AND c.revoked=0 ORDER BY c.lerngruppe,c.id""", (scope,)).fetchall()
    zeilen = ""
    for ident, label, gruppe, art, ablauf, autor, name in rows:
        loeschen = (f"<details class='gefahr'><summary>Entfernen</summary>"
                    f"<p>Sperrt den Code und löscht sofort alle seine Lerndaten.</p>"
                    f"<form method='post' action='{BASIS}/{scope}/codes/{ident}/entfernen'>"
                    f"<button>Code {e(label)} endgültig entfernen</button></form></details>"
                    if alle_loeschen or autor == owner else "")
        zeilen += (f"<tr><td>{e(label)}</td><td>{e(gruppe)}</td>"
                   f"<td>{'Klassencode' if art == 'klasse' else 'Einzelcode'}</td><td>{e(ablauf)}</td>"
                   f"<td>{e(name or '–')}</td><td>{loeschen}</td></tr>")
    tabelle = ("<div class='tablewrap'><table><tr><th>Code</th><th>Lerngruppe</th><th>Art</th>"
               f"<th>Gültig bis</th><th>Autor</th><th></th></tr>{zeilen}</table></div>"
               "<p class='hinweis'>Entfernen können nur der Autor eines Codes und Admins.</p>"
               ) if zeilen else "<p>Noch keine Codes.</p>"
    if not schreiben:
        return tabelle + "<p class='hinweis'>Neue Codes erzeugt, wer Schreibzugriff hat.</p>"
    return tabelle + f"""<h3>Neue Codes</h3>
      <form method="post" action="{BASIS}/{scope}/codes" class="view-form">
        <input type="hidden" name="vorgang" value="{secrets.token_urlsafe(16)}">
        <label>Art <select name="kind"><option value="einzeln">Einzelcodes (je Kind einer)</option>
          <option value="klasse">Klassencode (einer für alle)</option></select></label>
        <label>Lerngruppe <input name="lerngruppe" maxlength="32" required></label>
        <label>Anzahl (nur Einzelcodes) <input type="number" name="count" min="1" max="500" value="30"></label>
        <label>Gültig bis <input type="date" name="expires" min="{date.today().isoformat()}">
          <small>leer: Ende des Schuljahrs</small></label>
        <button>Codes erzeugen</button></form>"""


def _lehrkraefte(db, owner, scope):
    verwalten = is_admin(db, owner)
    rows = db.execute("""SELECT l.username,a.permission,l.aktiv FROM classroom_view_access a
        JOIN classroom_lehrer l ON l.id=a.lehrer_id
        WHERE a.kind='material' AND a.scope=? AND (? OR l.id=?) ORDER BY l.username""",
                      (scope, verwalten, owner)).fetchall()
    liste = ""
    for name, recht, aktiv in rows:
        entziehen = (f" <form method='post' action='{BASIS}' class='inline'>"
                     f"<input type='hidden' name='scope' value='{scope}'>"
                     f"<input type='hidden' name='username' value='{e(name)}'>"
                     f"<button name='permission' value='none' aria-label='Freigabe für {e(name)} entziehen'>"
                     "Entziehen</button></form>") if verwalten else ""
        liste += f"<li>{e(name)} · {RECHTE[recht]}{'' if aktiv else ' · deaktiviert'}{entziehen}</li>"
    text = f"<ul>{liste}</ul>" if liste else "<p>Keine einzelnen Freigaben. Admins haben immer alle Rechte.</p>"
    if not verwalten:
        return text + "<p class='hinweis'>Freigaben ändern Admins.</p>"
    namen = "".join(f"<option>{e(name)}</option>" for name, in db.execute(
        "SELECT username FROM classroom_lehrer WHERE rolle='lehrer' AND aktiv=1 ORDER BY username"))
    wahl = "<option value='' selected disabled>Bitte wählen</option>"
    formular = (f"<form method='post' action='{BASIS}' class='view-form'>"
                f"<input type='hidden' name='scope' value='{scope}'>"
                f"<label>Lehrkraft <select name='username' required>{wahl}{namen}</select></label>"
                f"<label>Recht <select name='permission' required>{wahl}"
                "<option value='read'>Lesen</option><option value='publish'>Schreiben</option></select></label>"
                "<p class='hinweis'>Lesen: Ansichten und Codes sehen. Schreiben: Ansicht bearbeiten und "
                "veröffentlichen, Codes erzeugen. Ein Wechsel zu Lesen zieht die Veröffentlichung zurück.</p>"
                "<button>Freigabe speichern</button></form>") if namen else ""
    return text + formular + "<p><a href='/classroom/lehrer'>Zugangsdaten für neue Lehrkräfte anlegen</a></p>"


def _seite(request, app, scope, meldung="", status=200):
    db, owner = app.state.db, request.state.lehrer_id
    schreiben = permitted(db, owner, "material", scope, "publish")
    body = (f"<p><a href='/classroom/ansichten'>← Material</a></p><h1>Rechte · {bereich(scope)}</h1>{meldung}"
            f"<h2>Schülercodes</h2>{_codes(db, owner, scope, schreiben)}"
            f"<h2>Lehrkräfte</h2>{_lehrkraefte(db, owner, scope)}")
    return HTMLResponse(_cr_page(f"Rechte · {bereich(scope)}", body, request, app), status_code=status,
                        headers={"Cache-Control": "no-store"})


def registrieren(app) -> None:
    # (Lehrkraft, Vorgang) -> (Bereich, Lerngruppe, Codes); verhindert doppeltes Anlegen beim Neuladen.
    erzeugt = {}

    @app.get(BASIS)
    async def _rechte_waehlen(request: Request, scope: str = ""):
        return _pruefen(request, app, scope, "read") or RedirectResponse(f"{BASIS}/{scope}", status_code=303)

    @app.get(BASIS + "/{scope}")
    async def _rechte_seite(request: Request, scope: str, neu: str = ""):
        if denied := _pruefen(request, app, scope, "read"):
            return denied
        meldung = ""
        eintrag = erzeugt.get((request.state.lehrer_id, neu))
        if eintrag and eintrag[0] == scope and permitted(
                app.state.db, request.state.lehrer_id, "material", scope, "publish"):
            liste = "".join(f"<li><code>{e(code)}</code></li>" for code in eintrag[2])
            meldung = (f"<h2>Neue Codes für {e(eintrag[1])}</h2>"
                       f"<p>Jetzt notieren oder drucken.</p><ul>{liste}</ul>")
        return _seite(request, app, scope, meldung)

    @app.post(BASIS + "/{scope}/codes")
    async def _codes_anlegen(request: Request, scope: str):
        if denied := _pruefen(request, app, scope, "publish"):
            return denied
        form = await request.form()
        owner, vorgang = request.state.lehrer_id, str(form.get("vorgang") or "")
        fehler = _seite(request, app, scope, "<p class='fehler'>Bitte Lerngruppe, Anzahl (1–500) und Datum "
                                             "(ab heute) prüfen.</p>", 400)
        if not _TOKEN.fullmatch(vorgang):
            return fehler
        ziel = RedirectResponse(f"{BASIS}/{scope}?neu={vorgang}", status_code=303)
        # Ab hier kein await: Ein zweites Absenden kann nicht dazwischenkommen.
        if (owner, vorgang) in erzeugt:
            return ziel
        kind = "klasse" if form.get("kind") == "klasse" else "einzeln"
        ablauf = str(form.get("expires") or "")
        try:
            if ablauf and date.fromisoformat(ablauf) < date.today():
                return fehler
            neu = admin.create_codes_for(
                app.state.settings, app.state.db, klasse=scope, lerngruppe=form.get("lerngruppe"),
                count=1 if kind == "klasse" else int(str(form.get("count") or "")),
                expires=ablauf, kind=kind)
        except ValueError:
            return fehler
        db = app.state.db
        with db:
            for code in neu["codes"]:
                db.execute("INSERT INTO classroom_code_autoren(code_id,lehrer_id) SELECT id,? FROM codes "
                           "WHERE hash=?", (owner, hash_code(code, app.state.settings.code_pepper)))
        erzeugt[owner, vorgang] = (scope, neu["lerngruppe"], neu["codes"])
        while len(erzeugt) > _MERKEN:
            erzeugt.pop(next(iter(erzeugt)))
        LOG.info("classroom codes erzeugt: lehrkraft=%s bereich=%s art=%s anzahl=%s",
                 owner, scope, kind, len(neu["codes"]))
        return ziel

    @app.post(BASIS + "/{scope}/codes/{code_id}/entfernen")
    async def _code_entfernen(request: Request, scope: str, code_id: int):
        if denied := _pruefen(request, app, scope, "read"):
            return denied
        db, owner = app.state.db, request.state.lehrer_id
        row = db.execute("""SELECT a.lehrer_id FROM codes c LEFT JOIN classroom_code_autoren a
            ON a.code_id=c.id WHERE c.id=? AND c.klasse=?""",
                         (code_id, scope)).fetchone() if 0 < code_id < 2**63 else None
        if not row:
            return HTMLResponse("Nicht gefunden.", status_code=404)
        if row[0] != owner and not is_admin(db, owner):
            return HTMLResponse("Nur der Autor oder ein Admin darf löschen.", status_code=403)
        admin.revoke_code_by_id(db, code_id)
        LOG.info("classroom code entfernt: lehrkraft=%s bereich=%s code=%s", owner, scope, code_id)
        return RedirectResponse(f"{BASIS}/{scope}", status_code=303)
