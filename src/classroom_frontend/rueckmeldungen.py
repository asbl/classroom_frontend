"""Eingang für Rückmeldungen: Problem melden, Prüfanlässe, Status, Aufwand und Elternlinks.

Lehrkräfte melden und sehen die Antworten auf eigene Meldungen sowie Rückmeldungen ihrer Elternlinks.
Nur die Administration sieht Prüfanlässe und alle Einträge und ändert den Status.
"""
from datetime import date, timedelta
from html import escape as e
import re

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core import rueckmeldungen as rm
from classroom_core.catalog import classroom_reader
from classroom_core.classroom_basis import asset_version
from classroom_core.stats import klassen_name, school_year_end

from .classroom_konten import _cr_page, _cr_require, _cr_user, _lehrer

URL = "/classroom/rueckmeldungen"
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}
# Nur Seiten mit Nummern als Bezug: Einladungs- und Vertretungslinks enthalten geheime Token.
_SEITE = re.compile(r"/classroom(?:/(?:auftraege|ansichten|kurse|gruppen|stunden|erhebungen|spiele|plugins|lehrer|konto|\d{1,12}))*")
_MELDEARTEN = ("technik", "unklar", "wunsch", "sonst")

ELTERN_ALLEIN = {"ja": "Ja, meistens", "teils": "Teils, mit Hilfe", "nein": "Nein, selten"}
ELTERN_HAKT = {"lob": "Nichts, es läuft gut", "zu-schwer": "Die Aufgaben sind zu schwer",
               "unklar": "Die Erklärungen sind unklar", "zeit": "Die Zeit reicht nicht",
               "technik": "Die Technik funktioniert nicht", "sonst": "Etwas anderes"}


def seite(body, status=200):
    """Seite für Eltern: ohne Anmeldung, ohne Navigation, nie zwischengespeichert."""
    return HTMLResponse(f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1"><title>Rückmeldung</title>
      <link rel="stylesheet" href="/classroom-katalog.css?v={asset_version()}"></head><body>
      <main class="wrap">{body}</main></body></html>""", status, headers=HEADERS)


def melde_link(pfad: str) -> str:
    """Adresse des Meldeformulars mit der aktuellen Seite als Bezug."""
    return URL + (f"?von={pfad}" if _SEITE.fullmatch(pfad) and not pfad.startswith(URL) else "") + "#melden"


def _optionen(werte, aktuell="", leer=None):
    kopf = f'<option value="">{leer}</option>' if leer is not None else ""
    return kopf + "".join(f'<option value="{key}"{" selected" if key == aktuell else ""}>{e(label)}</option>'
                          for key, label in werte.items())


def _tag(wert):
    return ".".join(reversed(wert.split("-")))


def _ort(eintrag):
    teile = [rm.QUELLEN[eintrag["quelle"]]]
    if eintrag["quelle"] == "eltern":
        teile.append(e(eintrag["gruppe"]))
    elif eintrag["username"] and eintrag["quelle"] == "lehrkraft":
        teile.append(e(eintrag["username"]))
    if eintrag["klasse"]:
        teile.append(e(klassen_name(eintrag["klasse"])))
    return " · ".join([*teile, rm.ARTEN[eintrag["art"]], _tag(eintrag["erstellt"])])


def _bezug(eintrag):
    pfad = eintrag["bezug"]
    return f'<p><a href="{e(pfad)}">Seite öffnen</a></p>' if _SEITE.fullmatch(pfad) else ""


def _prozent(wert):
    return "—" if wert is None else f"{wert:.0%}"


def _signal(s):
    """Ein Prüfanlass als Karte: was auffällt, woran es liegen könnte, was man tun kann."""
    befund = []
    if s["gruende"]["technik"]:
        befund.append(f'<strong>Technikproblem gemeldet</strong> ({s["gruende"]["technik"]}×)')
    if s["quote"] is not None:
        befund.append(f'<strong>{s["quote"]:.0%} falsch</strong> ({s["wrong"]} von {s["n"]} Aufgaben)')
    if stimmen := s["hilfreich"] + s["nicht_hilfreich"]:
        befund.append(f'{s["nicht_hilfreich"]} von {stimmen} fanden es nicht hilfreich')
    teile = [f'<p>{" · ".join(befund)}</p>']
    gruende = [f"{e(rm.GRUENDE[g])} ({n}×)" for g, n in s["gruende"].items()
               if g in rm.GRUENDE and g != "technik" and n]
    if gruende:
        teile.append(f'<p>Rückmeldung der Lernenden: {", ".join(gruende)}</p>')
    fehler = [f"<li>{e(rm.fehlername(typ))} ({n}×)</li>" for typ, n in s["fehler"] if typ != "SONST"]
    if fehler:
        teile.append(f'<p>Erkannte Fehler:</p><ul>{"".join(fehler)}</ul>')
    if (s["unklar"] or 0) >= 0.5:
        teile.append(f'<p>Bei {s["unklar"]:.0%} der Fehler erkennt die App nicht, woran es liegt.</p>')
    if s["antworten"]:
        beispiele = "".join(f"<li>{e(text)} ({n}×)</li>" for text, n in s["antworten"])
        teile.append(f'<p>Häufige falsche Antworten (Aufgabe → Eingabe):</p><ul>{beispiele}</ul>')
    if s["texte"]:
        texte = "".join(f"<li>{e(text)}</li>" for text in s["texte"][:10])
        teile.append(f'<details><summary>Kommentare ({len(s["texte"])})</summary><ul>{texte}</ul></details>')
    if s["status"] in rm.OFFEN:
        aktion = '<p><a href="#offen">✓ Steht auf der To-do-Liste</a></p>'
    else:
        aktion = (f'<form method="post"><input type="hidden" name="bezug" value="{e(s["bezug"])}">'
                  '<button name="aktion" value="uebernehmen">Auf die To-do-Liste</button></form>')
        if s["status"]:
            aktion += f'<small>zuletzt {rm.STATUS[s["status"]].lower()} am {_tag(s["erledigt"])}</small>'
    return (f'<article class="profil"><h3>{e(s["titel"])}</h3><small>{e(klassen_name(s["klasse"]))}</small>'
            f'{"".join(teile)}{aktion}</article>')


def _signale(signale):
    if not signale:
        return ('<p>Derzeit keine Auffälligkeiten. Ein Eintrag erscheint ab '
                f'{rm.MIN_AUFGABEN} Aufgaben mit {rm.FEHLERQUOTE:.0%} Fehlern, ab {rm.MIN_STIMMEN} Stimmen mit '
                'einem Drittel „nicht hilfreich“ oder bei jeder Technikmeldung.</p>')
    return ('<p>Diese Übungen und Blätter lohnen einen Blick: viele falsche Antworten, schlechte Bewertungen oder '
            'Technikprobleme.</p><p>„Auf die To-do-Liste“ merkt sie zum Überarbeiten vor. An der Übung selbst '
            'ändert sich dadurch nichts.</p>' + "".join(map(_signal, signale)))


def _karte(eintrag, admin):
    text = f'<p class="rm-text">{e(eintrag["text"])}</p>' if eintrag["text"] else ""
    kopf = (f'<h3>{e(eintrag["titel"])} <span class="rm-status {eintrag["status"]}">'
            f'{rm.STATUS[eintrag["status"]]}</span></h3><small>{_ort(eintrag)}</small>{text}')
    if not admin:
        antwort = f'<p><strong>Antwort:</strong> {e(eintrag["antwort"])}</p>' if eintrag["antwort"] else ""
        return f'<article class="profil">{kopf}{antwort}</article>'
    form = f"""<form method="post" class="view-form"><input type="hidden" name="id" value="{eintrag['id']}">
      <label>Status<select name="status">{_optionen(rm.STATUS, eintrag['status'])}</select></label>
      <label>Bereich<select name="bereich">{_optionen(rm.BEREICHE, eintrag['bereich'], 'Noch offen')}</select></label>
      <label>Aufwand<select name="aufwand">{_optionen(rm.AUFWAND, eintrag['aufwand'], 'Noch offen')}</select></label>
      <label>Antwort<textarea name="antwort" maxlength="{rm.MAX_TEXT}" rows="2">{e(eintrag['antwort'])}</textarea></label>
      <label class="rm-wahl"><input type="checkbox" name="oeffentlich" value="ja"{' checked' if eintrag['oeffentlich'] else ''}>
        Antwort als „Verbessert“ auf der Material- und Elternseite zeigen</label>
      <button name="aktion" value="bearbeiten">Speichern</button></form>"""
    return (f'<article class="profil">{kopf}{_bezug(eintrag)}'
            f'<details><summary>Bearbeiten</summary>{form}</details></article>')


def _aufwand(db):
    seit = (date.today() - timedelta(days=90)).isoformat()
    zeilen = rm.aufwand(db, seit)
    if not zeilen:
        return '<p>Noch nichts abgeschlossen. Beim Status „Behoben“ Bereich und Aufwand angeben.</p>'
    return ('<p>Abgeschlossen in den letzten 90 Tagen · '
            + " · ".join(e(label) for label in rm.AUFWAND.values()) + '</p>'
            '<div class="tablewrap"><table class="liste"><thead><tr><th>Anlass</th><th>Bereich</th>'
            '<th>S</th><th>M</th><th>L</th></tr></thead><tbody>' + "".join(
                f'<tr><th>{rm.QUELLEN[z["quelle"]]}</th><td>{rm.BEREICHE[z["bereich"]]}</td>'
                f'<td>{z["S"]}</td><td>{z["M"]}</td><td>{z["L"]}</td></tr>' for z in zeilen)
            + '</tbody></table></div>')


def _elternlinks(db, lehrer, basis):
    teile = []
    for link in rm.links(db, lehrer):
        teile.append(f"""<article class="profil"><h3>{e(link['name'])}</h3><small>gültig bis {_tag(link['bis'])}</small>
          <input readonly aria-label="Elternlink {e(link['name'])}" value="{e(basis)}/classroom/eltern/{link['token']}">
          <form method="post"><input type="hidden" name="id" value="{link['id']}">
          <button name="aktion" value="widerrufen">Link widerrufen</button></form></article>""")
    ende = min(date.fromisoformat(school_year_end()), date.today() + timedelta(days=30)).isoformat()
    return f"""<p>Eltern beantworten ohne Konto drei kurze Fragen. Gespeichert werden Antworten, Gruppenkürzel und
      Datum, keine Namen. Vor dem ersten Einsatz mit der Schule abstimmen.</p>{''.join(teile)}
      <form method="post" class="view-form"><label>Gruppenkürzel<input name="name" required maxlength="24"
      placeholder="6a"></label><label>Gültig bis<input type="date" name="bis" required value="{ende}"
      min="{date.today().isoformat()}"></label>
      <button name="aktion" value="link">Elternlink erzeugen</button></form>"""


def _body(db, settings, lehrer, admin, von, fehler=""):
    eintraege = rm.liste(db, None if admin else lehrer)
    offen = [_karte(x, admin) for x in eintraege if x["status"] in rm.OFFEN]
    fertig = [_karte(x, admin) for x in eintraege if x["status"] not in rm.OFFEN]
    teile = ["<h1>Rückmeldungen</h1>"]
    if fehler:
        teile.append(f'<p class="fehler" role="alert">{e(fehler)}</p>')
    if admin:
        signale = rm.signale(db, classroom_reader(settings), lehrer)
        teile.append(f'<h2 id="anlaesse">Wo klemmt es?</h2>{_signale(signale)}')
    teile.append(f'<h2 id="offen">{"To-do-Liste" if admin else "Meine Meldungen"} ({len(offen)})</h2>'
                 + ("".join(offen) or "<p>Nichts offen.</p>"))
    if fertig:
        teile.append(f'<details><summary>Abgeschlossen ({len(fertig)})</summary>{"".join(fertig[:50])}</details>')
    if admin:
        teile.append(f'<h2 id="aufwand">Wohin fließt die Arbeit?</h2>{_aufwand(db)}')
    quelle = (f'<label>Anlass<select name="quelle">'
              f'{_optionen({k: rm.QUELLEN[k] for k in ("lehrkraft", "idee", "betrieb")})}</select></label>'
              if admin else "")
    seitenhinweis = (f'<input type="hidden" name="bezug" value="{e(von)}"><small>Bezug: {e(von)}</small>'
                     if von else "")
    melden_offen = " open" if von or fehler or not admin else ""
    eltern_offen = " open" if fehler or rm.links(db, lehrer) else ""
    teile.append(f"""<details class="profil" id="melden"{melden_offen}><summary>Problem oder Wunsch melden</summary>
      <form method="post" class="view-form">{quelle}<label>Worum geht es?<select name="art">
      {_optionen({k: rm.ARTEN[k] for k in _MELDEARTEN})}</select></label>
      <label>Kurz gesagt<input name="titel" required maxlength="{rm.MAX_TITEL}"></label>
      <label>Beschreibung (optional)<textarea name="text" maxlength="{rm.MAX_TEXT}" rows="4"
      placeholder="Was wolltest du tun? Was ist passiert?"></textarea></label>
      <small>Bitte keine Namen von Schülern nennen.</small>{seitenhinweis}
      <button name="aktion" value="melden">Melden</button></form></details>
      <details class="profil" id="eltern"{eltern_offen}><summary>Eltern fragen</summary>
      {_elternlinks(db, lehrer, settings.base_url)}</details>""")
    return "".join(teile)


def _aendern(db, settings, lehrer, admin, form):
    def feld(name):
        wert = form.get(name, "")
        return wert if isinstance(wert, str) else ""

    aktion = feld("aktion")
    if aktion == "melden":
        quelle = feld("quelle") if admin and feld("quelle") in ("idee", "betrieb") else "lehrkraft"
        if feld("art") not in _MELDEARTEN:
            raise ValueError("Bitte eine Art auswählen.")
        rm.melden(db, quelle=quelle, art=feld("art"), titel=feld("titel"), text=feld("text"), lehrer=lehrer,
                  bezug=feld("bezug") if _SEITE.fullmatch(feld("bezug")) else "")
        return "offen"
    if aktion == "link":
        rm.link_anlegen(db, lehrer, feld("name"), feld("bis"))
        return "eltern"
    if aktion == "widerrufen":
        rm.link_widerrufen(db, lehrer, int(feld("id")))
        return "eltern"
    if not admin:
        raise PermissionError
    if aktion == "uebernehmen":
        signal = next((s for s in rm.signale(db, classroom_reader(settings), lehrer)
                       if s["bezug"] == feld("bezug")), None)
        if not signal:
            raise ValueError("Dieser Prüfanlass besteht nicht mehr.")
        if signal["status"] not in rm.OFFEN:
            art = max(signal["gruende"], key=signal["gruende"].get, default="sonst")
            rm.melden(db, quelle="daten", art=art, titel=signal["titel"][:rm.MAX_TITEL],
                      text=rm.zusammenfassung(signal), klasse=signal["klasse"], bezug=signal["bezug"])
        return "offen"
    if aktion == "bearbeiten":
        rm.bearbeiten(db, int(feld("id")), status=feld("status"), bereich=feld("bereich"), aufwand=feld("aufwand"),
                      antwort=feld("antwort"), oeffentlich=feld("oeffentlich") == "ja")
        return "offen"
    raise ValueError("Unbekannte Aktion.")


def _elternformular(db, link, fehler=""):
    def wahl(name, werte):
        return "".join(f'<label class="rm-wahl"><input type="radio" name="{name}" value="{key}" required> {e(label)}</label>'
                       for key, label in werte.items())

    besser = "".join(f"<li>{e(text)}</li>" for text in rm.verbesserungen(db))
    besser = f"<h2>Das haben wir verbessert</h2><ul>{besser}</ul>" if besser else ""
    return f"""<h1>Rückmeldung für {e(link['name'])}</h1>
      <p>Drei kurze Fragen zum Üben und zum Material. Die Antworten gehen ohne Namen an die Lehrkraft.</p>
      <p role="alert">{e(fehler)}</p><form method="post" class="view-form">
      <fieldset><legend>Kommt Ihr Kind mit den Aufgaben allein zurecht?</legend>{wahl('allein', ELTERN_ALLEIN)}</fieldset>
      <fieldset><legend>Wo hakt es am ehesten?</legend>{wahl('hakt', ELTERN_HAKT)}</fieldset>
      <label>Was würde helfen? (optional)<textarea name="text" maxlength="500" rows="4"></textarea></label>
      <small>Bitte keine Namen oder Angaben zur Gesundheit. Freitexte werden spätestens nach einem Jahr gelöscht.
      Für persönliche Anliegen wenden Sie sich bitte direkt an die Lehrkraft.</small>
      <button>Absenden</button></form>{besser}"""


def registrieren(app):
    @app.get(URL)
    @app.post(URL)
    async def eingang(request: Request):
        if denied := _cr_require(request, app):
            return denied
        db, settings, lehrer = app.state.db, app.state.settings, request.state.lehrer_id
        admin = _lehrer(db, _cr_user(request, app))["rolle"] == "admin"
        von, fehler, status = request.query_params.get("von", ""), "", 200
        if request.method == "POST":
            try:
                ziel = _aendern(db, settings, lehrer, admin, await request.form())
                return RedirectResponse(f"{URL}#{ziel}", 303)
            except PermissionError:
                return HTMLResponse("Nur für die Administration.", 403)
            except LookupError:
                fehler, status = "Dieser Eintrag besteht nicht mehr.", 404
            except (ValueError, OverflowError) as grund:
                eigene = str(grund).endswith(".")
                fehler, status = str(grund) if eigene else "Bitte die Angaben prüfen.", 400
        body = _body(db, settings, lehrer, admin, von if _SEITE.fullmatch(von) else "", fehler)
        return HTMLResponse(_cr_page("Rückmeldungen", body, request, app), status, headers=HEADERS)

    @app.get("/classroom/eltern/{token}")
    @app.post("/classroom/eltern/{token}")
    async def eltern(request: Request, token: str):
        db = app.state.db
        link = rm.link_pruefen(db, token)
        if not link:
            return seite("<h1>Link nicht verfügbar</h1><p>Bitte fragen Sie die Lehrkraft nach einem neuen Link.</p>",
                         404)
        if request.method == "GET":
            return seite(_elternformular(db, link))
        form = await request.form()
        allein, hakt, text = (form.get(name, "") for name in ("allein", "hakt", "text"))
        if (not all(isinstance(wert, str) for wert in (allein, hakt, text)) or allein not in ELTERN_ALLEIN
                or hakt not in ELTERN_HAKT or len(text) > 600):
            return seite(_elternformular(db, link, "Bitte beide Fragen beantworten."), 400)
        if rm.eltern_voll(db, link["id"]):
            return seite("<h1>Heute sind schon viele Antworten eingegangen</h1><p>Bitte versuchen Sie es morgen "
                         "noch einmal.</p>", 429)
        # Der Name der Gruppe ist der Titel; ohne Freitext bleibt nur die Auswahl.
        rm.melden(db, quelle="eltern", art=hakt, titel=f"Allein zurecht: {ELTERN_ALLEIN[allein]}", text=text,
                  lehrer=link["lehrer"], elternlink=link["id"], gruppe=link["name"])
        return seite("<h1>Vielen Dank!</h1><p>Ihre Rückmeldung ist angekommen.</p>")
