"""Formular und serverseitige Prüfung für die Materialauswahl einer Lehrkraft."""

from html import escape

from classroom_core.classroom_basis import asset_version
from classroom_core.view_rules import ViewRules, choices, entries

LABELS = {"subject": "Fach", "topic": "Thema", "subtopic": "Teilthema",
          "year": "Schuljahr", "category": "Materialart"}
CATEGORIES = {"sheets": "Blätter", "slides": "Folien", "support": "Fördermaterial",
              "exercises": "Online-Übungen"}


def parse_rules(form, outline, previous):
    options, keys = choices(outline)
    data = {}
    for field, values in options.items():
        value = form.get(field)
        if not isinstance(value, str) or value not in values | {"", getattr(previous, field)}:
            raise ValueError("Ungültiger Filter.")
        data[field] = value
    include, exclude = set(previous.include), set(previous.exclude)
    for name, value in form.multi_items():
        if not name.startswith("item-"):
            continue
        key = name[5:]
        if key not in keys or value not in ("auto", "include", "exclude"):
            raise ValueError("Ungültige Materialauswahl.")
        include.discard(key)
        exclude.discard(key)
        if value == "include":
            include.add(key)
        elif value == "exclude":
            exclude.add(key)
    return ViewRules(**data, order=form.get("order"), manual=form.get("manual") == "yes",
                     learning=form.get("learning") == "yes", include=include, exclude=exclude)


def _select(name, selected, options):
    rows = "".join(f"<option value='{escape(value)}'{' selected' if value == selected else ''}>"
                   f"{escape(label)}</option>" for value, label in options)
    return f"<select name='{escape(name)}'>{rows}</select>"


def _label(field, value):
    if field == "year":
        return f"{value}/{str(int(value) + 1)[-2:]}"
    if field == "category":
        return CATEGORIES[value]
    return value.replace("-", " ").capitalize() if value.islower() else value


def editor_html(view, release, outline):
    rules = view.rules
    options, _ = choices(outline)
    path = f"/classroom/ansichten/{view.id}"
    filters = []
    for field, label in LABELS.items():
        current = getattr(rules, field)
        values = options[field]
        items = [("", "Alle")] + [(v, _label(field, v)) for v in sorted(values)]
        if current and current not in values:
            items.append((current, _label(field, current) + " (fehlt in dieser Version)"))
        filters.append(f"<label>{label}{_select(field, current, items)}</label>")
    order = _select("order", rules.order, [("newest", "Neueste zuerst"), ("oldest", "Älteste zuerst")])
    groups = []
    for lesson in sorted(outline, key=lambda row: row.get("date", ""), reverse=True):
        rows = []
        for entry in entries(lesson):
            key = entry["key"]
            chosen = "include" if key in rules.include else "exclude" if key in rules.exclude else "auto"
            select = _select("item-" + key, chosen,
                             [("auto", "Nach Filter"), ("include", "Einblenden"), ("exclude", "Ausblenden")])
            category = CATEGORIES[entry.get("display", "sheets")]
            rows.append(f"<label><span>{escape(entry['title'])}<small>{category}</small></span>{select}</label>")
        groups.append(f"<details><summary>{escape(lesson.get('date', ''))} · {escape(lesson['title'])}"
                      f" ({len(rows)})</summary>{''.join(rows)}</details>")
    notice = ("Änderungen sind nach dem Speichern öffentlich sichtbar." if view.published else
              "Dein Entwurf bleibt bis zur Veröffentlichung privat.")
    return f"""
    <a href="{path}">← Zur Ansicht</a>
    <h1>{escape(view.name)}</h1>
    <p class="hint">{notice}</p>
    <div class="werkzeuge" id="entwurf" hidden>
      <button type="button" id="entwurf-sichern">Entwurf in diesem Tab sichern</button>
      <button type="button" id="entwurf-laden" hidden>Entwurf laden</button>
      <span role="status" id="entwurf-stand"></span>
    </div>
    <details class="hint"><summary>Technische Details</summary>
      {escape(view.scope)} · Version <code>{release[:12]}</code>
    </details>
    <div class="view-editor">
      <form method="post" action="{path}/probe" target="zeitstrahl" id="view-rules" data-key="{view.owner_id}-{view.id}-{view.revision}-{release}">
        <input type='hidden' name='revision' value='{view.revision}'>
        <input type='hidden' name='release' value='{release}'>
        <h2>Inhalte auswählen</h2>
        <div class="view-filters">{''.join(filters)}<label>Reihenfolge{order}</label></div>
        <p class="hint">Fehlende Fachangaben werden aus der Stunde ergänzt, wenn sie eindeutig sind.</p>
        <label class="view-manual"><input type="checkbox" name="manual" value="yes"{' checked' if rules.manual else ''}>
          Nur einzeln eingeblendete Materialien zeigen</label>
        <label class="view-manual"><input type="checkbox" name="learning" value="yes"{' checked' if rules.learning else ''}>
          PDFs und Übungen mit Klassen- oder Einzelcode freigeben</label>
        <p class="hint">Die Gliederung bleibt öffentlich. Für Dateien gilt die Klasse des Codes,
          bei zugeordneten Stunden zusätzlich die Lerngruppe. Lösungen bleiben gesperrt.</p>
        <div class="view-actions">
          <button type="submit">Vorschau aktualisieren</button>
          <button type="submit" formaction="{path}/bearbeiten" formtarget="_self">Auswahl speichern</button>
        </div>
        <h2>Einzelne Materialien</h2>
        <p class="hint">Einblenden und Ausblenden haben Vorrang vor den Filtern.</p>
        <div id="editor-auswahl" hidden>
          <label class="plansuche">Material suchen<input type="search" data-suche=".view-items details"
            placeholder="Stunde oder Material"></label>
          <div class="werkzeuge"><select id="sammelwert" aria-label="Regel für Treffer">
            <option value="include">Einblenden</option><option value="exclude">Ausblenden</option>
            <option value="auto">Nach Filter</option></select>
            <button type="button" id="sammeln">Auf Treffer anwenden</button></div>
          <p class="suchleer" hidden>Keine passenden Materialien.</p>
        </div>
        <div class="view-items">{''.join(groups) or '<p>Keine sichtbaren Materialien.</p>'}</div>
      </form>
      <section><h2>Vorschau</h2>
        <iframe title="Materialvorschau" name="zeitstrahl" src="{path}/vorschau"></iframe>
      </section>
    </div>
    <script defer src="/classroom-ansichten.js?v={asset_version()}"></script>"""
