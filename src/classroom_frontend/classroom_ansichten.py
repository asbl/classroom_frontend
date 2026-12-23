"""Eigentümerbezogene Release-Views für Material und Kurse."""

from __future__ import annotations

import html

from fastapi import Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core.catalog.release import ReleaseConflictError, ReleaseError
from classroom_core.classroom_basis import list_auftraege
from classroom_core.view_releases import editor_outline, preview_image, select_release
from classroom_core.view_rules import apply_rules
from classroom_core.view_store import (
    MAX_VIEW_NAME,
    ClassroomView,
    ViewError,
    create_view as insert_view,
    delete_view,
    get_view,
    grant_access,
    is_admin,
    list_views,
    permitted,
    public_view,
    rename_view,
    save_rules,
    set_public,
    set_view_release,
)

from .classroom_konten import _cr_page, _cr_require
from .lernstand import build_verzeichnis
from .material_zeitstrahl import material_page
from .material_lernen import register_learning_view
from .unterricht import bereich, planung, unterricht_html, vergleich, verfuegbare_bereiche, zugang, pdf_datei
from .view_editor import editor_html, parse_rules

_TEXTE = {
    "material": {
        "titel": "Material",
        "basis": "/classroom/ansichten",
        "öffentlich": "ansicht",
        "scope": "klasse-05",
        "scope_label": "Materialsammlung",
        "singular": "Ansicht",
        "leer": "Noch keine Ansichten angelegt.",
        "scope_hint": "Pro Lehrkraft und Materialsammlung ist genau eine Ansicht möglich. "
                      "Die Versionsauswahl gilt nur für deine Ansicht.",
        "beschreibung": "Materialien nach Fach, Thema und Schuljahr auswählen und als Zeitstrahl veröffentlichen.",
    },
    "course": {
        "titel": "Meine Kurse",
        "basis": "/classroom/kurse",
        "öffentlich": "kurs",
        "scope": "kurs-oop-2026",
        "scope_label": "Kurs",
        "singular": "Kurs",
    },
}


def _texte(kind: str) -> dict[str, str]:
    return _TEXTE[kind]


def _produktfehler(app) -> Response | None:
    if app.state.settings.product != "classroom":
        return HTMLResponse("Nicht gefunden.", status_code=404)
    return None


MENUE: dict[str, str] = {}  # von Plugins ersetzte Menüziele, siehe erweiterungen.py
UEBERSICHT = "/classroom?ansicht=uebersicht"  # steht in der Titelleiste; /classroom selbst zeigt den Katalog


def seitenwechsel(aktiv: str = "", auftrag_count: int | None = None, *, katalog: bool = False, views: bool = True) -> str:
    """Gemeinsame Navigation für Katalog, Aufträge, Ansichten und Kurse."""
    auftraege = "Meine Aufträge" if auftrag_count is None else f"Meine Aufträge ({auftrag_count})"
    links = (
        ("katalog", "/classroom#katalog", "Katalog"),
        ("auftraege", "/classroom#auftraege", auftraege),
        ("material", "/classroom/ansichten", "Material"),
        ("course", "/classroom/kurse", "Meine Kurse"),
        ("gruppen", "/classroom/gruppen", "Lerngruppen"),
    )
    if not views:
        links = links[:2]
    if views and build_verzeichnis() is not None:
        links += (("lernstand", "/classroom/lernstand/", "Diagnose & Förderung"),)
    links += (("spiele", "/classroom/spiele", "Live-Spiele"),)
    links += (("rueckmeldungen", "/classroom/rueckmeldungen", "Rückmeldungen"),)
    klasse = "seitenwechsel katalogwechsel" if katalog else "seitenwechsel"
    teile = [f"<nav class='{klasse}' aria-label='Ansicht'>"]
    for schluessel, href, label in links:
        href = MENUE.get(schluessel, href)
        current = " aria-current='page'" if schluessel == aktiv else ""
        hint = " title='Meine Ansichten'" if schluessel == "material" else ""
        teile.append(f"<a href='{href}'{current}{hint}>{html.escape(label)}</a>")
    teile.append("</nav>")
    return "".join(teile)


def _fehler(request: Request, app, kind: str, message: str, status: int = 400) -> HTMLResponse:
    basis = _texte(kind)["basis"]
    body = (f"<h1>Fehler</h1><p class='fehler'>{html.escape(message)}</p>"
            f"<p><a href='{basis}'>Zur Übersicht</a></p>")
    return HTMLResponse(_cr_page("Fehler", body, request, app), status_code=status)


def _release_fehler(request: Request, app, kind: str, error: ReleaseError) -> HTMLResponse:
    if 400 <= error.status < 500:
        return _fehler(request, app, kind, str(error), error.status)
    return _fehler(request, app, kind, "Der Inhaltsbestand ist nicht lesbar.", 500)


def _owned(request: Request, app, kind: str, view_id: int) -> tuple[ClassroomView | None, Response | None]:
    denied = _cr_require(request, app)
    if denied:
        return None, denied
    view = get_view(app.state.db, view_id, kind=kind, owner_id=request.state.lehrer_id)
    if view is None or not permitted(app.state.db, view.owner_id, kind, view.scope,
                                     "read" if request.method == "GET" else "manage"):
        return None, HTMLResponse(_cr_page("Nicht gefunden", "<p>Ansicht nicht gefunden.</p>", request, app),
                                  status_code=404)
    return view, None


def _current(view: ClassroomView) -> str:
    if not view.follow_release:
        return view.release_id[:12]
    return "Neue Materialien automatisch" if view.kind == "material" else "Neue Kursinhalte automatisch"


def _outline_html(collections: list[dict]) -> str:
    if not collections:
        return "<p>Keine öffentlichen Inhalte in dieser Version.</p>"
    teile = ["<div class='view-collections'>"]
    for collection in collections:
        teile.append(f"<section class='view-collection'><h3>{html.escape(collection['title'])}</h3>")
        meta = [value for value in (collection.get("date"), collection.get("topic")) if value]
        if meta:
            teile.append(f"<p class='kmeta'>{html.escape(' · '.join(meta))}</p>")
        for section in collection["sections"]:
            teile.append(f"<h4>{html.escape(section['title'])}</h4><ul class='view-entries'>")
            for entry in section["entries"]:
                details = [entry["kind"]]
                details.extend(value for value in (entry.get("subject"), entry.get("topic"),
                                                   entry.get("subtopic")) if value)
                teile.append(f"<li><strong>{html.escape(entry['title'])}</strong>"
                             f"<span class='kmeta'>{html.escape(' · '.join(details))}</span></li>")
            teile.append("</ul>")
        teile.append("</section>")
    teile.append("</div>")
    return "".join(teile)


def _public_link(view):
    if not view.published or not view.public_id:
        return "Entwurf"
    path = f"/classroom/{_texte(view.kind)['öffentlich']}/{view.public_id}"
    return f"<a href='{path}' target='_blank' rel='noopener'>Veröffentlichungslink</a>"


_RIGHTS = {"read": "Lesen", "manage": "Verwalten", "publish": "Veröffentlichen", "none": "Entziehen"}


def _access_panel(db, owner, kind):
    basis = _texte(kind)["basis"]
    if not is_admin(db, owner):
        rows = db.execute("""SELECT scope, permission FROM classroom_view_access
            WHERE lehrer_id=? AND kind=? ORDER BY scope""", (owner, kind))
        links = "".join(f"<li><a href='{basis}/vorschau/{scope}'>{scope}</a> – {_RIGHTS[right]}</li>"
                        for scope, right in rows)
        return "<h2>Freigegebene Bereiche</h2><ul>" + links + "</ul>"
    rows = db.execute("""SELECT l.username, a.scope, a.permission FROM classroom_view_access a
        JOIN classroom_lehrer l ON l.id=a.lehrer_id WHERE a.kind=? ORDER BY l.username, a.scope""", (kind,))
    grants = "".join(f"<li>{html.escape(user)} · {scope} · {_RIGHTS[right]}</li>" for user, scope, right in rows)
    options = "".join(f"<option value='{key}'>{label}</option>" for key, label in _RIGHTS.items())
    return ("<details><summary>Freigaben verwalten</summary><ul>" + grants + "</ul>"
            f"<form method='post' action='{basis}/rechte' class='view-form'>"
            "<label>Benutzername <input name='username' required></label>"
            f"<label>{_texte(kind)['scope_label']} <input name='scope' required></label>"
            f"<label>Recht <select name='permission'>{options}</select></label>"
            "<button>Freigabe speichern</button></form></details>")


async def _grant(request, app, kind):
    denied = _produktfehler(app) or _cr_require(request, app)
    if denied:
        return denied
    form = await request.form()
    if not is_admin(app.state.db, request.state.lehrer_id):
        return HTMLResponse("Keine Berechtigung.", status_code=403)
    try:
        grant_access(app.state.db, request.state.lehrer_id, str(form.get("username", "")).strip(),
                     kind, str(form.get("scope", "")).strip(), str(form.get("permission", "")))
    except ViewError as error:
        return _fehler(request, app, kind, str(error))
    return RedirectResponse(_texte(kind)["basis"], status_code=303)


async def _preview(request, app, kind, scope):
    denied = _produktfehler(app) or _cr_require(request, app)
    if denied:
        return denied
    if not permitted(app.state.db, request.state.lehrer_id, kind, scope, "read"):
        return HTMLResponse("Nicht gefunden.", status_code=404)
    try:
        _, outline, _ = await run_in_threadpool(select_release, app.state.settings.release_root, scope, kind, preview=True)
    except ReleaseError as error:
        return _release_fehler(request, app, kind, error)
    if not permitted(app.state.db, request.state.lehrer_id, kind, scope, "read"):
        return HTMLResponse("Nicht gefunden.", status_code=404)
    if kind == "material":
        return material_page("Vorschau", outline, images=f"/classroom/ansichten/vorschau/{scope}/bild")
    return HTMLResponse(_cr_page("Vorschau", seitenwechsel(kind) + _outline_html(outline), request, app))


async def _kurse_page(request, app, views):
    from classroom_core.classroom_basis import asset_version
    from .kursuebersicht import kursdaten, uebersicht_html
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


async def ansichten_page(request: Request, app, kind: str) -> Response:
    fehler = _produktfehler(app)
    if fehler:
        return fehler
    denied = _cr_require(request, app)
    if denied:
        return denied
    texte = _texte(kind)
    views = list_views(app.state.db, owner_id=request.state.lehrer_id, kind=kind)
    if kind == "course":
        return await _kurse_page(request, app, views)
    from .lerngruppen import zuordnungen
    verbunden = zuordnungen(app.state.db, request.state.lehrer_id)
    rows = []
    belegt = set()
    for view in views:
        if not permitted(app.state.db, view.owner_id, kind, view.scope, "read"):
            continue
        belegt.add(view.scope)
        path = f"{texte['basis']}/{view.id}"
        edit = (f'<a href="{path}/bearbeiten">Bearbeiten</a>'
                if permitted(app.state.db, view.owner_id, kind, view.scope, 'manage') else '')
        datum = ".".join(reversed(view.updated[:10].split("-")))
        gruppen = ", ".join(html.escape(name) for _, name in verbunden.get(view.id, ()))
        gruppeninfo = f"<small>Lerngruppen · {gruppen}</small>" if gruppen else ""
        rows.append(f"""<article class="plan-karte"><small>{bereich(view.scope)} · Geändert am {datum}</small>
          <h2><a href="{path}">{html.escape(view.name)}</a></h2>
          <p>{zugang(view)}</p>{gruppeninfo}<div class="werkzeuge"><a class="knopf" href="{path}">Unterrichten</a>
          {edit}<a href="{path}/vorschau" target="_blank" rel="noopener">Schüleransicht ↗</a></div></article>""")
    body = (seitenwechsel(kind, len(list_auftraege(app.state.db, request.state.lehrer_id)))
            + f"<h1>{texte['titel']}</h1><p>{texte['beschreibung']}</p>"
            + "<p class='hinweis'>Vor der Veröffentlichung kannst du die Schüleransicht prüfen.</p>"
            + "<div class='plankarten'>" + ("".join(rows) or f"<p>{texte['leer']}</p>") + "</div>")
    owner = request.state.lehrer_id
    if is_admin(app.state.db, owner):
        scopes = await run_in_threadpool(verfuegbare_bereiche, app.state.settings.release_root, kind)
    else:
        scopes = [scope for scope, in app.state.db.execute("""SELECT scope FROM classroom_view_access
            WHERE lehrer_id=? AND kind=? AND permission IN ('manage','publish') ORDER BY scope""",
                                      (owner, kind))]
    options = "".join(f"<option value='{html.escape(scope)}'>{bereich(scope)}</option>"
                      for scope in scopes if scope not in belegt)
    field = f"<select name='scope' required>{options}</select>" if options else ""
    if field:
        body += (f"<h2>Neuer Entwurf</h2><form method='post' action='{texte['basis']}' class='view-form'>"
                 f"<label>Name <input name='name' required maxlength='{MAX_VIEW_NAME}'></label>"
                 f"<label>{texte['scope_label']} {field}</label>"
                 "<button type='submit'>Entwurf anlegen</button></form>"
                 f"<p class='hint'>{texte['scope_hint']}</p>")
    elif not rows:
        body += "<p>Keine weiteren Sammlungen zum Anlegen verfügbar. Prüfe Inhalte und Freigaben.</p>"
    body += _access_panel(app.state.db, owner, kind)
    return HTMLResponse(_cr_page(texte["titel"], body, request, app))


async def ansicht_create(request: Request, app, kind: str) -> Response:
    fehler = _produktfehler(app)
    if fehler:
        return fehler
    denied = _cr_require(request, app)
    if denied:
        return denied
    form = await request.form()
    name = str(form.get("name") or "")
    scope = str(form.get("scope") or "").strip()
    owner = request.state.lehrer_id
    if not permitted(app.state.db, owner, kind, scope, "manage"):
        return HTMLResponse("Keine Berechtigung.", status_code=403)
    try:
        selected, _, _ = await run_in_threadpool(select_release, app.state.settings.release_root, scope, kind)
        if not permitted(app.state.db, owner, kind, scope, "manage"):
            return HTMLResponse("Keine Berechtigung.", status_code=403)
        view = insert_view(app.state.db, owner_id=owner, kind=kind, name=name, scope=scope, release_id=selected)
    except ViewError as error:
        return _fehler(request, app, kind, str(error))
    except ReleaseError as error:
        return _release_fehler(request, app, kind, error)
    return RedirectResponse(f"{_texte(kind)['basis']}/{view.id}", status_code=303)


async def ansicht_detail(request: Request, app, kind: str, view_id: int, *, preview=False) -> Response:
    fehler = _produktfehler(app)
    if fehler:
        return fehler
    view, denied = _owned(request, app, kind, view_id)
    if denied:
        return denied
    assert view is not None
    texte = _texte(kind)
    basis = texte["basis"]
    try:
        current, outline, versions = await run_in_threadpool(
            select_release, app.state.settings.release_root, view.scope, kind, view.selected_release,
            history=not preview, preview=preview, rules=view.rules)
    except ReleaseError as error:
        if preview or not view.follow_release:
            return _release_fehler(request, app, kind, error)
        current = None
    diff, kurslink = "", ""
    if current and not preview:
        try:
            plan, kurslink = await run_in_threadpool(planung, app.state.settings, view, current)
        except ReleaseError as error:
            return _release_fehler(request, app, kind, error)
        ziel = request.query_params.get("vergleich")
        if ziel in versions and permitted(app.state.db, view.owner_id, kind, view.scope, "manage"):
            try:
                _, alternative, _ = await run_in_threadpool(
                    select_release, app.state.settings.release_root, view.scope, kind, ziel, rules=view.rules)
                diff = f"<h3>Wechsel zu Version {versions.index(ziel)+1}</h3>" + vergleich(outline, alternative)
            except ReleaseError as error:
                return _release_fehler(request, app, kind, error)
    latest, denied = _owned(request, app, kind, view_id)
    if denied:
        return denied
    if latest != view:
        return RedirectResponse(f"{basis}/{view_id}", status_code=303)
    if preview and kind == "course":
        return _kursseite(view, outline)
    if preview:
        return material_page(view.name, outline, images=f"{basis}/{view.id}/vorschau/bild")
    can_manage = permitted(app.state.db, view.owner_id, kind, view.scope, "manage")
    can_publish = permitted(app.state.db, view.owner_id, kind, view.scope, "publish")
    revision = f"<input type='hidden' name='revision' value='{view.revision}'>"
    if current is None:
        body = (f"<h1>{html.escape(view.name)}</h1>"
                "<p>Die gewählte Version ist nicht verfügbar.</p>")
        if can_manage:
            body += (f"<form method='post' action='{basis}/{view.id}/release'>{revision}"
                     f"<input type='hidden' name='release_id' value='{view.release_id}'>"
                     f"<button>Automatische Aktualisierung beenden und Version {view.release_id[:12]} verwenden</button></form>")
        if view.published and can_manage:
            body += (f"<form method='post' action='{basis}/{view.id}/zurueckziehen'>{revision}"
                     "<button>Veröffentlichung zurückziehen</button></form>")
        body += f"<a href='{basis}'>Zur Übersicht</a>"
        return HTMLResponse(_cr_page(view.name, body, request, app))
    from classroom_core.totp import qr_svg
    from classroom_core.classroom_basis import asset_version

    path = f"{basis}/{view.id}"
    auftraege = list_auftraege(app.state.db, view.owner_id)
    teilen = ""
    if view.published and view.public_id:
        url = f"{app.state.settings.base_url}/classroom/{texte['öffentlich']}/{view.public_id}"
        teilen = f"""<details class="teilen"><summary>Link und QR-Code</summary>
          <div class="qr-code" role="img" aria-label="QR-Code zur veröffentlichten Ansicht">{qr_svg(url)}</div>
          <label>Öffentlicher Link<input readonly value="{html.escape(url)}"></label>
          <button type="button" data-kopieren>Link kopieren</button> {_public_link(view)}</details>"""
    aktionen = f'<a class="knopf" href="{path}/vorschau" target="_blank" rel="noopener">Als Schüler ansehen ↗</a>'
    if kind == "material" and can_manage:
        aktionen += f'<a class="knopf" href="{path}/bearbeiten">Inhalte bearbeiten</a>'
    rueckzug = ""
    if can_publish:
        action, label = (("zurueckziehen", "Veröffentlichung zurückziehen") if view.published
                         else ("veroeffentlichen", "Veröffentlichen"))
        schalter = f"<form method='post' action='{path}/{action}'>{revision}<button>{label}</button></form>"
        if kind == "material" and view.published:
            rueckzug = ('<details class="gefahr"><summary>Veröffentlichung verwalten</summary>'
                        '<p>Nach dem Zurückziehen ist der bisherige Link nicht mehr erreichbar.</p>'
                        + schalter + '</details>')
        else:
            aktionen += schalter
    status = ("Automatische Aktualisierung" if view.follow_release else f"Version {versions.index(current)+1}")
    from .lerngruppen import gruppen, gruppenfeld, verknuepfungen, zuweisung
    liste = gruppen(app.state.db, view.owner_id)
    body = (seitenwechsel(kind, len(auftraege)) +
            f'<div class="plan" data-owner="{view.owner_id}" data-ansicht="{view.id}">')
    if kind == "material":
        badge = "public" if view.published else "draft"
        text, _, zugriffsart = zugang(view).partition(" · ")
        body += f"""<div class="ansicht-kopf">
            <div><h1>{html.escape(view.name)} <span class="plan-status {badge}">{text}</span></h1>
            <p class="plan-meta">{bereich(view.scope)} · {status} · {zugriffsart}</p></div>
            <div class="werkzeuge">{aktionen}</div></div>
            <div id="schuelerblick" hidden>
              <iframe title="Schülervorschau" data-src="{path}/vorschau"></iframe>
            </div><div id="vorbereitung">{teilen}"""
        body += (verknuepfungen(app.state.db, view, liste)
                 + f'<template id="zuweisung">{zuweisung(app.state.db, liste)}</template>'
                 + '<h2 title="Gliederungsvorschau">Zeitstrahl</h2>'
                 + unterricht_html(plan, auftraege, view, current, gruppenfeld(liste)) + rueckzug)
    else:
        from .kursdashboard import kurs_html
        body += (f'<link rel="stylesheet" href="/classroom-kurs.css?v={asset_version()}">'
                 f'<div class="kurskopf"><div><a href="{basis}">← {texte["titel"]}</a>'
                 f'<h1>{html.escape(view.name)}</h1><small>{bereich(view.scope)} · {status} · {zugang(view)}</small></div>'
                 f'<div class="werkzeuge">{kurslink}<a class="knopf" href="{path}/vorschau" target="_blank" '
                 f'rel="noopener">Schüleransicht ↗</a></div></div>{teilen}'
                 + f'<template id="zuweisung">{zuweisung(app.state.db, liste)}</template>'
                 + kurs_html(app.state.db, view, current, plan, auftraege, liste, request.query_params.get("lerngruppe"))
                 + verknuepfungen(app.state.db, view, liste)
                 + '<details class="gruppe"><summary>Veröffentlichung</summary>'
                 + '<p>Der öffentliche Link zeigt nur die Kursgliederung. H5P-Aufgaben bleiben im Kursraum.</p>'
                 + (schalter if can_publish else "") + '</details>')
    if can_manage:
        body += f"""<details class="gruppe" id="versionen" {'open' if diff else ''}>
          <summary>Versionsverlauf und Aktualisierung</summary>
          <p>Ein Wechsel gilt nur für diese Ansicht. Änderungen an veröffentlichten Ansichten sind sofort sichtbar.</p>"""
        if kind == "material":
            if view.follow_release:
                body += "<p>Automatische Aktualisierung aktiv. Wähle eine feste Version, um sie zu beenden.</p>"
            else:
                body += (f"<form method='post' action='{path}/folgen'>{revision}"
                         "<p>Deine Filter gelten auch für neue Inhalte.</p>"
                         "<button>Neue Materialien automatisch übernehmen</button></form>")
        body += diff + "<ul class='view-releases'>"
        for nummer, rid in reversed(list(enumerate(versions, 1))):
            aktiv = rid == current and not view.follow_release
            vergleich_link = (f"<a href='{path}?vergleich={rid}#versionen'>Vergleichen</a>" if rid != current else "")
            body += (f"<li>Version {nummer} {'· neueste' if rid == versions[-1] else ''} {vergleich_link}"
                     f"<form method='post' action='{path}/release' class='inline'>{revision}"
                     f"<input type='hidden' name='release_id' value='{rid}'>"
                     f"<button type='submit' {'disabled' if aktiv else ''}>"
                     f"{'Verwendet' if aktiv else 'Version verwenden'}</button></form></li>")
        body += "</ul>"
        if versions.index(current) > 0:
            body += (f"<form method='post' action='{path}/rollback'>{revision}"
                     "<button>Vorherige Version wiederherstellen</button></form>")
        body += (f"</details><details class='gruppe'><summary>{texte['singular']} verwalten</summary>"
                 f"<form method='post' action='{path}/umbenennen' class='view-form'>{revision}"
                 f"<label>Name<input name='name' required maxlength='{MAX_VIEW_NAME}' "
                 f"value='{html.escape(view.name)}'></label><button>Umbenennen</button></form>"
                 f"<details class='gefahr'><summary>{texte['singular']} löschen</summary>"
                 f"<form method='post' action='{path}/loeschen'>{revision}"
                 "<label><input type='checkbox' required> Der Link verfällt. Zuordnungen und importierte Lernstände dieser Ansicht werden gelöscht. Die Quellinhalte bleiben erhalten.</label>"
                 "<button>Endgültig löschen</button></form></details></details>")
    if kind == "material":
        body += "</div>"
    body += f"</div><script src='/classroom-ansichten.js?v={asset_version()}' defer></script>"
    if kind == "course":
        body += f'<script src="/classroom-kurs.js?v={asset_version()}" defer></script>'
    return HTMLResponse(_cr_page(view.name, body, request, app), headers={"Cache-Control": "no-store"})


async def _change(request, app, kind, view_id, action):
    denied = _produktfehler(app)
    if denied:
        return denied
    view, denied = _owned(request, app, kind, view_id)
    if denied:
        return denied
    form = await request.form()
    conflict = "Die Ansicht wurde inzwischen geändert. Bitte öffne sie erneut."
    if form.get("revision") != str(view.revision):
        return _fehler(request, app, kind, conflict, 409)
    target = None if action == "folgen" else view.selected_release
    db = app.state.db
    basis = _texte(kind)["basis"]
    try:
        if action == "release":
            target = str(form.get("release_id", ""))
        if action in ("release", "rollback", "veroeffentlichen", "folgen"):
            target, _, versions = await run_in_threadpool(
                select_release, app.state.settings.release_root, view.scope, kind, target,
                history=action == "rollback")
            if action == "rollback":
                position = versions.index(target)
                if not position:
                    raise ReleaseConflictError("Es gibt keine frühere Version.")
                target = versions[position - 1]
        latest, denied = _owned(request, app, kind, view_id)
        if denied:
            return denied
        if latest != view:
            raise ReleaseConflictError(conflict)
        identity = dict(view_id=view.id, owner_id=view.owner_id, revision=view.revision)
        if action in ("veroeffentlichen", "zurueckziehen"):
            if action == "veroeffentlichen" and not permitted(db, view.owner_id, kind, view.scope, "publish"):
                return _fehler(request, app, kind, "Berechtigung fehlt.", 403)
            set_public(db, view, action == "veroeffentlichen")
        elif action == "loeschen":
            if not delete_view(db, **identity):
                raise ReleaseConflictError(conflict)
            return RedirectResponse(basis, status_code=303)
        elif action == "umbenennen":
            if not rename_view(db, **identity, name=str(form.get("name") or "")):
                raise ReleaseConflictError(conflict)
        elif not set_view_release(db, **identity, release_id=target, follow=action == "folgen"):
            raise ReleaseConflictError(conflict)
    except ReleaseError as error:
        return _release_fehler(request, app, kind, error)
    except ViewError as error:
        return _fehler(request, app, kind, str(error))
    ziel = basis if form.get("zurueck") == "uebersicht" else f"{basis}/{view_id}"
    return RedirectResponse(ziel, status_code=303)


async def ansicht_public(request: Request, app, kind: str, public_id: str) -> Response:
    fehler = _produktfehler(app)
    if fehler:
        return fehler
    view = public_view(app.state.db, kind, public_id)
    if view is None:
        return HTMLResponse("Nicht gefunden.", status_code=404)
    try:
        _, outline, _ = await run_in_threadpool(
            select_release, app.state.settings.release_root, view.scope, kind, view.selected_release, rules=view.rules)
    except ReleaseError:
        return HTMLResponse("Ansicht nicht verfügbar.", status_code=404)
    if public_view(app.state.db, kind, public_id) != view:
        return HTMLResponse("Nicht gefunden.", status_code=404)
    if kind == "material":
        return material_page(view.name, outline, learning=view.rules.learning)
    return _kursseite(view, outline)


def _kursseite(view, outline):
    from classroom_core.classroom_basis import asset_version
    name = html.escape(view.name)
    body = (f"<!doctype html><html lang='de'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'><title>{name}</title>"
            f"<link rel='stylesheet' href='/classroom-katalog.css?v={asset_version()}'></head>"
            f"<body><main class='wrap'><h1>{name}</h1><p>Kursgliederung · Aufgaben im Kursraum bearbeiten</p>"
            + _outline_html(outline) + "</main></body></html>")
    return HTMLResponse(body, headers={"Cache-Control": "no-store"})


async def _edit(request, app, view_id, *, probe=False):
    if denied := _produktfehler(app):
        return denied
    view, denied = _owned(request, app, "material", view_id)
    if denied:
        return denied
    if not permitted(app.state.db, view.owner_id, "material", view.scope, "manage"):
        return HTMLResponse("Keine Berechtigung.", status_code=403)
    form = await request.form() if request.method == "POST" else None
    try:
        version, outline = await run_in_threadpool(
            editor_outline, app.state.settings.release_root, view.scope, view.selected_release)
    except ReleaseError as error:
        return _release_fehler(request, app, "material", error)
    latest, denied = _owned(request, app, "material", view_id)
    if denied:
        return denied
    if latest != view or (form is not None and
                          (form.get("revision") != str(view.revision) or form.get("release") != version)):
        return _fehler(request, app, "material", "Ansicht oder Version geändert. Bitte neu laden.", 409)
    if not permitted(app.state.db, view.owner_id, "material", view.scope, "manage"):
        return HTMLResponse("Keine Berechtigung.", status_code=403)
    if form is None:
        return HTMLResponse(_cr_page(view.name, editor_html(view, version, outline), request, app),
                            headers={"Referrer-Policy": "same-origin"})
    try:
        rules = parse_rules(form, outline, view.rules)
    except ValueError:
        return _fehler(request, app, "material", "Ungültige Auswahl. Bitte prüfe die Filter.")
    path = f"/classroom/ansichten/{view.id}"
    if probe:
        return material_page(view.name, apply_rules(outline, rules), images=path + "/vorschau/bild")
    if not save_rules(app.state.db, view, rules):
        return _fehler(request, app, "material", "Ansicht geändert. Bitte neu laden.", 409)
    return RedirectResponse(path, status_code=303)


async def _image(request, app, token, *, view_id=None, scope=None):
    missing = Response(status_code=404, headers={"Cache-Control": "no-store"})
    if _produktfehler(app) or _cr_require(request, app):
        return missing
    db, owner = app.state.db, request.state.lehrer_id
    view = None
    if view_id is not None:
        view = get_view(db, view_id, kind="material", owner_id=owner)
        if view is None:
            return missing
        scope = view.scope
    if not permitted(db, owner, "material", scope, "read"):
        return missing
    try:
        data = await run_in_threadpool(preview_image, app.state.settings.release_root, scope,
                                       view.selected_release if view else None, token)
    except (OSError, ReleaseError):
        return missing
    if not permitted(db, owner, "material", scope, "read"):
        return missing
    if view and get_view(db, view_id, kind="material", owner_id=owner) != view:
        return missing
    return Response(data, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin", "Content-Security-Policy": "default-src 'none'; sandbox",
    })


async def _pdf(request, app, view_id, token):
    missing = Response(status_code=404, headers={"Cache-Control": "no-store"})
    if _produktfehler(app) or _cr_require(request, app):
        return missing
    db, owner = app.state.db, request.state.lehrer_id
    view = get_view(db, view_id, kind="material", owner_id=owner)
    if view is None or not permitted(db, owner, "material", view.scope, "read"):
        return missing
    try:
        data = await run_in_threadpool(pdf_datei, app.state.settings, view, token)
    except (OSError, ReleaseError):
        return missing
    if (not permitted(db, owner, "material", view.scope, "read")
            or get_view(db, view_id, kind="material", owner_id=owner) != view):
        return missing
    return Response(data, media_type="application/pdf", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin", "Content-Disposition": 'inline; filename="Material.pdf"',
    })


def register_ansichten(app, kind: str) -> None:
    """Registriert Verwaltung und öffentliche Vorschau für eine View-Art."""
    texte = _texte(kind)
    basis = texte["basis"]

    if kind == "material":
        register_learning_view(app)

    @app.get(basis)
    async def _ansichten(request: Request):
        return await ansichten_page(request, app, kind)

    @app.post(basis)
    async def _create(request: Request):
        return await ansicht_create(request, app, kind)

    @app.post(f"{basis}/rechte")
    async def _rechte(request: Request):
        return await _grant(request, app, kind)

    @app.get(f"{basis}/vorschau/{{scope}}")
    async def _vorschau(request: Request, scope: str):
        return await _preview(request, app, kind, scope)

    @app.get(f"{basis}/{{view_id}}")
    async def _detail(request: Request, view_id: int):
        return await ansicht_detail(request, app, kind, view_id)

    if kind == "material":
        @app.get(f"{basis}/{{view_id}}/bearbeiten")
        @app.post(f"{basis}/{{view_id}}/bearbeiten")
        async def _editor(request: Request, view_id: int):
            return await _edit(request, app, view_id)

        @app.post(f"{basis}/{{view_id}}/probe")
        async def _probe(request: Request, view_id: int):
            return await _edit(request, app, view_id, probe=True)

        @app.post(f"{basis}/{{view_id}}/folgen")
        async def _follow(request: Request, view_id: int):
            return await _change(request, app, kind, view_id, "folgen")

        @app.get(f"{basis}/vorschau/{{scope}}/bild/{{token}}")
        async def _scope_image(request: Request, scope: str, token: str):
            return await _image(request, app, token, scope=scope)

        @app.get(f"{basis}/{{view_id}}/pdf/{{token}}")
        async def _view_pdf(request: Request, view_id: int, token: str):
            return await _pdf(request, app, view_id, token)

        @app.get(f"{basis}/{{view_id}}/vorschau/bild/{{token}}")
        async def _view_image(request: Request, view_id: int, token: str):
            return await _image(request, app, token, view_id=view_id)

    @app.get(f"{basis}/{{view_id}}/vorschau")
    async def _timeline(request: Request, view_id: int):
        return await ansicht_detail(request, app, kind, view_id, preview=True)

    @app.post(f"{basis}/{{view_id}}/umbenennen")
    async def _rename(request: Request, view_id: int):
        return await _change(request, app, kind, view_id, "umbenennen")

    @app.post(f"{basis}/{{view_id}}/release")
    async def _activate(request: Request, view_id: int):
        return await _change(request, app, kind, view_id, "release")

    @app.post(f"{basis}/{{view_id}}/rollback")
    async def _rollback(request: Request, view_id: int):
        return await _change(request, app, kind, view_id, "rollback")

    @app.post(f"{basis}/{{view_id}}/veroeffentlichen")
    async def _publish(request: Request, view_id: int):
        return await _change(request, app, kind, view_id, "veroeffentlichen")

    @app.post(f"{basis}/{{view_id}}/zurueckziehen")
    async def _withdraw(request: Request, view_id: int):
        return await _change(request, app, kind, view_id, "zurueckziehen")

    @app.post(f"{basis}/{{view_id}}/loeschen")
    async def _delete(request: Request, view_id: int):
        return await _change(request, app, kind, view_id, "loeschen")

    @app.get(f"/classroom/{texte['öffentlich']}/{{public_id}}")
    async def _public(request: Request, public_id: str):
        return await ansicht_public(request, app, kind, public_id)
