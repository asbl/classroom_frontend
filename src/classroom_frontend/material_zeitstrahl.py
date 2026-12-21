"""Zeitstrahl für freigegebene Anzeigetexte, mit optionalen geschützten Vorschaubildern."""

import re
from collections import Counter
from datetime import date
from html import escape

from fastapi.responses import HTMLResponse

from classroom_core.classroom_basis import asset_version

_MONTHS = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")


def _date(value: str) -> str:
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return f'<span class="datum"><span>{escape(value)}</span></span>'
    return (f'<time class="datum" datetime="{day.isoformat()}"><b>{day.day:02}</b>'
            f'<span>{_MONTHS[day.month - 1]}</span></time>')


def _thumb(entry: dict, images: str) -> str:
    # Entspricht dem Fallback von thumbHtml im bisherigen Zeitstrahl.
    landscape = " quer" if entry.get("display") == "slides" else ""
    if entry.get("action") and entry.get("thumbnail"):
        return (f'<img class="thumb{landscape} klein" alt="" '
                f'data-bild="{entry["action"]["token"]}" decoding="async">')
    if images and entry.get("thumbnail"):
        src = escape(f'{images}/{entry["thumbnail"]}')
        return (f'<img class="thumb{landscape} klein" src="{src}" alt="" '
                'loading="lazy" decoding="async">')
    return f'<span class="thumb leer{landscape} klein" aria-hidden="true"></span>'


def _title(entry):
    title = escape(entry["title"])
    action = entry.get("action")
    if not action:
        return title
    token = action["token"]
    if action["progress"]:
        return (f'<button type="button" data-app="{token}" data-query="{escape(action["query"])}">'
                f'{title}</button> <span data-result="{token}"></span>')
    return f'<button type="button" data-pdf="{token}">{title} · PDF</button>'


def _documents(entries: list[dict], title: str, images: str, support: bool = False) -> str:
    if not entries:
        return ""
    style = " foerder" if support else ""
    rows = "".join(f'<li class="bzeile">{_thumb(entry, images)}'
                   f'<span class="bzeile-titel">{_title(entry)}</span></li>'
                   for entry in entries)
    return f'<h3 class="spalten-kopf{style}">{title}</h3><ul class="bzeilen{style}">{rows}</ul>'


def _exercise_groups(entries: list[dict], sheets: list[dict], images: str) -> str:
    # Wie im alten Zeitstrahl bestimmt die Blattreihenfolge die Übungsgruppen.
    documents = {}
    for sheet in sheets:
        documents.setdefault(sheet["title"], sheet)
    groups = {title: {} for title in documents}
    groups[None] = {}
    for entry in entries:
        title = entry["title"]
        number = re.match(r"^Nr\.\s*([0-9]+)\s*(★{0,3})\s*[:–-]?\s*(.*)$", title)
        key = (number[1], "") if number else ("", title)
        level = max(1, len(number[2])) if number else 1
        name = number[3] if number and number[3] else title
        group = groups.get(entry.get("sheet"), groups[None])
        group.setdefault(key, []).append((entry, name, level))

    result = ['<h3 class="spalten-kopf">Online üben</h3>']
    for sheet, numbers in groups.items():
        if not numbers:
            continue
        thumb = _thumb(documents[sheet], images) if sheet else ""
        result.append(f'<div class="ue-gruppe"><p class="ue-gruppe-kopf">{thumb}'
                      f'{escape(sheet or "Weitere Übungen")}</p>')
        for (number, _), variants in numbers.items():
            label = f"Nr. {number}" if number else "•"
            name = escape(variants[0][1])
            rows = "".join(f"<li>{_title(entry)}</li>" for entry, _, _ in variants)
            levels = Counter(level for _, _, level in variants)
            dots = "".join(f'<span class="stufenzahl stufe-{level}" role="img" '
                           f'aria-label="Stufe {level}, Anzahl {count}">{count}</span>'
                           for level, count in sorted(levels.items()))
            result.append(f'<details class="nr-zeile"><summary><span class="nr-titel"><b>{label}</b>'
                          f'<span class="nr-name">{name}</span></span>'
                          f'<span class="nr-stand"><span class="punkte">{dots}</span></span>'
                          f'</summary><ul>{rows}</ul></details>')
        result.append("</div>")
    return "".join(result)


def _lesson(lesson: dict, images: str) -> str:
    groups = {"sheets": [], "slides": [], "support": [], "exercises": []}
    documents = []
    for section in lesson["sections"]:
        for entry in section["entries"]:
            groups[entry.get("display", "sheets")].append(entry)
            if entry.get("display", "sheets") in ("sheets", "support") and entry["kind"] != "support":
                documents.append(entry)
    sheets, support, slides = groups["sheets"], groups["support"], groups["slides"]
    exercises = groups["exercises"]
    left = _documents(sheets, "Blätter", images) + _documents(support, "Fördermaterial", images, True)
    if slides:
        left += '<p class="ausserdem">' + " · ".join(_title(e) for e in slides) + "</p>"
    right = count = ""
    if exercises:
        label = "1 Übung" if len(exercises) == 1 else f"{len(exercises)} Übungen"
        count = ('<span class="zeile-stand"><span class="balken" aria-hidden="true"></span>'
                 f'<span class="stand offen">{label}</span></span>')
        right = _exercise_groups(exercises, documents, images)
    columns = "".join(f'<div class="spalte">{content}</div>' for content in (left, right) if content)
    single = "" if left and right else " eine"
    thumbs = "".join(_thumb(e, images) for e in (documents + slides)[:4])
    topic = lesson.get("topic")
    subtitle = (f'<span class="stunde-thema">{escape(topic)}</span>'
                if topic and topic != lesson["title"] else "")
    return ('<details class="zeile"><summary>' + _date(lesson.get("date", ""))
            + f'<span class="zeile-text"><span class="stunde-titel">{escape(lesson["title"])}</span>'
              f'{subtitle}</span><span class="zeile-bilder">{thumbs}</span>{count}</summary>'
              f'<div class="zeile-inhalt"><div class="spalten{single}">{columns}</div></div></details>')


def timeline_html(lessons, images=""):
    return ('<div class="zeilen">' + "".join(_lesson(lesson, images) for lesson in lessons) + "</div>" if lessons else
                '<div class="karte leer"><h2>Noch keine Stunden</h2>'
                '<p>Sobald deine Lehrkraft etwas freigibt, steht es hier.</p></div>')


def material_page(name: str, outline: list[dict], *, images: str = "", learning=False, portal=False) -> HTMLResponse:
    timeline = timeline_html(outline, images)
    title = escape(name)
    access = ""
    footer = "Online-Material · Vorschau ohne Downloads"
    if learning:
        footer = "Online-Material"
        if portal:
            timeline = ""
            form = """
            <section id="hero" class="hero">
              <h1>Gib deinen Code ein</h1>
              <p class="lead">Du findest ihn an der Tafel oder auf deinem Blatt.</p>
              <form method="post" id="zugang" class="codeform">
                <label for="code-input">Dein Code</label>
                <div class="eingabe">
                  <input id="code-input" name="code" placeholder="XXXX-XXXX" autocomplete="off"
                         autocapitalize="characters" spellcheck="false" aria-describedby="code-hinweis" required>
                  <button type="submit">Los</button>
                </div>
                <p id="code-hinweis" class="hinweis">So sieht er aus: <span class="muster">ABCD-EFGH</span></p>
                <label class="merken"><input type="checkbox" id="code-merken">
                  <span>Code auf diesem Gerät merken</span></label>
              </form>
            </section>"""
        else:
            form = """
            <form method="post" id="zugang" class="karte">
              <label>Klassen- oder Einzelcode <input name="code" type="password" maxlength="9"
                     placeholder="XXXX-XXXX" autocomplete="off" required></label>
              <button>Material öffnen</button>
            </form>"""
        access = f"""
        <link rel="stylesheet" href="/classroom-lernen.css?v={asset_version()}">
        {form}
        <div id="lernen" hidden><span id="speicher"></span> <button id="abmelden">Abmelden</button></div>
        <p id="meldung" role="status"></p>
        <dialog id="uebung"><button id="zurueck">Zurück zum Zeitstrahl</button>
          <span id="ergebnis" role="status"></span></dialog>
        <script defer src="/classroom-lernen.js?v={asset_version()}"></script>"""
    page = f"""<!doctype html>
<html lang="de"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#17191d">
<meta name="robots" content="noindex, nofollow">
<title>{title + " · " if title else ""}Online-Material</title>
<link rel="stylesheet" href="/classroom-zeitstrahl.css?v={asset_version()}">
</head><body>
<header class="top"><span class="brand">Online&#8209;Material</span><h1 class="status">{title}</h1></header>
<main id="app">{access}<div id="timeline" class="timeline">{timeline}</div></main>
<footer class="fuss"><span>{footer}</span></footer>
</body></html>"""
    headers = {"Cache-Control": "no-store"}
    if learning:
        headers["Referrer-Policy"] = "same-origin"
        headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' blob:; "
                                              "frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
    return HTMLResponse(page, headers=headers)
