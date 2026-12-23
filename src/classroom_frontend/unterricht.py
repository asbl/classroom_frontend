"""Private Unterrichtsplanung. Öffentliche Ansichten bleiben reine Schüleransichten."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
import json
import os
import re
from urllib.parse import quote, urlsplit

from classroom_core.catalog import classroom_reader, normalize_paths_for_release
from classroom_core.catalog.outline import _outline
from classroom_core.catalog.manifest_v1 import placement_v1
from classroom_core.catalog.release import release_reader, ReleaseError
from classroom_core.view_releases import _selection
from classroom_core.classroom_basis import (KLASSE_RE, MAX_TITEL, MAX_POSITIONEN, DEFAULT_EXPIRES_DAYS,
                                           MAX_EXPIRES_DAYS, position_url)
from classroom_core.view_rules import apply_rules, entries
from classroom_core.view_store import get_view, list_views, permitted
from classroom_core.classroom_basis import ClassroomError

from .material_zeitstrahl import _lesson


def bereich(scope):
    if KLASSE_RE.fullmatch(scope):
        return f"Klasse {int(scope[-2:])}"
    return escape(scope.removeprefix("kurs-").replace("-", " "))


def zugang(view):
    if not view.published:
        return "Entwurf · nur für dich"
    if view.kind == "course":
        return "Öffentlich · Kursgliederung"
    return "Öffentlich · Dateien und Übungen mit Code" if view.rules.learning else "Öffentlich · Zeitstrahl ohne Downloads"


def startkarten(db, owner):
    from .lerngruppen import zuordnungen
    verbunden = zuordnungen(db, owner)
    zuletzt = dict(db.execute("""SELECT z.ansicht,z.besucht FROM classroom_zuletzt z
        JOIN classroom_views v ON v.id=z.ansicht WHERE v.lehrer_id=?""", (owner,)))
    teile = ['<div class="startkarten">']
    for kind, title, path in [("material", "Material", "ansichten"), ("course", "Kurse", "kurse")]:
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


def leselink(scope, item):
    """Gleiche freigegebene Lesefassungen in Katalog und Unterrichtsplanung."""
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
    return f"/{scope}/{url}"


def _ziele(reader, view, catalog):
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
                link = leselink(scope, placement_v1(aktiv, section.slug, p))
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


def planung(settings, view, current, reader=None):
    """Zuordnung über die Einsatzkennung. Nur die gefilterte Gliederung gelangt ins HTML."""
    # Dieselbe geprüfte Metadatenprojektion wie in der Vorschau, ohne Paketdateien.
    _, _, state, _, projection, _, envelope = _selection(
        settings.release_root, view.scope, view.kind, current, view.kind == "material")
    catalog = envelope.catalog
    geeignet = any(item.player == "lernapp" or item.kind in ("presentation", "qmd") or (view.kind == "course" and item.player != "h5p"
                    and not item.material_id.startswith("h5p:")) for item in catalog.items.values())
    index, links = {}, {}
    if geeignet and state.current == current:
        index, links = _ziele(reader or classroom_reader(settings), view, catalog)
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
        return apply_rules(projection, view.rules, extras=extras), ""
    bearbeitbar = _outline(catalog, editable=True)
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
    if "leselink" in entry:
        aktion = "Präsentieren" if entry["kind"] == "presentation" else "Lesen"
        return (f'<li><span>{label}</span><a href="{escape(entry["leselink"])}" '
                f'target="_blank" rel="noopener noreferrer">{aktion} ↗</a></li>')
    if "ziel" not in entry:
        return f"<li><span>{label}</span><small>{escape(typ)}</small></li>"
    wert, href = entry["ziel"]
    level = stufe(entry["title"])
    return (f'<li data-anker="{_anker(wert)}"><label><input type="checkbox" name="pos" value="{escape(wert)}" data-stufe="{level}" checked> {label}</label>'
            f'<a href="{escape(href)}" target="_blank" rel="noopener">Ausprobieren ↗</a></li>')


def _anker(wert):
    return "uebung-" + sha256(wert.encode()).hexdigest()[:20]


def ursprung(db, owner, positionen):
    """Die Lehrkraft kann zum zugehörigen Unterricht zurückkehren, solange sie Leserechte hat."""
    if not positionen or not isinstance(positionen[0].get("planung"), int):
        return ""
    pos = positionen[0]
    view = get_view(db, pos["planung"], owner_id=owner)
    if not view or not permitted(db, owner, view.kind, view.scope, "read"):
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


def _auftrag(title, ziele, auftraege, kurs):
    teile = []
    if ziele:
        teile.append(f"""<div class="plan-form">
          <label>Titel<input name="titel" required maxlength="{MAX_TITEL}" value="{escape(title[:MAX_TITEL])}"></label>
          <label>Gruppe im Titel<input name="gruppe" list="plangruppen" maxlength="24" placeholder="z. B. 6a"></label>
          <label>Zugang<select name="modus"><option value="code">Mit Beitrittscode</option>
            <option value="lti">Über Moodle</option><option value="beide">Code und Moodle</option></select></label>
          <label>Löschfrist in Tagen<input name="tage" type="number" min="1" max="{MAX_EXPIRES_DAYS}" value="{DEFAULT_EXPIRES_DAYS}"></label></div>
          <button type="submit" data-limit="{MAX_POSITIONEN}">Auftrag erstellen</button>""")
    else:
        teile.append('<p class="hinweis">Keine eindeutig zugeordnete Übung im aktuellen Classroom-Katalog.</p>')
    teile.append('</form>')
    if kurs or not ziele:
        teile.append(f'<a class="begleiten" href="/classroom?neu=1&amp;kapitel={quote(title[:MAX_TITEL], safe="")}#katalog">Begleitauftrag im Katalog zusammenstellen →</a>')
    treffer = [a for a in auftraege if any("|".join((p.get("klasse", ""), p.get("stunde", ""), p.get("set", ""))) in ziele
                                           for p in a["positionen"])]
    if treffer:
        teile.append('<h4>Aufträge mit diesen Übungen</h4>')
        for a in treffer:
            teile.append(f'<p><a href="/classroom/auftraege/{a["id"]}">{escape(a["titel"])}</a> · '
                         f'<a href="/classroom/auftraege/{a["id"]}#auswertung">Auswertung</a></p>')
    return "".join(teile)


def _kurskapitel(title, meta, items, auftraege, quelle):
    ziele = {e["ziel"][0] for e in items if "ziel" in e}
    gruppen = defaultdict(list)
    for e in items:
        gruppen[e.get("sheet", "")].append(e)
    teile = [f'<details class="einheit"><summary><strong>{escape(title)}</strong>'
             f'<small>{escape(meta)} · {len(items)} Inhalte · {len(ziele)} für Aufträge</small></summary>',
             '<form class="stundenwahl" method="post" action="/classroom/auftraege">' + quelle]
    teile.append(_stufenwahl(items))
    for sheet, group in gruppen.items():
        teile.append('<fieldset>')
        if sheet:
            teile.append(f'<legend>{escape(sheet)}</legend>')
        if sum("ziel" in e for e in group) > 1:
            teile.append('<button type="button" class="auswahl-wechsel">Auswahl aufheben</button>')
        teile.append('<ul>' + ''.join(_eintrag(e) for e in group) + '</ul></fieldset>')
    return "".join(teile) + _auftrag(title, ziele, auftraege, True) + "</details>"


def _materialstunde(lesson, auftraege, quelle, images, first):
    items = list(entries(lesson))
    ziele = {e["ziel"][0] for e in items if "ziel" in e}

    def formular(content):
        teile = ['<form class="stundenwahl" method="post" action="/classroom/auftraege">', content]
        # Lesefassungen und Sonderfälle außerhalb der Übungsspalte bleiben erreichbar.
        extra = [e for e in items if e.get("display") != "exercises" and ("leselink" in e or "ziel" in e)]
        if extra:
            teile.append('<ul class="lesefassungen">' + "".join(_eintrag(e) for e in extra) + '</ul>')
        if ziele:
            teile.append('<div class="plan-auswahl"><button type="button" class="auswahl-wechsel">Auswahl aufheben</button>'
                         + _stufenwahl(items) + '<output aria-live="polite"></output></div>')
        teile.append(quelle)
        teile.append(_auftrag(lesson["title"], ziele, auftraege, False))
        return "".join(teile)

    return _lesson(lesson, images, exercise_row=_eintrag, wrap_content=formular, expanded=first)


def unterricht_html(outline, auftraege, view, current, gruppenwahl=""):
    kurs = view.kind == "course"
    quelle = (f'<input type="hidden" name="planung" value="{view.id}">'
              f'<input type="hidden" name="stand" value="{view.revision}">'
              f'<input type="hidden" name="fassung" value="{current}">' + gruppenwahl)
    if not outline:
        return "<p>Keine öffentlichen Inhalte in dieser Version.</p>"
    gruppen = sorted({m[1] for a in auftraege if (m := re.match(r"^\[([^\[\]]{1,24})\] ", a["titel"]))})
    suche = ('<label class="plansuche">Inhalte suchen <input type="search" data-suche=".einheit" '
             'placeholder="Titel oder Thema"></label>' if kurs else
             '<div class="plan-suche"><input type="search" aria-label="Zeitstrahl durchsuchen" '
             'data-suche=".materialplan .zeile" placeholder="Suchen …">'
             '<button type="button" data-alle hidden>Alle öffnen</button></div>')
    teile = ['<datalist id="plangruppen">' + ''.join(f'<option>{escape(g)}</option>' for g in gruppen) + '</datalist>',
             suche, '<p class="suchleer" hidden>Keine passenden Inhalte.</p>']
    if not kurs:
        bilder = f"/classroom/ansichten/{view.id}/vorschau/bild"
        teile.append('<div class="materialplan">')
        for index, lesson in enumerate(outline):
            teile.append(_materialstunde(lesson, auftraege, quelle, bilder, index == 0))
        return "".join(teile) + "</div>"
    for lesson in outline:
        teile.append(f'<h3>{escape(lesson["title"])}</h3>')
        for i, section in enumerate(lesson["sections"], 1):
            teile.append(_kurskapitel(section["title"], f"Kapitel {i}", section["entries"], auftraege, quelle))
    return "".join(teile)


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
            _selection(root, scope, kind, None, False)
        except ReleaseError:
            continue
        result.append(scope)
    return result
