"""Private Unterrichtsplanung. Öffentliche Ansichten bleiben reine Schüleransichten."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
import json
import os
import re
from urllib.parse import quote, urlsplit

from classroom_core.catalog import classroom_reader, normalize_paths_for_release
from classroom_core.catalog.outline import editable_outline
from classroom_core.catalog.manifest_v1 import placement_v1
from classroom_core.catalog.release import release_reader, ReleaseError, ReleaseNotFoundError, ReleaseStateError
from classroom_core.view_releases import select_release_details
from classroom_core.classroom_basis import (KLASSE_RE, MAX_TITEL, MAX_POSITIONEN, DEFAULT_EXPIRES_DAYS,
                                           MAX_EXPIRES_DAYS, position_url)
from classroom_core.view_rules import apply_rules, entries
from classroom_core.view_store import get_view, list_views, permitted
from classroom_core.classroom_basis import ClassroomError

from .erweiterungspunkte import arten
from .material_zeitstrahl import _lesson


def bereich(scope):
    if KLASSE_RE.fullmatch(scope):
        return f"Klasse {int(scope[-2:])}"
    return escape(scope.removeprefix("kurs-").replace("-", " "))


def zugang(view):
    if not view.published:
        return "Entwurf · nur für dich"
    if view.kind == "course":
        return "Veröffentlicht · Kursgliederung"
    return "Veröffentlicht · Dateien und Übungen nur mit Code" if view.rules.learning else "Veröffentlicht · Zeitstrahl ohne Downloads"


def zuletzt_besucht(db, owner):
    return dict(db.execute("""SELECT z.ansicht,z.besucht FROM classroom_zuletzt z
        JOIN classroom_views v ON v.id=z.ansicht WHERE v.lehrer_id=?""", (owner,)))


def startkarten(db, owner):
    from .lerngruppen import zuordnungen
    verbunden = zuordnungen(db, owner)
    zuletzt = zuletzt_besucht(db, owner)
    teile = ['<div class="startkarten">']
    for kind, title, path in [("material", "Material", "ansichten"), ("course", "Kurse", "kurse")]:
        if kind not in arten():
            continue
        views = [v for v in list_views(db, owner_id=owner, kind=kind)
                 if permitted(db, owner, kind, v.scope, "read")]
        teile.append(f'<section><h2><a href="/classroom/{path}">{title} →</a></h2>')
        for view in sorted(views, key=lambda v: (zuletzt.get(v.id, 0), v.updated), reverse=True):
            namen = [name for _, name in verbunden.get(view.id, [])]
            teile.append(f'<a class="startlink" data-gruppen="{escape(json.dumps(namen))}" data-ansicht="{view.id}" href="/classroom/{path}/{view.id}">'
                         f'<strong>{escape(view.name)}</strong><small>{zugang(view)}</small></a>')
        if views:
            teile.append('<p hidden class="ohne-zuordnung">Noch keine Zuordnung für diese Gruppe. '
                         f'<a href="/classroom/{path}">Alle anzeigen</a></p>')
        if not views:
            teile.append(f'<a href="/classroom/{path}">Freigaben und Entwürfe ansehen</a>')
        teile.append('</section>')
    return "".join(teile) + "</div>"


def leselink(scope, item, releases=()):
    """Gleiche freigegebene Lesefassungen in Katalog und Unterrichtsplanung.

    Klassen in `releases` haben keine Dateien im Webroot: ihre Seiten liefert Classroom selbst aus."""
    url = item.get("url")
    if item.get("kind") not in ("presentation", "qmd") or not isinstance(url, str) or not url:
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc:
        return url if parsed.scheme in ("http", "https") and parsed.netloc else None
    if url.startswith("/") or ".." in parsed.path.split("/") or "\\" in url:
        return None
    if scope in releases:
        return f"/classroom/seite/{scope}?seite={quote(url, safe='')}"
    return f"/{scope}/{url}"


def _ziele(reader, view, catalog, releases=()):
    """Nur eindeutige, im aktiven Classroom-Katalog ausführbare Lernapps übernehmen."""
    scopes = [view.scope] if view.kind == "material" else reader.scopes()
    index = defaultdict(list)
    links = {}
    for scope in scopes:
        if not KLASSE_RE.fullmatch(scope):
            continue
        aktiv = reader.catalog(scope)
        if not aktiv:
            continue
        if view.kind == "material" and aktiv != catalog:
            try:
                if normalize_paths_for_release(aktiv) != catalog:
                    continue
            except ValueError:
                continue
        haeufigkeit = Counter((c.collection_id, p.attrs.get("set")) for c, s, p in aktiv.placement_refs()
                              if s.slug == "uebungen" and isinstance(p.attrs.get("set"), str))
        for lesson, section, p in aktiv.placement_refs():
            item = aktiv.items[p.material_id]
            if (view.kind == "material" and section.slug == "material" and not section.hidden
                    and item.visibility == "public" and item.kind in ("presentation", "qmd") and aktiv.legacy_v1):
                link = leselink(scope, placement_v1(aktiv, section.slug, p), releases)
                if link:
                    links[p.placement_id] = link
            if (section.hidden or section.slug != "uebungen" or item.visibility != "public"
                    or item.player != "lernapp" or item.kind == "loesung"):
                continue
            key, url = p.attrs.get("set"), p.attrs.get("url")
            if not isinstance(key, str) or not key or not isinstance(url, str):
                continue
            if haeufigkeit[lesson.collection_id, key] != 1:
                continue
            parts = (scope, lesson.collection_id, key)
            if any("|" in part or part.strip() != part or len(part.splitlines()) != 1 for part in parts):
                continue
            href = position_url({"klasse": scope, "url": url})
            if not re.fullmatch(r"/klasse-\d{2}/apps/[a-z0-9_]+\.html", urlsplit(href).path):
                continue
            index[p.placement_id if view.kind == "material" else p.material_id].append(("|".join(parts), href))
    return index, links


def _pdfs(envelope):
    """Einsatzschlüssel -> (Token, Pfad, Artefakt) der PDF-Fassung öffentlicher Materialien."""
    catalog, result = envelope.catalog, {}
    for _, section, p in catalog.placement_refs():
        item = catalog.items[p.material_id]
        if section.hidden or item.visibility != "public" or item.category not in ("material", "support"):
            continue
        for file in catalog.version_of(p).files:
            if file.role == "pdf" and file.href in envelope.artifacts:
                token = sha256(f"{envelope.release_id}/{file.href}".encode()).hexdigest()
                result[sha256(p.placement_id.encode()).hexdigest()] = token, file.href, envelope.artifacts[file.href]
    return result


def pdf_datei(settings, view, token):
    """Nur PDFs lesen, die diese Ansicht anzeigt. Kein Dateipfad stammt aus der Anfrage."""
    selection = select_release_details(
        settings.release_root, view.scope, "material", view.selected_release, preview=True)
    dateien = _pdfs(selection)
    sichtbar = {entry.get("pdf") for lesson in apply_rules(
        selection.outline, view.rules, extras={key: {"pdf": datei[0]} for key, datei in dateien.items()})
        for entry in entries(lesson)}
    for kennung, href, artifact in dateien.values():
        if kennung == token and token in sichtbar:
            data = selection.read_artifact(href)
            if not data.startswith(b"%PDF-"):
                raise ReleaseStateError("Datei ist kein PDF.")
            return data
    raise ReleaseNotFoundError("Material nicht gefunden.")


def planung(settings, view, current, reader=None):
    """Zuordnung über die Einsatzkennung. Nur die gefilterte Gliederung gelangt ins HTML."""
    # Dieselbe geprüfte Metadatenprojektion wie in der Vorschau, ohne Paketdateien.
    selection = select_release_details(
        settings.release_root, view.scope, view.kind, current, preview=view.kind == "material")
    state, projection, catalog = selection.state, selection.outline, selection.catalog
    geeignet = any(item.player == "lernapp" or item.kind in ("presentation", "qmd") or (view.kind == "course" and item.player != "h5p"
                    and not item.material_id.startswith("h5p:")) for item in catalog.items.values())
    index, links = {}, {}
    if geeignet and state.current == current:
        index, links = _ziele(reader or classroom_reader(settings), view, catalog,
                               settings.catalog_release_classes)
    extras = {}
    for _, _, p in catalog.placement_refs():
        if view.kind == "course" and catalog.items[p.material_id].player == "h5p":
            continue
        ziele = index.get(p.placement_id if view.kind == "material" else p.material_id, [])
        if p.placement_id in links:
            extras[sha256(p.placement_id.encode()).hexdigest()] = {"leselink": links[p.placement_id]}
        if len(ziele) == 1:
            extras[sha256(p.placement_id.encode()).hexdigest()] = {"ziel": ziele[0]}
    if view.kind == "material":
        for key, (token, _, _) in _pdfs(selection).items():
            extras.setdefault(key, {})["pdf"] = f"/classroom/ansichten/{view.id}/pdf/{token}"
        return apply_rules(projection, view.rules, extras=extras), ""
    bearbeitbar = editable_outline(catalog)
    for lesson in bearbeitbar:
        for entry in entries(lesson):
            entry.update(extras.get(entry.pop("key"), {}))
    basis = os.environ.get("OM_KURSRAUM_URL", "").rstrip("/")
    link = ""
    try:
        ziel = urlsplit(basis)
    except ValueError:
        ziel = None
    if ziel and ziel.scheme == "https" and ziel.hostname and not (ziel.query or ziel.fragment or ziel.username):
        slug = quote(catalog.collections[0].collection_id, safe="")
        link = (f'<a class="knopf" href="{escape(basis)}/course/{slug}" target="_blank" '
                'rel="noopener noreferrer">Im Kursraum öffnen ↗</a>')
    return bearbeitbar, link


def pruefe_auswahl(db, settings, owner, form, reader):
    """Erneut mit aktuellen Rechten, Filtern und demselben Katalog wie beim Speichern prüfen."""
    konflikt = ClassroomError(409, "Die Auswahl hat sich geändert. Bitte öffne die Unterrichtsplanung erneut.")
    ident = form.get("planung", "")
    if not re.fullmatch(r"[0-9]{1,18}", ident) or settings.product != "classroom":
        raise konflikt
    view = get_view(db, int(ident), owner_id=owner)
    if (not view or not permitted(db, owner, view.kind, view.scope, "read")
            or str(view.revision) != form.get("stand")):
        raise konflikt
    try:
        aktuell = release_reader(settings.release_root).store.state(view.scope)["current"]
        if not aktuell or aktuell != form.get("fassung") or view.selected_release not in (None, aktuell):
            raise konflikt
        plan, _ = planung(settings, view, aktuell, reader)
    except ReleaseError:
        raise konflikt from None
    erlaubt = {entry["ziel"][0]: entry for lesson in plan for entry in entries(lesson) if "ziel" in entry}
    werte = list(dict.fromkeys(form.getlist("pos")))
    if not werte or any(w not in erlaubt for w in werte):
        raise konflikt
    return {w: erlaubt[w] for w in werte}


def stufe(title):
    match = re.match(r"^Nr\.\s*\d+\s*(★{1,3})", title)
    if match:
        return len(match[1])
    match = re.search(r"\bStufe\s+(\d{1,2})\b", title, re.I)
    return int(match[1]) if match else 0


def _eintrag(entry):
    label = escape(entry["title"])
    typ = {"worksheet": "Arbeitsblatt", "presentation": "Folien", "support": "Fördermaterial",
           "exercise": "Übung", "h5p": "H5P", "lernapp": "Übung"}.get(entry["kind"], entry["kind"])
    links = []
    if "leselink" in entry:
        aktion = "Präsentieren" if entry["kind"] == "presentation" else "Lesen"
        links.append((entry["leselink"], aktion))
    if "pdf" in entry:
        links.append((entry["pdf"], "PDF öffnen"))
    if links:
        return f"<li><span>{label}</span>" + "".join(
            f'<a href="{escape(href)}" target="_blank" rel="noopener noreferrer">{aktion} ↗</a>'
            for href, aktion in links) + "</li>"
    if "ziel" not in entry:
        return f"<li><span>{label}</span><small>{escape(typ)}</small></li>"
    wert, href = entry["ziel"]
    level = stufe(entry["title"])
    return (f'<li data-anker="{_anker(wert)}"><label><input type="checkbox" name="pos" value="{escape(wert)}" data-stufe="{level}" checked> {label}</label>'
            f'<a href="{escape(href)}" target="_blank" rel="noopener">Ausprobieren ↗</a></li>')


def _anker(wert):
    return "uebung-" + sha256(wert.encode()).hexdigest()[:20]


def begleitkurs(db, owner, ident):
    if not re.fullmatch(r"[1-9][0-9]{0,17}", str(ident)):
        return None
    view = get_view(db, int(ident), owner_id=owner)
    if view and view.kind == "course" and view.kind in arten() and permitted(db, owner, view.kind, view.scope, "read"):
        return view
    return None


def ursprung(db, owner, positionen, gruppe=None, *, dashboard=False):
    """Die Lehrkraft kann zum zugehörigen Unterricht zurückkehren, solange sie Leserechte hat."""
    if not positionen:
        return ""
    pos = positionen[0]
    if dashboard or "begleitkurs" in pos:
        kurs = begleitkurs(db, owner, pos.get("begleitkurs", pos.get("planung")))
        if kurs:
            return f'<a href="/classroom/kurse/{kurs.id}?lerngruppe={gruppe or ""}">Zum Kursdashboard · {escape(kurs.name)}</a>'
        if "begleitkurs" in pos:
            return ""
        # Bei Materialaufträgen bleibt der bisherige Unterrichtslink erhalten.
    if not isinstance(pos.get("planung"), int):
        return ""
    view = get_view(db, pos["planung"], owner_id=owner)
    if not view or view.kind not in arten() or not permitted(db, owner, view.kind, view.scope, "read"):
        return ""
    path = "ansichten" if view.kind == "material" else "kurse"
    ziel = _anker("|".join((pos["klasse"], pos["stunde"], pos["set"])))
    return f'<a href="/classroom/{path}/{view.id}#{ziel}">Zum Unterricht · {escape(view.name)}</a>'


def _stufenwahl(items):
    teile = []
    stufen = sorted({stufe(e["title"]) for e in items if "ziel" in e} - {0})
    if stufen:
        optionen = "".join(f'<option value="{n}">Stufe {n}</option>' for n in stufen)
        teile.append('<label>Übungen auswählen<select class="stufenwahl"><option value="">Alle Stufen</option>'
                     + optionen + '</select></label>')
    return "".join(teile)


def auftragsfelder(title):
    return f"""<div class="plan-form">
          <label>Titel<input name="titel" required maxlength="{MAX_TITEL}" value="{escape(title[:MAX_TITEL])}"></label>
          <label>Gruppe im Titel<input name="gruppe" list="plangruppen" maxlength="24" placeholder="z. B. 6a"></label>
          <label>Zugang<select name="modus"><option value="code">Mit Beitrittscode</option>
            <option value="lti">Über Moodle</option><option value="beide">Code und Moodle</option></select></label>
          <label>Gültig für (Tage)<input name="tage" type="number" min="1" max="{MAX_EXPIRES_DAYS}" value="{DEFAULT_EXPIRES_DAYS}"></label></div>
          <button type="submit" data-limit="{MAX_POSITIONEN}">Auftrag erstellen</button>"""


def _auftrag(title, ziele, auftraege):
    teile = []
    if ziele:
        teile.append(auftragsfelder(title))
    else:
        teile.append('<p class="hinweis">Keine eindeutig zugeordnete Übung im aktuellen Classroom-Katalog.</p>')
    teile.append('</form>')
    if not ziele:
        teile.append(f'<a class="begleiten" href="/classroom?neu=1&amp;kapitel={quote(title[:MAX_TITEL], safe="")}#katalog">Begleitauftrag im Katalog zusammenstellen →</a>')
    treffer = [a for a in auftraege if any("|".join((p.get("klasse", ""), p.get("stunde", ""), p.get("set", ""))) in ziele
                                           for p in a["positionen"])]
    if treffer:
        teile.append('<h4>Aufträge mit diesen Übungen</h4>')
        for a in treffer:
            teile.append(f'<p><a href="/classroom/auftraege/{a["id"]}">{escape(a["titel"])}</a> · '
                         f'<a href="/classroom/auftraege/{a["id"]}#auswertung">Auswertung</a></p>')
    return "".join(teile)


def _materialstunde(lesson, auftraege, quelle, images, first):
    items = list(entries(lesson))
    ziele = {e["ziel"][0] for e in items if "ziel" in e}

    def formular(content):
        teile = ['<form class="stundenwahl" method="post" action="/classroom/auftraege">', content]
        # Lesefassungen und Sonderfälle außerhalb der Übungsspalte bleiben erreichbar.
        extra = [e for e in items if e.get("display") != "exercises" and ("leselink" in e or "pdf" in e or "ziel" in e)]
        if extra:
            teile.append('<ul class="lesefassungen">' + "".join(_eintrag(e) for e in extra) + '</ul>')
        if ziele:
            teile.append('<div class="plan-auswahl"><button type="button" class="auswahl-wechsel">Auswahl aufheben</button>'
                         + _stufenwahl(items) + '<output aria-live="polite"></output></div>')
        teile.append(quelle)
        teile.append(_auftrag(lesson["title"], ziele, auftraege))
        return "".join(teile)

    return _lesson(lesson, images, exercise_row=_eintrag, wrap_content=formular, expanded=first)


def unterricht_html(outline, auftraege, view, current, gruppenwahl=""):
    quelle = (f'<input type="hidden" name="planung" value="{view.id}">'
              f'<input type="hidden" name="stand" value="{view.revision}">'
              f'<input type="hidden" name="fassung" value="{current}">' + gruppenwahl)
    if not outline:
        return "<p>Keine öffentlichen Inhalte in dieser Version.</p>"
    gruppen = sorted({m[1] for a in auftraege if (m := re.match(r"^\[([^\[\]]{1,24})\] ", a["titel"]))})
    suche = ('<div class="plan-suche"><input type="search" aria-label="Zeitstrahl durchsuchen" '
             'data-suche=".materialplan .zeile" placeholder="Suchen …">'
             '<button type="button" data-alle hidden>Alle öffnen</button></div>')
    teile = ['<datalist id="plangruppen">' + ''.join(f'<option>{escape(g)}</option>' for g in gruppen) + '</datalist>',
             suche, '<p class="suchleer" hidden>Keine passenden Inhalte.</p>']
    bilder = f"/classroom/ansichten/{view.id}/vorschau/bild"
    teile.append('<div class="materialplan">')
    for index, lesson in enumerate(outline):
        teile.append(_materialstunde(lesson, auftraege, quelle, bilder, index == 0))
    return "".join(teile) + "</div>"


def vergleich(alt, neu):
    def inhalte(outline):
        return Counter((lesson["title"], section["title"], e["title"], e["kind"])
                       for lesson in outline for section in lesson["sections"] for e in section["entries"])
    vorher, danach = inhalte(alt), inhalte(neu)
    result = ["<p>Vergleich der sichtbaren Titel und ihrer Zuordnung. Änderungen am Dateiinhalt sind hier nicht erkennbar.</p>"]
    for titel, delta in [("Neu", danach - vorher), ("Entfallen", vorher - danach)]:
        result.append(f"<strong>{titel} ({delta.total()})</strong><ul>")
        for lesson, section, entry, _ in delta.elements():
            result.append(f"<li>{escape(lesson)} · {escape(section)} · {escape(entry)}</li>")
        result.append("</ul>")
    return "".join(result)


def verfuegbare_bereiche(root, kind):
    reader = release_reader(root)
    result = []
    for scope in reader.scopes():
        try:
            select_release_details(root, scope, kind)
        except ReleaseError:
            continue
        result.append(scope)
    return result
