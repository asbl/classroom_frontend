"""Arbeitsblatt-Editor im Browser: Stile trotz CSP, Shortcuts, Speichern, Vorschau."""

import shutil
import socket
import threading
import time

import pytest
import uvicorn

from classroom_core.config import Settings
from classroom_frontend.main import create_app
from classroom_frontend.renderer_client import Rendered

from test_ansichten import ADMIN_PASSWORT, classroom  # noqa: F401  Fixture
from test_arbeitsblattkopien import _klasse

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def adresse(classroom, monkeypatch):  # noqa: F811
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv("OM_BASE_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    _klasse(classroom, Settings.from_env())

    def render(settings, bundle, text, output):
        if output == "pdf":
            return Rendered(b"%PDF-1.4 browser")
        return Rendered("<!doctype html><html><head><title>Blatt</title></head>"
                        "<body><h1>Aufgabe 1</h1><p>Gerenderte Vorschau</p></body></html>")

    monkeypatch.setattr("classroom_frontend.arbeitsblattkopien.render_document", render)
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


def test_editor_im_browser(adresse):
    expect = sync_api.expect
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        except sync_api.Error as fehler:
            pytest.skip(f"Chromium fehlt: {fehler.message.splitlines()[0]}")
        page = browser.new_context().new_page()
        meldungen = []
        page.on("console", lambda m: meldungen.append(m.text) if "Content Security Policy" in m.text else None)
        page.on("pageerror", lambda e: meldungen.append(str(e)))
        page.goto(adresse + "/classroom/login")
        page.fill("[name=username]", "admin")
        page.fill("[name=password]", ADMIN_PASSWORT)
        page.press("[name=password]", "Enter")
        page.wait_for_url("**/classroom")
        page.get_by_role("button", name="Bruchblatt: eigene Kopie bearbeiten").click()

        text = page.locator(".cm-content")
        status = page.locator("#blatt-status")
        expect(status).to_have_text("Bereit.")
        # Zeilennummern stehen neben dem Text: Die Stile von CodeMirror wirken.
        nummern, inhalt = page.locator(".cm-gutters").bounding_box(), text.bounding_box()
        assert nummern["x"] + nummern["width"] <= inhalt["x"] + 1 and abs(nummern["y"] - inhalt["y"]) < 20

        # Katalog: Suche filtert, Einstellungen lassen sich abbrechen.
        page.click("[data-blatt-shortcuts]")
        karten = page.locator(".shortcut-card")
        alle = karten.count()
        page.fill("[data-shortcuts-suche]", "rechenstrich")
        assert 0 < karten.count() < alle
        page.locator(".shortcut-card[data-id=modell-rechenstrich]").click()
        expect(karten.first).to_be_hidden()
        zurueck = page.locator("[data-action=back]")
        farben = zurueck.evaluate("e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]")
        assert farben[0] != farben[1]
        zurueck.click()
        expect(karten.first).to_be_visible()
        page.click("[data-shortcuts-schliessen]")

        # Autovervollständigung öffnet die Einstellungen und ersetzt den Auslöser.
        text.click()
        page.keyboard.press("Control+End")
        page.keyboard.type("\n[Modell")
        page.locator(".cm-tooltip-autocomplete li", has_text="Modell: Rechenstrich").click()
        expect(page.locator("form.shortcut-settings")).to_be_visible()
        page.click("form.shortcut-settings [type=submit]")
        expect(text).to_contain_text("[Modell rechenstrich")
        expect(status).to_have_text("Ungespeicherte Änderungen")
        page.keyboard.press("Control+s")
        expect(status).to_have_text("Gespeichert.")
        assert "[Modell]" not in text.inner_text()

        page.click("[data-blatt-vorschau]")
        rahmen = page.frame_locator("#blatt-vorschau iframe")
        expect(rahmen.locator("h1")).to_have_text("Aufgabe 1")
        expect(rahmen.locator("text=Gerenderte Vorschau")).to_be_visible()
        page.click("[data-blatt-vorschau]")
        expect(text).to_be_visible()

        # Zweiter Tab mit altem Stand: Fehlermeldung statt stillem Überschreiben.
        zweiter = page.context.new_page()
        zweiter.goto(page.url)
        zweiter.locator(".cm-content").click()
        zweiter.keyboard.type("Neu ")
        zweiter.keyboard.press("Control+s")
        expect(zweiter.locator("#blatt-status")).to_have_text("Gespeichert.")
        text.click()
        page.keyboard.type("Alt ")
        page.keyboard.press("Control+s")
        expect(status).to_contain_text("inzwischen an anderer Stelle geändert")

        zweiter.goto(page.url + "/drucken")
        zweiter.evaluate("window.print = () => { window.gedruckt = true }")
        zweiter.click("[data-blatt-drucken]")
        assert zweiter.evaluate("window.gedruckt")
        assert meldungen == []
        browser.close()
