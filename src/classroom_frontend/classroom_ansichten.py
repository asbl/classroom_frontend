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
from .material_zeitstrahl import material_page
from .material_lernen import register_learning_view
from .view_editor import editor_html, parse_rules

_TEXTE = {
    "material": {
        "titel": "Meine Ansichten",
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
        "leer": "Noch keine Kurse angelegt.",
        "scope_hint": "Pro Lehrkraft und Kurs ist genau eine Kursansicht möglich. "
                      "Die Versionsauswahl gilt nur für deine Kursansicht.",
        "beschreibung": "Kursinhalte mit Kapiteln und Aktivitäten verwalten.",
    },
}


def _texte(kind: str) -> dict[str, str]:
    return _TEXTE[kind]


def _produktfehler(app) -> Response | None:
    if app.state.settings.product != "classroom":
        return HTMLResponse("Nicht gefunden.", status_code=404)
    return None


def seitenwechsel(aktiv: str = "", auftrag_count: int | None = None, *, katalog: bool = False, views: bool = True) -> str:
    """Gemeinsame Navigation für Katalog, Aufträge, Ansichten und Kurse."""
    auftraege = "Meine Aufträge" if auftrag_count is None else f"Meine Aufträge ({auftrag_count})"
    links = (
        ("katalog", "/classroom#katalog", "Übungskatalog"),
        ("auftraege", "/classroom#auftraege", auftraege),
        ("material", "/classroom/ansichten", "Meine Ansichten"),
        ("course", "/classroom/kurse", "Meine Kurse"),
    )
    if not views:
        links = links[:2]
    links += (("rueckmeldungen", "/classroom/rueckmeldungen", "Rückmeldungen"),)
    klasse = "seitenwechsel katalogwechsel" if katalog else "seitenwechsel"
    teile = [f"<nav class='{klasse}' aria-label='Ansicht'>"]
    for schluessel, href, label in links:
        current = " aria-current='page'" if schluessel == aktiv else ""
        teile.append(f"<a href='{href}'{current}>{html.escape(label)}</a>")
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


async def ansichten_page(request: Request, app, kind: str) -> Response:
    fehler = _produktfehler(app)
    if fehler:
        return fehler
    denied = _cr_require(request, app)
    if denied:
        return denied
    texte = _texte(kind)
    views = list_views(app.state.db, owner_id=request.state.lehrer_id, kind=kind)
    rows = []
    for view in views:
        if not permitted(app.state.db, view.owner_id, kind, view.scope, "read"):
            continue
        rows.append(
            f"<tr><td><a href='{texte['basis']}/{view.id}'>{html.escape(view.name)}</a></td>"
            f"<td><code>{html.escape(view.scope)}</code></td>"
            f"<td><code>{html.escape(_current(view))}</code></td>"
            f"<td>{_public_link(view)}</td></tr>"
        )
    table = (f"<table class='liste'><thead><tr><th>Name</th><th>{texte['scope_label']}</th>"
             "<th>Version</th><th>Veröffentlichung</th></tr></thead>"
             f"<tbody>{''.join(rows) or '<tr><td colspan=\"4\">' + texte['leer'] + '</td></tr>'}</tbody></table>")
    body = (seitenwechsel(kind, len(list_auftraege(app.state.db, request.state.lehrer_id)))
            + f"<h1>{texte['titel']}</h1><p>{texte['beschreibung']}</p>"
            + "<p class='hint'>Öffentliche Links zeigen Titel und Struktur ohne Datei-Downloads. "
              "Die Verbindung mit einer eigenen Domain wird separat eingerichtet.</p>"
            + table + _access_panel(app.state.db, request.state.lehrer_id, kind))
    owner = request.state.lehrer_id
    if is_admin(app.state.db, owner):
        field = f"<input name='scope' required placeholder='{texte['scope']}'>"
    else:
        scopes = app.state.db.execute("""SELECT scope FROM classroom_view_access
            WHERE lehrer_id=? AND kind=? AND permission IN ('manage','publish') ORDER BY scope""",
                                      (owner, kind))
        options = "".join(f"<option>{html.escape(scope)}</option>" for scope, in scopes)
        field = f"<select name='scope'>{options}</select>" if options else ""
    if field:
        body += (f"<h2>Neuer Entwurf</h2><form method='post' action='{texte['basis']}' class='view-form'>"
                 f"<label>Name <input name='name' required maxlength='{MAX_VIEW_NAME}'></label>"
                 f"<label>{texte['scope_label']} {field}</label>"
                 "<button type='submit'>Entwurf anlegen</button></form>"
                 f"<p class='hint'>{texte['scope_hint']}</p>")
    else:
        body += "<p>Zum Anlegen benötigst du das Recht „Verwalten“ für den ausgewählten Bereich.</p>"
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


def _material_detail(request, app, view, current, versions, revision, history, *, can_manage, can_publish):
    """Zeigt den echten Zeitstrahl. Selten gebrauchte Aktionen sind eingeklappt."""
    path = f"/classroom/ansichten/{view.id}"
    name = html.escape(view.name)
    status = "wird automatisch aktualisiert" if view.follow_release else (
        f"Version {versions.index(current) + 1} von {len(versions)}")
    if not view.published:
        zugang = "Entwurf, nur für dich sichtbar"
    elif view.rules.learning:
        zugang = "Veröffentlicht, Dateien und Übungen mit Code"
    else:
        zugang = "Veröffentlicht, Zeitstrahl ohne Downloads"
    aktionen = []
    if can_manage:
        aktionen.append(f"<a href='{path}/bearbeiten'>Inhalte bearbeiten</a>")
    aktionen.append(f"<a href='{path}/vorschau' target='_blank' rel='noopener'>Als Schüler ansehen</a>")
    if view.published:
        aktionen.append(_public_link(view))
    body = (seitenwechsel(view.kind, len(list_auftraege(app.state.db, request.state.lehrer_id)))
            + f"<h1>{name}</h1><p>{zugang} · {status}</p>"
            + f"<p class='view-links'>{' · '.join(aktionen)}</p>")
    if can_publish and not view.published:
        body += (f"<form method='post' action='{path}/veroeffentlichen'>{revision}"
                 "<button>Veröffentlichen</button></form>")
    body += ("<h2>Zeitstrahl</h2>"
             f"<iframe class='view-timeline' src='{path}/vorschau' title='Zeitstrahl {name}'></iframe>")
    if can_manage:
        if view.follow_release:
            updates = ("<p>Neue Materialien werden automatisch übernommen. "
                       "Eine Versionswahl beendet die automatische Aktualisierung.</p>")
        else:
            updates = (f"<form method='post' action='{path}/folgen'>{revision}"
                       "<p>Diese Ansicht bleibt auf der gewählten Version. Bei automatischer Aktualisierung "
                       "gelten deine Filter auch für neue Inhalte und die veröffentlichte Ansicht.</p>"
                       "<button>Neue Materialien automatisch übernehmen</button></form>")
        rollback = (f"<form method='post' action='{path}/rollback'>{revision}"
                    "<button type='submit'>Vorherige Version wiederherstellen</button></form>"
                    if versions.index(current) > 0 else "")
        hinweis = ("<p>Änderungen an Name und Version sind sofort öffentlich sichtbar.</p>"
                   if view.published else "")
        body += (f"<details class='view-more'><summary>Versionen und Aktualisierung</summary>{hinweis}{updates}"
                 f"<ul class='view-releases'>{''.join(history)}</ul>{rollback}</details>"
                 "<details class='view-more'><summary>Umbenennen oder löschen</summary>"
                 f"<form method='post' action='{path}/umbenennen' class='view-form'>{revision}"
                 f"<label><span>Name</span><input name='name' required maxlength='{MAX_VIEW_NAME}' "
                 f"value='{html.escape(view.name, quote=True)}'></label><button type='submit'>Umbenennen</button></form>"
                 f"<form method='post' action='{path}/loeschen'>{revision}"
                 "<p>Der Link verfällt. Die Inhalte bleiben erhalten.</p>"
                 "<button type='submit'>Ansicht löschen</button></form></details>")
    if can_publish and view.published:
        body += ("<details class='view-more'><summary>Veröffentlichung zurückziehen</summary>"
                 "<p>Der Link ist danach nicht mehr erreichbar.</p>"
                 f"<form method='post' action='{path}/zurueckziehen'>{revision}"
                 "<button>Veröffentlichung zurückziehen</button></form></details>")
    return body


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
    latest, denied = _owned(request, app, kind, view_id)
    if denied:
        return denied
    if latest != view:
        return RedirectResponse(f"{basis}/{view_id}", status_code=303)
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
    publication = _public_link(view)
    if can_publish:
        action, label = (("zurueckziehen", "Veröffentlichung zurückziehen") if view.published
                         else ("veroeffentlichen", "Veröffentlichen"))
        publication += (f"<form method='post' action='{basis}/{view.id}/{action}'>{revision}"
                        f"<button>{label}</button></form>")
    history = []
    for nummer, release_id in reversed(list(enumerate(versions, 1))):
        aktiv = release_id == current and not view.follow_release
        history.append(
            f"<li>Version {nummer} <code>{html.escape(release_id[:12])}</code> "
            f"<form method='post' action='{basis}/{view.id}/release' class='inline'>{revision}"
            f"<input type='hidden' name='release_id' value='{release_id}'>"
            f"<button type='submit' {'disabled' if aktiv else ''}>"
            f"{'Verwendet' if aktiv else 'Version verwenden'}</button>"
            "</form></li>"
        )
    if kind == "material":
        body = _material_detail(request, app, view, current, versions, revision, history,
                                can_manage=can_manage, can_publish=can_publish)
        return HTMLResponse(_cr_page(view.name, body, request, app))
    position = versions.index(current)
    rollback = (f"<form method='post' action='{basis}/{view.id}/rollback' class='inline'>{revision}"
                "<button type='submit'>Vorherige Version wiederherstellen</button></form>" if position > 0 else "")
    body = (seitenwechsel(kind, len(list_auftraege(app.state.db, request.state.lehrer_id)))
            + f"<h1>{html.escape(view.name)}</h1><p><code>{html.escape(view.scope)}</code> · "
            + f"Verwendete Version: <code>{html.escape(current[:12])}</code></p>"
            + publication
            + ("<p>Änderungen an Name und Version sind sofort öffentlich sichtbar.</p>" if view.published else "")
            + "<section><h2>Gliederungsvorschau</h2>"
            + "<p class='hint'>Nur öffentliche Titel und Struktur; Lösungen, verborgene Kapitel und Dateiinhalte sind ausgenommen.</p>"
            + _outline_html(outline) + "</section>")
    if can_manage:
        body += (
            f"<h2>Versionsverlauf</h2><ul class='view-releases'>{''.join(history)}</ul>{rollback}"
            + f"<h2>{texte['singular']} verwalten</h2>"
            + f"<form method='post' action='{basis}/{view.id}/umbenennen' class='view-form'>{revision}"
            + f"<label><span>Name</span><input name='name' required maxlength='{MAX_VIEW_NAME}' "
            + f"value='{html.escape(view.name, quote=True)}'></label><button type='submit'>Umbenennen</button></form>"
            + f"<form method='post' action='{basis}/{view.id}/loeschen'>{revision}"
            + f"<button type='submit'>{texte['singular']} löschen (Inhalte bleiben erhalten)</button></form>"
            + "<p class='hint'>Version verwenden und Vorherige Version wiederherstellen ändern nur die Versionsauswahl. "
              "Eine verbundene Domain wird dadurch nicht automatisch umgestellt.</p>")
    return HTMLResponse(_cr_page(view.name, body, request, app))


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
    return RedirectResponse(f"{basis}/{view_id}", status_code=303)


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
    body = (f"<h1>{html.escape(view.name)}</h1>"
            + "<p class='hint'>Öffentliche Gliederung ohne Downloads, Lösungen oder verborgene Kapitel.</p>"
            + _outline_html(outline))
    return HTMLResponse(_cr_page(view.name, body, request, app), headers={"Cache-Control": "no-store"})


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
