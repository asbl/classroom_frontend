"""Übersicht „Meine Kurse“: eigene Kurse, anlegbare Kurse und Freigaben."""
from datetime import date, datetime, timedelta
from html import escape

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from classroom_core.catalog.release import ReleaseError, release_reader
from classroom_core.classroom_basis import asset_version, list_auftraege
from classroom_core.view_releases import select_release
from classroom_core.view_store import MAX_VIEW_NAME, is_admin, permitted

from .classroom_ansichten import seitenwechsel
from .classroom_konten import _cr_page
from .erweiterungspunkte import kurse
from .kursdashboard import kursauftraege, staende
from .lerngruppen import zuordnungen
from .unterricht import bereich, zuletzt_besucht

BASIS = "/classroom/kurse"
RECHTE = {"read": "Lesen", "manage": "Verwalten", "publish": "Veröffentlichen"}
MAX_KARTENAUFTRAEGE = 3


def kursdaten(root, views, scopes=None):
    """Titel und Kapitelzahl je Ansicht und Bereich. Ohne Auswahl alle Bereiche, defekte Releases entfallen."""
    def lesen(scope, release_id=None):
        try:
            _, outline, _ = select_release(root, scope, "course", release_id)
        except ReleaseError:
            return None
        titel = outline[0]["title"] if outline else ""
        return titel, sum(len(kurs["sections"]) for kurs in outline)

    eigene = {view.id: lesen(view.scope, view.selected_release) for view in views}
    if scopes is None:
        scopes = release_reader(root).scopes()
    verfuegbar = {scope: daten for scope in scopes if (daten := lesen(scope))}
    return eigene, verfuegbar


def _name(scope, verfuegbar):
    titel = verfuegbar.get(scope, ("", 0))[0]
    return escape(titel) if titel else bereich(scope)


def _besuch(besucht):
    if not besucht:
        return "Noch nicht geöffnet"
    tag, heute = datetime.fromtimestamp(besucht / 1e9).date(), date.today()
    text = {heute: "heute", heute - timedelta(days=1): "gestern"}.get(tag, f"am {tag:%d.%m.%Y}")
    return "Zuletzt geöffnet " + text


def _stand(view, auftraege, stand):
    laufend, _ = kursauftraege(view.id, auftraege)
    if not laufend:
        return '<p class="kl-leise">Kein laufender Auftrag</p>'
    bindungen, fertig, _ = stand
    teile = []
    for a in laufend[:MAX_KARTENAUFTRAEGE]:
        n = a["teilnehmer"] + bindungen.get(a["id"], ("", 0))[1]
        titel = escape(a["titel"])
        teile.append(f'<div class="kl-auftrag"><a href="/classroom/auftraege/{a["id"]}">{titel}</a>'
                     f'<span>{fertig[a["id"]]} von {n} fertig</span>'
                     f'<progress max="{n or 1}" value="{fertig[a["id"]]}" aria-label="{titel}: abgeschlossen"></progress></div>')
    rest = len(laufend) - MAX_KARTENAUFTRAEGE
    if rest > 0:
        teile.append(f'<a href="{BASIS}/{view.id}">Weitere laufende Aufträge ({rest})</a>')
    return "".join(teile)


def _karte(db, view, daten, gruppen, besucht, stand, base_url, erste, aufgaben=None):
    path = f"{BASIS}/{view.id}"
    namen = ", ".join(escape(name) for _, name in gruppen)
    gruppe = f"Lerngruppe{'n' if len(gruppen) > 1 else ''} {namen}" if gruppen else "Noch keine Lerngruppe"
    umfang = f"{daten[1]} Kapitel" if daten else "Gewählte Version nicht verfügbar"
    teilen = ""
    if view.published and view.public_id:
        url = escape(f"{base_url}/classroom/kurs/{view.public_id}")
        teilen = f'<button type="button" class="kl-link" data-kopieren="{url}" hidden>Link kopieren</button>'
    elif daten and permitted(db, view.owner_id, "course", view.scope, "publish"):
        teilen = (f'<form method="post" action="{path}/veroeffentlichen">'
                  f'<input type="hidden" name="revision" value="{view.revision}">'
                  '<input type="hidden" name="zurueck" value="uebersicht">'
                  '<button class="kl-link">Gliederung veröffentlichen</button></form>')
    vorschau = f'<a href="{path}/vorschau" target="_blank" rel="noopener">Schüleransicht ↗</a>' if daten else ""
    sicht = ('<span class="kl-sicht kl-offen">Gliederung öffentlich</span>' if view.published
             else '<span class="kl-sicht">Entwurf, nur für dich</span>')
    if aufgaben:
        stand += f'<p class="kl-leise">H5P-Aufgaben: {escape(aufgaben.stand)}</p>'
        vorschau = f'<a href="{escape(aufgaben.url)}">H5P-Aufgaben und Lernstand</a>' + vorschau
    return f"""<article class="kl-karte"><div class="kl-oben"><div>
        <h2><a href="{path}">{escape(view.name)}</a></h2>
        <p class="kl-leise">{gruppe} · {umfang}</p><p class="kl-leise">{_besuch(besucht)}</p></div>
        <div>{stand}</div></div>
        <div class="kl-unten"><a class="knopf{'' if erste else ' kl-zweit'}" href="{path}">Kurs öffnen</a>
        {vorschau}{teilen}{sicht}</div></article>"""


def _aufgabenkarte(kurs, erste):
    """Kurs, der nur aus H5P-Aufgaben besteht und noch keine eigene Kursplanung hat."""
    url = escape(kurs.url)
    return f"""<article class="kl-karte"><div class="kl-oben"><div><h2><a href="{url}">{escape(kurs.titel)}</a></h2>
        <p class="kl-leise">{escape(kurs.umfang)}</p></div><div><p class="kl-leise">{escape(kurs.stand)}</p></div></div>
        <div class="kl-unten"><a class="knopf{'' if erste else ' kl-zweit'}" href="{url}">Kurs öffnen</a></div></article>"""


def _vorlage(scope, verfuegbar, anlegbar):
    name = _name(scope, verfuegbar)
    kopf = f'<span><strong>{name}</strong><small>{verfuegbar[scope][1]} Kapitel</small></span>'
    if not anlegbar:
        return (f'<li class="kl-zeile">{kopf}<a href="{BASIS}/vorschau/{scope}" aria-label="{name} ansehen">Ansehen</a></li>')
    vorschlag = escape((verfuegbar[scope][0] or "")[:MAX_VIEW_NAME]) or name
    return f"""<li><details name="kurs-anlegen"><summary class="kl-zeile">{kopf}<span class="kl-anlegen">Anlegen</span></summary>
        <form method="post" action="{BASIS}" class="kl-form"><input type="hidden" name="scope" value="{scope}">
        <label>Name in deiner Übersicht<input name="name" required maxlength="{MAX_VIEW_NAME}" value="{vorschlag}"></label>
        <button>Entwurf anlegen</button></form></details></li>"""


def _freigaben(db, verfuegbar):
    rows = db.execute("""SELECT l.username, a.scope, a.permission FROM classroom_view_access a
        JOIN classroom_lehrer l ON l.id=a.lehrer_id WHERE a.kind='course' ORDER BY l.username, a.scope""").fetchall()
    zeilen = []
    for user, scope, recht in rows:
        user, kurs = escape(user), _name(scope, verfuegbar)
        zeilen.append(f"""<tr><td>{user}</td><td>{kurs}</td><td>{RECHTE[recht]}</td><td>
            <form method="post" action="{BASIS}/rechte"><input type="hidden" name="username" value="{user}">
            <input type="hidden" name="scope" value="{scope}"><input type="hidden" name="permission" value="none">
            <button class="kl-link" aria-label="Freigabe für {user}, {kurs} entziehen">Entziehen</button></form></td></tr>""")
    tabelle = ('<div class="tablewrap"><table><thead><tr><th>Benutzername</th><th>Kurs</th><th>Recht</th>'
               '<th><span class="kl-leise">Aktion</span></th></tr></thead><tbody>' + "".join(zeilen) + "</tbody></table></div>"
               '<p class="kl-leise">Ohne das Recht „Veröffentlichen“ wird eine bereits öffentliche Kursgliederung zurückgezogen.</p>'
               if rows else '<p class="kl-leise">Noch keine Freigaben vergeben.</p>')
    kurse = "".join(f'<option value="{scope}">{_name(scope, verfuegbar)}</option>' for scope in verfuegbar)
    rechte = "".join(f'<option value="{key}">{label}</option>' for key, label in RECHTE.items())
    formular = f"""<form method="post" action="{BASIS}/rechte" class="kl-form">
        <label>Benutzername<input name="username" required autocomplete="off"></label>
        <label>Kurs<select name="scope" required>{kurse}</select></label>
        <label>Recht<select name="permission">{rechte}</select></label><button>Freigeben</button></form>""" if kurse else ""
    return (f'<details class="kl-freigaben"><summary>Freigaben für Lehrkräfte ({len(rows)})</summary>'
            + tabelle + formular + "</details>")


def uebersicht_html(db, owner, views, eigene, verfuegbar, auftraege, base_url):
    views = [v for v in views if permitted(db, owner, "course", v.scope, "read")]
    besuche, gruppen, stand = zuletzt_besucht(db, owner), zuordnungen(db, owner), staende(db, owner)
    views.sort(key=lambda v: (besuche.get(v.id, 0), v.updated), reverse=True)
    belegt = {v.scope for v in views}
    aufgaben = kurse(owner)
    einzeln = [k for slug, k in aufgaben.items() if slug not in {s.removeprefix("kurs-") for s in belegt}]
    vorlagen = [_vorlage(scope, verfuegbar, permitted(db, owner, "course", scope, "manage"))
                for scope in sorted(verfuegbar, key=lambda s: _name(s, verfuegbar).casefold())
                if scope not in belegt and permitted(db, owner, "course", scope, "read")]
    teile = ['<div class="kursliste"><h1>Meine Kurse</h1>']
    if views:
        teile += [_karte(db, v, eigene.get(v.id), gruppen.get(v.id, []), besuche.get(v.id), _stand(v, auftraege, stand),
                         base_url, i == 0, aufgaben.get(v.scope.removeprefix("kurs-"))) for i, v in enumerate(views)]
    teile += [_aufgabenkarte(k, not views and i == 0) for i, k in enumerate(einzeln)]
    if vorlagen and not (views or einzeln):
        teile.append("<p>Wähle einen Kurs aus. Beim Anlegen entsteht ein Entwurf, den zunächst nur du siehst.</p>")
    elif not (views or einzeln):
        teile.append("<p>Für dich ist noch kein Kurs verfügbar. "
                     + ("Veröffentliche zuerst einen Kursinhalt.</p>" if is_admin(db, owner)
                        else "Bitte die Administration um eine Freigabe.</p>"))
    if vorlagen:
        teile.append(f'<section><h2>{"Weitere Kurse" if views or einzeln else "Verfügbare Kurse"}</h2>'
                     f'<ul class="kl-vorlagen">{"".join(vorlagen)}</ul></section>')
    if is_admin(db, owner):
        teile.append(_freigaben(db, verfuegbar))
    return "".join(teile) + "</div>"


async def seite(request, app, views):
    db, owner, settings = app.state.db, request.state.lehrer_id, app.state.settings
    scopes = None if is_admin(db, owner) else [scope for scope, in db.execute(
        "SELECT scope FROM classroom_view_access WHERE lehrer_id=? AND kind='course'", (owner,))]
    eigene, verfuegbar = await run_in_threadpool(kursdaten, settings.release_root, views, scopes)
    auftraege = list_auftraege(db, owner)
    version = asset_version()
    body = (seitenwechsel("course", len(auftraege))
            + f'<link rel="stylesheet" href="/classroom-kurs.css?v={version}">'
            + uebersicht_html(db, owner, views, eigene, verfuegbar, auftraege, settings.base_url)
            + f'<script src="/classroom-ansichten.js?v={version}" defer></script>')
    return HTMLResponse(_cr_page("Meine Kurse", body, request, app), headers={"Cache-Control": "no-store"})
