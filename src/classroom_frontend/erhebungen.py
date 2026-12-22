"""Datierte Lernstand-5-Ergebnisse für die eigene Lerngruppe."""

from datetime import date
from html import escape
import re
import sqlite3

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.classroom_basis import asset_version
from classroom_core.lernstand5 import BEREICHE, stufen

from .classroom_konten import _cr_require
from .lernstand_ui import einzel, personenauswahl, seite, ueberblick
from .lernstand import build_verzeichnis
from . import foerderung


def _felder(mid):
    return [f"p{mid}_{i}" for i in range(len(BEREICHE))]


def _speichern(db, gid, personen, form, mid=None):
    if len(form) != len(form.multi_items()):
        raise ValueError
    if "loeschen" in form:
        if set(form) != {"loeschen", "bestaetigt"} or form["bestaetigt"] != "ja":
            raise ValueError
        ident = int(form["loeschen"])
        if not 0 < ident < 2**63 or not db.execute("""DELETE FROM classroom_lernstand5
                WHERE id=? AND (? IS NULL OR mitglied=?) AND mitglied IN (SELECT id FROM classroom_mitglieder WHERE gruppe=?)""",
                (ident, mid, mid, gid)).rowcount:
            raise ValueError
        return
    datum = date.fromisoformat(form.get("datum", ""))
    if datum.isoformat() != form["datum"] or datum > date.today():
        raise ValueError
    erlaubt = {"datum"}
    zeilen = []
    for mid, _ in personen:
        felder = _felder(mid)
        erlaubt.update(felder)
        werte = [form.get(key, "") for key in felder]
        if not any(werte):
            continue
        if not all(re.fullmatch(r"[0-9]{1,2}", wert) for wert in werte):
            raise ValueError
        punkte = tuple(map(int, werte))
        stufen(punkte)
        zeilen.append((mid, datum.isoformat(), *punkte))
    if not zeilen or set(form) - erlaubt:
        raise ValueError
    db.executemany("""INSERT INTO classroom_lernstand5
        (mitglied,datum,subtraktion,multiplikation,division,operationen,zahlen)
        VALUES(?,?,?,?,?,?,?)""", zeilen)


def _eingabe(personen, form):
    heute = date.today().isoformat()
    datum = escape(form.get("datum", heute))
    kopf = "".join(f"<th>{titel} / {maximum}</th>" for titel, maximum in BEREICHE)
    rows = []
    for mid, alias in personen:
        zellen = []
        for key, (titel, maximum) in zip(_felder(mid), BEREICHE):
            wert = escape(form.get(key, "")[:2])
            zellen.append(f'<td data-label="{titel} / {maximum}"><input aria-label="{escape(alias)} · {titel}" name="{key}" '
                          f'type="number" min="0" max="{maximum}" value="{wert}"></td>')
        rows.append(f'<tr><th scope="row">{escape(alias)}</th>' + "".join(zellen) + '</tr>')
    return ('<h2>Erhebung eintragen</h2><p>Pro Kürzel alle fünf Punkte eintragen oder die Zeile '
            'leer lassen. Pro Tag ist ein Ergebnis je Person möglich. Gespeichert werden Datum und '
            'Punkte zur Mitglieds-ID. Beim Löschen des Mitglieds entfallen auch die Ergebnisse.</p>'
            '<p>Excel-Vorlage Lernstand21: Eine Zeile von C bis M kopieren und in ein Punktefeld '
            'des passenden Kürzels einfügen. Übernommen werden nur C, E, G, J und M.</p>'
            '<p role="status" id="einsetzen"></p>'
            f'<script defer src="/classroom-erhebungen.js?v={asset_version()}"></script>'
            '<form id="erhebung" method="post" autocomplete="off">'
            f'<label>Testdatum <input type="date" name="datum" required max="{heute}" value="{datum}"></label>'
            f'<table class="ls-adapt ls-entry"><thead><tr><th>Kürzel</th>{kopf}</tr></thead>'
            '<tbody>' + "".join(rows) + '</tbody></table><button class="ls-primary">Ergebnisse speichern</button></form>')


def registrieren(app):
    foerderung.registrieren(app)

    @app.get("/classroom/gruppen/{gid}/erhebungen")
    @app.post("/classroom/gruppen/{gid}/erhebungen")
    async def erhebungen(request: Request, gid: int):
        if app.state.settings.product != "classroom" or not 0 < gid < 2**63:
            return HTMLResponse("Nicht gefunden.", 404)
        if denied := _cr_require(request, app):
            return denied
        form = await request.form(max_files=0) if request.method == "POST" else None
        db = app.state.db
        basis = f"/classroom/gruppen/{gid}"
        ansicht = request.query_params.get("ansicht", "ueberblick")
        auswahl = request.query_params.get("mitglied", "")
        fehler, status = "", 200
        try:
            with db:
                gruppe = db.execute("""SELECT name FROM classroom_gruppen WHERE id=? AND lehrer_id=?
                    AND id NOT IN (SELECT gruppe FROM classroom_archiv)""",
                    (gid, request.state.lehrer_id)).fetchone()
                if not gruppe:
                    return HTMLResponse("Nicht gefunden.", 404)
                personen = db.execute("""SELECT id,kuerzel FROM classroom_mitglieder
                    WHERE gruppe=? ORDER BY kuerzel""", (gid,)).fetchall()
                ids = {str(mid): mid for mid, _ in personen}
                if auswahl and auswahl not in ids:
                    return HTMLResponse("Nicht gefunden.", 404)
                mid = ids.get(auswahl)
                eingabe = [(mid, dict(personen)[mid])] if mid else personen
                if form is not None:
                    _speichern(db, gid, eingabe, form, mid)
                    ziel = f"?ansicht=verlauf&mitglied={mid}" if mid else ""
                    return RedirectResponse(basis + "/erhebungen" + ziel + "#verlauf", 303)
        except ValueError:
            fehler, status = "Datum, vollständige Zeilen und Bestätigung prüfen. Nichts geändert.", 400
        except sqlite3.IntegrityError:
            fehler, status = "Für mindestens ein Kürzel liegt am Testdatum schon ein Ergebnis vor. Nichts geändert.", 409
        body = f'<p class="fehler" role="alert">{fehler}</p>' if fehler else ""
        aktiv = 0
        if not personen:
            body += f'<p><a href="{basis}#personen">Zuerst Teilnehmer anlegen</a></p>'
        elif ansicht == "verlauf" and (not fehler or "loeschen" in form):
            aktiv = 2
            body += einzel(db, gid, personen, mid or personen[0][0])
        elif ansicht == "eingabe" or fehler:
            aktiv = None
            body += personenauswahl(personen, mid, "eingabe")
            if build_verzeichnis():
                body += ('<p><a href="/classroom/lernstand/" target="_blank" rel="noopener">'
                         'Excel auswerten und Förderhefte erstellen ↗</a></p>')
            body += '<section class="ls-card">' + _eingabe(eingabe, form or {}) + '</section>'
        else:
            body += ueberblick(db, gid)
        return seite(request, app, gid, gruppe[0], aktiv, body, status)
