"""Übersicht „Meine Kurse“ mit Anlegen, Auftragsstand und Freigaben."""
import os
import re
import shutil

import pytest
from fastapi.testclient import TestClient
from classroom_core.config import Settings
from classroom_frontend.main import create_app
from test_ansichten import classroom, _catalog, _create, _login, _publish
from test_kursdashboard import _kurs

ORIGIN = "https://classroom.example.org"
URL = "/classroom/kurse"


def _lehrkraft(client, name="lehrkraft"):
    db = client.app.state.db
    with db:
        db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,rolle,aktiv,created)
            SELECT ?,passwort_hash,'lehrer',1,created FROM classroom_lehrer WHERE id=1""", (name,))


def _recht(client, scope, recht, name="lehrkraft"):
    return client.post(URL + "/rechte", data={"username": name, "scope": scope, "permission": recht},
                       follow_redirects=False)


def _auftrag(client, vid):
    page = client.get(f"{URL}/{vid}").text
    form = dict(re.findall(r'<input type="hidden" name="(planung|stand|fassung)" value="([^"]+)"', page))
    form.update(titel="Brüche <üben>", lerngruppe="1", ziel="1", portal="ja", pos=["klasse-05|stunde-1|teilen"])
    assert client.post("/classroom/auftraege", data=form).status_code == 200


def test_kurse_anlegen_und_stand(classroom, monkeypatch):
    _kurs(classroom, monkeypatch)
    _publish(classroom, Settings.from_env(), _catalog("kurs-oop-2026", "Objekte & <Klassen>", kind="course"))
    with TestClient(create_app(), base_url=ORIGIN) as client:
        _login(client)
        page = client.get(URL).text
        assert "Verfügbare Kurse" in page and "Objekte &amp; &lt;Klassen&gt;" in page and "2 Kapitel" in page
        assert "klasse-05" not in page and "GEHEIM" not in page
        zahlen = _create(client, "course", "kurs-zahlen", "Bruchrechnung")
        oop = _create(client, "course", "kurs-oop-2026", "OOP")
        page = client.get(URL).text
        assert "Weitere Kurse" not in page and page.count("Kein laufender Auftrag") == 2
        client.post("/classroom/gruppen", data={"name": "6a"})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Fuchs\nIgel"})
        _auftrag(client, zahlen)
        for vid in (oop, zahlen):
            assert client.post(f"/classroom/zuletzt/{vid}").status_code < 300
        page = client.get(URL).text
        assert page.index("Bruchrechnung") < page.index("OOP") and "Zuletzt geöffnet heute" in page
        assert "0 von 1 fertig" in page and "Brüche &lt;üben&gt;" in page
        db = client.app.state.db
        with db:
            db.execute("UPDATE classroom_auftraege SET expires='2020-01-01'")
        assert client.get(URL).text.count("Kein laufender Auftrag") == 2


def test_gliederung_aus_uebersicht_veroeffentlichen(classroom):
    _publish(classroom, Settings.from_env(), _catalog("kurs-oop", "Objekte", kind="course"))
    with TestClient(create_app(), base_url=ORIGIN) as client:
        _login(client)
        vid = _create(client, "course", "kurs-oop")
        page = client.get(URL).text
        assert "Entwurf, nur für dich" in page and "data-kopieren" not in page
        revision = re.search(r'name="revision" value="(\d+)"', page)[1]
        daten = {"revision": revision, "zurueck": "uebersicht"}
        antwort = client.post(f"{URL}/{vid}/veroeffentlichen", data=daten, follow_redirects=False)
        assert antwort.status_code == 303 and antwort.headers["location"] == URL
        assert client.post(f"{URL}/{vid}/veroeffentlichen", data=daten).status_code == 409
        link = re.search(rf'data-kopieren="{ORIGIN}(/classroom/kurs/[a-f0-9-]+)"', client.get(URL).text)[1]
        client.cookies.clear()
        assert client.get(link).status_code == 200


def test_rechte_in_der_uebersicht(classroom):
    settings = Settings.from_env()
    for scope, titel in [("kurs-a", "Alpha"), ("kurs-b", "Beta"), ("kurs-c", "Gamma")]:
        _publish(classroom, settings, _catalog(scope, titel, kind="course"))
    with TestClient(create_app(), base_url=ORIGIN) as client:
        _login(client)
        _lehrkraft(client)
        assert "Noch keine Freigaben" in client.get(URL).text
        assert _recht(client, "kurs-a", "read").status_code == 303
        assert _recht(client, "kurs-b", "manage").status_code == 303
        assert "Freigaben für Lehrkräfte (2)" in client.get(URL).text
        client.cookies.clear()
        _login(client, "lehrkraft")
        page = client.get(URL).text
        assert "Alpha" in page and "Beta" in page and "Gamma" not in page
        assert f'{URL}/vorschau/kurs-a"' in page and 'value="kurs-a"' not in page and 'value="kurs-b"' in page
        assert "Freigaben für Lehrkräfte" not in page
        assert _recht(client, "kurs-c", "publish").status_code == 403
        _create(client, "course", "kurs-b", "Mein Beta")
        assert "Gliederung veröffentlichen" not in client.get(URL).text
        client.cookies.clear()
        _login(client)
        for scope in ("kurs-a", "kurs-b"):
            _recht(client, scope, "none")
        client.cookies.clear()
        _login(client, "lehrkraft")
        page = client.get(URL).text
        assert "Bitte die Administration" in page and "Mein Beta" not in page and "Alpha" not in page


def test_uebersicht_im_browser(classroom, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    chromium = shutil.which("chromium")
    if not chromium:
        pytest.skip("Lokales Chromium fehlt")
    _kurs(classroom, monkeypatch)
    settings = Settings.from_env()
    for scope, titel in [("kurs-oop", "Objektorientierung mit Python"), ("kurs-db", "Grundlagen der Datenbanken")]:
        _publish(classroom, settings, _catalog(scope, titel, kind="course"))
    with TestClient(create_app(), base_url=ORIGIN) as client, playwright.sync_playwright() as pw:
        _login(client)
        _lehrkraft(client)
        _recht(client, "kurs-db", "manage")

        def dispatch(route):
            req = route.request
            if not req.url.startswith(ORIGIN + "/"):
                route.abort()
                return
            headers = {k: v for k, v in req.all_headers().items()
                       if k in ("content-type", "origin", "sec-fetch-site", "referer")}
            response = client.request(req.method, req.url, content=req.post_data_buffer, headers=headers)
            route.fulfill(status=response.status_code, body=response.content, headers={
                k: v for k, v in response.headers.items() if k in ("content-type", "content-security-policy")})

        browser = pw.chromium.launch(executable_path=chromium)
        page = browser.new_page()
        page.set_default_timeout(10000)
        page.route("**/*", dispatch)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def pruefen(name):
            for width in (320, 390, 728, 1280):
                page.set_viewport_size(dict(width=width, height=900))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (name, width)
                if ziel := os.environ.get("KURS_BILDER"):
                    page.screenshot(path=f"{ziel}/{name}-{width}.png", full_page=True)

        page.goto(ORIGIN + URL)
        pruefen("leer")
        page.click("summary:has-text('Brüche')")
        assert page.input_value("[name=name]:visible") == "Brüche"
        page.click("button:visible:has-text('Entwurf anlegen')")
        assert page.locator(".kurskopf h1").inner_text() == "Brüche"
        client.post("/classroom/gruppen", data={"name": "6a"})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Fuchs\nIgel"})
        _auftrag(client, 1)
        page.goto(ORIGIN + URL)
        page.click("text=Gliederung veröffentlichen")
        page.locator("[data-kopieren]:visible").wait_for()
        page.click("summary:has-text('Objektorientierung')")
        page.click("summary:has-text('Freigaben')")
        pruefen("kurse")
        page.click("text=Entziehen")
        page.locator("summary:has-text('(0)')").wait_for()
        assert not errors
        browser.close()
