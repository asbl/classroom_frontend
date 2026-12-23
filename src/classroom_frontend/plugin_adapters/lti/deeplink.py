"""LTI Deep Linking: Inhaltsauswahl im Moodle-Aktivitätsformular.

Die LTI-Mechanik (Signatur, Ticket, Rückgabe) liegt im Moodle-Core-Adapter; diese Seite
ist der Classroom-Teil, den classroom_core über das übergebene classroom-Modul aufruft
(register_lti(app, classroom) → classroom.deep_link_page).
"""
from __future__ import annotations

import html
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

from classroom_core.lti import SECURITY_HEADERS

def deep_link_page(request: Request, app: FastAPI, *, dl: str, issuer: str, ziel: str) -> HTMLResponse:
    """Inhaltsauswahl im Moodle-Aktivitätsformular (LTI Deep Linking): öffentlicher Katalog
    mit Checkbox-Karten; POST auf /lti/deeplink/return. Im Moodle-Iframe erlaubt die CSP
    daher frame-ancestors 'self' + Moodle-Origin."""
    from classroom_core.classroom_basis import MAX_TITEL, asset_version
    from ...classroom_katalog import _auswahl
    _v = asset_version()
    dl_esc = html.escape(dl, quote=True)
    filter_html, karten = _auswahl(request, app, checkbox=True, filter_action="/lti/deeplink",
                                   extra_hidden=f"<input type='hidden' name='dl' value='{dl_esc}'>")
    origin = urlsplit(issuer)
    moodle = f"{origin.scheme}://{origin.netloc}"
    csp = (f"default-src 'self'; script-src 'self'; style-src 'self';"
           f" frame-ancestors 'self' {moodle}; form-action 'self'; base-uri 'self'")
    headers = {**SECURITY_HEADERS, "Content-Security-Policy": csp}
    body = f"""
      <h1>Auftrag für Moodle auswählen</h1>
      <p>Übungen auswählen und an Moodle zurückgeben. Moodle speichert die Auswahl in der
         Aktivität; der Classroom-Auftrag entsteht automatisch beim ersten Öffnen.</p>
      <div class='katalog-layout'>{filter_html}<div class='karten-spalte'>{karten}</div></div>
      <form method='post' action='/lti/deeplink/return' id='auftrag-form' class='auswahlleiste'>
        <input type='hidden' name='dl' value='{dl_esc}'>
        <label><span>Titel der Aktivität</span><input name='titel' maxlength='{MAX_TITEL}' required></label>
        <small id='auswahl-stand' role='status'></small>
        <button type='submit'>Auswahl an Moodle zurückgeben</button>
      </form>
      <script src='/classroom-filter.js?v={_v}' defer></script>"""
    page = ("<!doctype html><html lang='de'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>Auftrag auswählen · Classroom</title>"
            f"<link rel='stylesheet' href='/classroom-katalog.css?v={_v}'></head>"
            f"<body><main class='wrap'>{body}</main></body></html>")
    return HTMLResponse(page, headers=headers)
