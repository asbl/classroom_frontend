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


def _seite(entry):
    seite = entry.get("seite")
    if not seite:
        return ""
    return (f' <button type="button" class="link" data-seite="{seite["token"]}">'
            f'{escape(seite["aktion"])}</button>')


def _title(entry):
    return _titel(entry) + _seite(entry)


def _titel(entry):
    title = escape(entry["title"])
    action = entry.get("action")
    if not action:
        return title
    token = action["token"]
    if action["type"] == "test":
        return (f'<button type="button" data-test="{token}" data-query="{escape(action["query"])}">'
                f'{title}</button>')
    if action["type"] == "app":
        return (f'<button type="button" data-app="{token}" data-query="{escape(action["query"])}">'
                f'{title}</button> <span data-result="{token}"></span>')
    return f'<button type="button" data-pdf="{token}">{title} · PDF</button>'


def _solutions(entry):
    result = []
    for solution in entry.get("solutions", ()):
        action = solution.get("action")
        if action:
            result.append(f'<button type="button" class="link loesung" data-pdf="{action["token"]}">Lösung</button>')
        elif solution.get("lock"):
            lock = solution["lock"]
            text = "Lösung kommt später"
            if lock.get("modus") == "ab_due" and lock.get("ab"):
                text = f'Lösung nach der Abgabe ({escape(str(lock["ab"])[:10])})'
            result.append(f'<span class="loesung-spaeter">{text}</span>')
    return "".join(result)


def _feedback(entry):
    if not entry.get("feedback"):
        return ""
    token = entry["feedback"]["token"]
    return (f'<span class="fb"><button type="button" class="fb-knopf" data-fb-auf="{token}" '
            'aria-expanded="false">Wie war’s?</button><span class="fb-panel" hidden>'
            f'<span class="fb-waehlen"><button type="button" class="fb-wert" data-fb-wert-zu="{token}" '
            'data-wert="hilfreich" aria-pressed="false">Hilfreich</button>'
            f'<button type="button" class="fb-wert" data-fb-wert-zu="{token}" data-wert="nicht-hilfreich" '
            'aria-pressed="false">Nicht hilfreich</button></span>'
            f'<textarea class="fb-text" data-fb-text="{token}" maxlength="280" rows="2" '
            'placeholder="Kommentar (optional)"></textarea>'
            f'<button type="button" class="fb-senden" data-fb-senden="{token}">Senden</button>'
            '</span></span>')


def _document_row(entry, images):
    extra = _solutions(entry) + _feedback(entry)
    links = f'<span class="bzeile-links">{extra}</span>' if extra else ""
    return (f'<li class="bzeile">{_thumb(entry, images)}'
            f'<span class="bzeile-titel">{_title(entry)}</span>{links}</li>')


def _documents(entries: list[dict], title: str, images: str, support: bool = False) -> str:
    if not entries:
        return ""
    style = " foerder" if support else ""
    rows = "".join(_document_row(entry, images) for entry in entries)
    return f'<h3 class="spalten-kopf{style}">{title}</h3><ul class="bzeilen{style}">{rows}</ul>'


def _diagnose(entry):
    meta = entry["diagnose"]
    token = meta["token"]
    value = meta.get("value") or {}
    rows = []
    for item in meta["items"]:
        nr = escape(item["nr"])
        buttons = []
        for worth, label in (("ok", "Kann ich"), ("ueben", "Übe ich")):
            pressed = "true" if value.get(item["nr"]) == worth else "false"
            buttons.append(f'<button type="button" class="wahl {worth}" data-diag="{token}" '
                           f'data-nr="{nr}" data-wert="{worth}" aria-pressed="{pressed}">{label}</button>')
        # Kompetenzen und Beispielaufgabe stehen so im Bogen. Der Tipp ersetzt sie nur in älteren Paketen.
        inhalt = ""
        if item.get("kompetenzen"):
            inhalt += ('<ul class="diag-kompetenzen">'
                       + "".join(f"<li>{escape(k)}</li>" for k in item["kompetenzen"]) + "</ul>")
        if item.get("beispiel"):
            inhalt += ('<details class="diag-beispiel"><summary>Beispielaufgabe</summary>'
                       f'<p>{escape(item["beispiel"])}</p></details>')
        if not inhalt and item.get("tipp"):
            inhalt = f'<p class="ziel-tipp">{escape(item["tipp"])}</p>'
        if item.get("test"):
            buttons.append(f'<button type="button" class="pruefen" data-test="{item["test"]}" '
                           f'data-test-nr="{nr}" data-bogen="{token}">Teste dich</button>'
                           f'<span class="geprueft" data-geprueft="{nr}" role="status"></span>')
        rows.append(f'<li class="diag-zeile"><span class="diag-nr">{nr}</span>'
                    f'<span class="diag-text">{escape(item["text"])}{inhalt}</span>'
                    f'<span class="diag-wahl">{"".join(buttons)}</span></li>')
    # Viele Bögen schreiben „Ich kann“ schon in jeden Satz.
    complete = any(item.get("kompetenzen") or item["text"].startswith("Ich kann") for item in meta["items"])
    help_text = "" if complete else '<p class="diag-hilfe">Ich kann …</p>'
    answered = sum(1 for item in meta["items"] if value.get(item["nr"]) in ("ok", "ueben"))
    total = len(meta["items"])
    open_attributes = " open" if answered < total else ""
    return (f'<section class="diagnose" data-diagnose-form="{token}"><h3 class="blatt-titel">'
            f'{escape(entry["title"])}</h3><p class="diag-ergebnis" role="status">{answered} von {total} '
            f'eingeschätzt · {total - answered} offen</p><details class="diag-eingabe"{open_attributes}>'
            f'<summary>Ergebnisse eintragen</summary>{help_text}'
            f'<ol class="diag-liste">{"".join(rows)}</ol>'
            f'<button type="button" class="speichern" data-diag-speichern="{token}">Speichern</button>'
            '</details></section>')


def _exercise_groups(entries: list[dict], sheets: list[dict], images: str, *, exercise_row=None) -> str:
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
            rows = "".join(exercise_row(entry) if exercise_row else f"<li>{_title(entry)}</li>"
                           for entry, _, _ in variants)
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


def _lesson(lesson: dict, images: str, *, exercise_row=None, wrap_content=None, expanded=False) -> str:
    groups = {"sheets": [], "slides": [], "support": [], "exercises": []}
    documents = []
    everything = []
    for section in lesson["sections"]:
        for entry in section["entries"]:
            everything.append(entry)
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
        right = _exercise_groups(exercises, documents, images, exercise_row=exercise_row)
    columns = "".join(f'<div class="spalte">{content}</div>' for content in (left, right) if content)
    single = "" if left and right else " eine"
    diagnoses = "".join(_diagnose(entry) for entry in everything if entry.get("diagnose"))
    content = (f'<div class="zeile-inhalt">{diagnoses}'
               f'<div class="spalten{single}">{columns}</div></div>')
    if wrap_content:
        content = wrap_content(content)
    thumbs = "".join(_thumb(e, images) for e in (documents + slides)[:4])
    topic = lesson.get("topic")
    subtitle = (f'<span class="stunde-thema">{escape(topic)}</span>'
                if topic and topic != lesson["title"] else "")
    highlight = lesson.get("highlight")
    if highlight:
        return (f'<section class="hervor"><p class="kicker">{escape(highlight.get("text") or "Wichtig")}</p>'
                f'<div class="hervor-kopf">{_date(lesson.get("date", ""))}<div>'
                f'<h2 class="stunde-titel">{escape(lesson["title"])}</h2>{subtitle}</div>'
                f'<span class="zeile-bilder">{thumbs}</span>{count}</div>{content}</section>')
    opened = " open" if expanded else ""
    return (f'<details class="zeile"{opened}><summary>' + _date(lesson.get("date", ""))
            + f'<span class="zeile-text"><span class="stunde-titel">{escape(lesson["title"])}</span>'
              f'{subtitle}</span><span class="zeile-bilder">{thumbs}</span>{count}</summary>'
              f'{content}</details>')


def _light_switch(lessons):
    for lesson in lessons:
        for section in lesson["sections"]:
            for entry in section["entries"]:
                if entry.get("action", {}).get("type") == "app":
                    return ('<div class="anleitung"><label class="leicht" for="leicht">'
                            '<input type="checkbox" id="leicht" checked><span>Leicht üben</span></label></div>')
    return ""


def timeline_html(lessons, images=""):
    if not lessons:
        return ('<div class="karte leer"><h2>Noch keine Stunden</h2>'
                '<p>Sobald deine Lehrkraft etwas freigibt, steht es hier.</p></div>')
    highlighted = [lesson for lesson in lessons if lesson.get("highlight")]
    rest = [lesson for lesson in lessons if not lesson.get("highlight")]
    heading = ""
    if highlighted and rest:
        oldest = min(lesson.get("date", "") for lesson in highlighted)
        title = ("Frühere Stunden" if all(lesson.get("date", "") <= oldest for lesson in rest)
                 else "Weitere Stunden")
        heading = f'<h2 class="liste-titel">{title}</h2>'
    return (_light_switch(lessons) + "".join(_lesson(lesson, images) for lesson in highlighted) + heading
            + '<div class="zeilen">' + "".join(_lesson(lesson, images) for lesson in rest) + "</div>")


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
        <link rel="stylesheet" href="/classroom-test.css?v={asset_version()}">
        {form}
        <div id="lernen" hidden><span id="speicher"></span></div>
        <p id="meldung" role="status"></p>
        <section id="verbessert" class="karte" hidden></section>
        <dialog id="uebung"><button id="zurueck">Zurück zum Zeitstrahl</button>
          <span id="ergebnis" role="status"></span><div id="rundenfrage" hidden></div></dialog>
        <dialog id="test"><button type="button" id="test-zurueck">Zurück zum Zeitstrahl</button>
          <div id="test-inhalt"></div></dialog>
        <script defer src="/classroom-test.js?v={asset_version()}"></script>
        <script defer src="/classroom-lernen.js?v={asset_version()}"></script>"""
    logout = '<button type="button" id="abmelden" class="vergessen" hidden>Abmelden</button>' if learning else ""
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
<header class="top"><span class="brand">Online&#8209;Material</span><h1 class="status">{title}</h1>{logout}</header>
<main id="app">{access}<div id="timeline" class="timeline">{timeline}</div></main>
<footer class="fuss"><span>{footer}</span></footer>
</body></html>"""
    headers = {"Cache-Control": "no-store"}
    if learning:
        headers["Referrer-Policy"] = "same-origin"
        headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' blob:; "
                                              "frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
    return HTMLResponse(page, headers=headers)
