"""Zeitstrahl für freigegebene Anzeigetexte, ohne Lernkonto oder Dateizugriff."""

import re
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


def _thumb(entry: dict) -> str:
    # Entspricht dem Fallback von thumbHtml im bisherigen Zeitstrahl.
    landscape = " quer" if entry.get("display") == "slides" else ""
    return f'<span class="thumb leer{landscape} klein" aria-hidden="true"></span>'


def _documents(entries: list[dict], title: str, support: bool = False) -> str:
    if not entries:
        return ""
    style = " foerder" if support else ""
    rows = "".join(f'<li class="bzeile">{_thumb(entry)}'
                   f'<span class="bzeile-titel">{escape(entry["title"])}</span></li>'
                   for entry in entries)
    return f'<h3 class="spalten-kopf{style}">{title}</h3><ul class="bzeilen{style}">{rows}</ul>'


def _exercise_groups(entries: list[dict]) -> str:
    groups = {}
    for entry in entries:
        title = entry["title"]
        number = re.match(r"^Nr\.\s*([0-9]+)\s*★{0,3}\s*[:–-]?\s*(.*)$", title)
        key = (number[1], "") if number else ("", title)
        group = groups.setdefault(entry.get("sheet"), {})
        group.setdefault(key, []).append((title, number[2] if number else title))

    result = ['<h3 class="spalten-kopf">Online üben</h3>']
    for sheet, numbers in groups.items():
        thumb = _thumb({}) if sheet else ""
        result.append(f'<div class="ue-gruppe"><p class="ue-gruppe-kopf">{thumb}'
                      f'{escape(sheet or "Weitere Übungen")}</p>')
        for (number, _), variants in numbers.items():
            if len(variants) == 1:
                result.append(f'<div class="bzeile">{escape(variants[0][0])}</div>')
                continue
            label = f"Nr. {number}" if number else "•"
            name = escape(variants[0][1])
            rows = "".join(f"<li>{escape(title)}</li>" for title, _ in variants)
            result.append(f'<details class="nr-zeile"><summary><span class="nr-titel"><b>{label}</b>'
                          f'<span class="nr-name">{name}</span></span></summary><ul>{rows}</ul></details>')
        result.append("</div>")
    return "".join(result)


def _lesson(lesson: dict) -> str:
    groups = {"sheets": [], "slides": [], "support": [], "exercises": []}
    for section in lesson["sections"]:
        for entry in section["entries"]:
            groups[entry.get("display", "sheets")].append(entry)
    sheets, support, slides = groups["sheets"], groups["support"], groups["slides"]
    exercises = groups["exercises"]
    left = _documents(sheets, "Blätter") + _documents(support, "Fördermaterial", True)
    if slides:
        left += '<p class="ausserdem">' + " · ".join(escape(e["title"]) for e in slides) + "</p>"
    right = count = ""
    if exercises:
        label = "1 Übung" if len(exercises) == 1 else f"{len(exercises)} Übungen"
        count = f'<span class="zeile-stand"><span class="stand offen">{label}</span></span>'
        right = _exercise_groups(exercises)
    columns = "".join(f'<div class="spalte">{content}</div>' for content in (left, right) if content)
    single = "" if left and right else " eine"
    thumbs = "".join(_thumb(e) for e in (sheets + support + slides)[:4])
    topic = lesson.get("topic")
    subtitle = (f'<span class="stunde-thema">{escape(topic)}</span>'
                if topic and topic != lesson["title"] else "")
    return ('<details class="zeile"><summary>' + _date(lesson.get("date", ""))
            + f'<span class="zeile-text"><span class="stunde-titel">{escape(lesson["title"])}</span>'
              f'{subtitle}</span><span class="zeile-bilder">{thumbs}</span>{count}</summary>'
              f'<div class="zeile-inhalt"><div class="spalten{single}">{columns}</div></div></details>')


def material_page(name: str, outline: list[dict]) -> HTMLResponse:
    lessons = sorted(outline, key=lambda lesson: lesson.get("date", ""), reverse=True)
    timeline = ('<div class="zeilen">' + "".join(map(_lesson, lessons)) + "</div>" if lessons else
                '<div class="karte leer"><h2>Noch keine Stunden</h2>'
                '<p>Sobald deine Lehrkraft etwas freigibt, steht es hier.</p></div>')
    title = escape(name)
    page = f"""<!doctype html>
<html lang="de"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#17191d">
<meta name="robots" content="noindex, nofollow">
<title>{title} · Online-Material</title>
<link rel="stylesheet" href="/classroom-zeitstrahl.css?v={asset_version()}">
</head><body>
<header class="top"><span class="brand">Online&#8209;Material</span><h1 class="status">{title}</h1></header>
<main id="app"><div id="timeline" class="timeline">{timeline}</div></main>
<footer class="fuss"><span>Online-Material · Vorschau ohne Downloads</span></footer>
</body></html>"""
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})
