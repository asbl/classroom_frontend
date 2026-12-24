import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from classroom_frontend import classroom_katalog as catalog
from classroom_frontend.main import create_app
from test_ansichten import classroom, _login


DEMO_WEBROOT = Path(catalog.__file__).parent / "demo"


def _filter_html(query_params=None):
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(webroot=str(DEMO_WEBROOT))))
    request = SimpleNamespace(query_params=query_params or {})
    return catalog._auswahl(request, app, checkbox=True)[0]


def test_filter_kompakt_und_reset_nur_bei_aktiven_filter():
    page = _filter_html()
    assert "class='filter-felder'" in page
    assert "class='filter-aktionen'" in page
    assert "aria-label='Übungen suchen'" in page
    assert "Zurücksetzen" not in page
    assert "<span class='kmeta filter-anzahl' role='status'>1 Übung</span>" in page

    page = _filter_html({"thema": "Addition"})
    assert "class='filter-reset'" in page
    assert "<input type='radio' name='thema' value='Addition' checked>" in page


def test_auftrag_form_kompakt_mit_unveraenderten_werten():
    page = catalog._neu_auftrag_form(3)
    assert "Übungen im Katalog auswählen." in page
    assert "Ohne JavaScript" not in page
    assert "Freies Üben · Code und Pseudonym" not in page
    assert "Löschfrist (Tage" not in page
    for modus in ("code", "lti", "beide"):
        assert f"value='{modus}'" in page
    assert "type='number'" in page
    assert "min='1'" in page
    assert f"max='{catalog.MAX_EXPIRES_DAYS}'" in page
    assert f"value='{catalog.DEFAULT_EXPIRES_DAYS}'" in page
    assert "title='Auswahl und Eingaben bleiben beim Filtern in diesem Tab erhalten.'" in page


APPS = {
    "linie.html": {"app": "linie.html", "titel": "Rechenstrich", "thema": "Addition", "subject": "mathematik",
                   "klassen": [2, 3, 4], "bild": "", "modi": [
                       {"id": "schritt", "titel": "Schrittweise", "stufen": [
                           {"id": "1", "titel": "Stufe 1: Zehner", "url": "apps/linie.html?s=1", "klassen": [2]},
                           {"id": "2", "titel": "Stufe 2: Einer", "url": "apps/linie.html?s=2"}]},
                       {"id": "weg", "titel": "Mein Weg", "stichworte": ["Strategie"], "stufen": [
                           {"id": "1", "titel": "Stufe 1: frei <b>", "url": "apps/linie.html?w=1"}]}]},
    "netz.html": {"app": "netz.html", "titel": "Würfelnetze", "thema": "Geometrie", "subject": "mathematik",
                  "klassen": [3], "bild": "", "modi": [{"id": "netz", "titel": "Netz prüfen", "stufen": [
                      {"id": "1", "titel": "leicht", "url": "apps/netz.html"}]}]},
    "suche.html": {"app": "suche.html", "titel": "Suchverfahren", "thema": "Suchalgorithmen", "subject": "informatik",
                   "klassen": [9, 12], "bild": "", "modi": [{"id": "binaer", "titel": "Binäre Suche", "stufen": [
                       {"id": "1", "titel": "leicht", "url": "apps/suche.html"}]}]},
}


def _webroot(path):
    (path / "klasse-katalog").mkdir(parents=True)
    (path / "klasse-katalog/katalog.json").write_text(json.dumps(APPS), encoding="utf-8")
    return path


def _seite(path, checkbox=True, **params):
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(webroot=str(path))))
    teile = catalog._auswahl(SimpleNamespace(query_params=params), app, checkbox=checkbox)
    werte = set(re.findall(r"name='pos' form='auftrag-form' value='([^']+)'", teile[1]))
    return *teile, werte


def test_eine_karte_je_app_mit_allen_modi(tmp_path):
    filter_html, karten, werte = _seite(_webroot(tmp_path))
    assert karten.count("<article") == 3 and karten.count("<section class='modus'") == 4
    assert "Klasse 2–4 · 2 Modi" in karten and "Klasse 9, 12 · 1 Modus" in karten
    assert "data-titel='Rechenstrich · Mein Weg'" in karten and "frei &lt;b&gt;" in karten
    assert len(werte) == karten.count("name='pos'") == 5
    assert "Alle Themen</span><small>3</small>" in filter_html
    assert "name='pos'" not in _seite(tmp_path, checkbox=False)[1]


def test_themenleiste_behaelt_trefferzahlen_anderer_themen(tmp_path):
    filter_html, karten, werte = _seite(_webroot(tmp_path), klasse="klasse-03", thema="Geometrie")
    assert karten.count("<article") == 1 and werte == {"app|netz.html|netz|1"}
    assert "Addition</span><small>1</small>" in filter_html and "Alle Themen</span><small>2</small>" in filter_html
    assert "Suchalgorithmen" not in filter_html
    assert "Stufe 1: Zehner" not in _seite(tmp_path, klasse="klasse-03")[1]
    filter_html, karten, _ = _seite(tmp_path, thema="Suchalgorithmen", klasse="klasse-03")
    assert "Keine Treffer" in karten and "value='Suchalgorithmen' checked" in filter_html


def test_suche_nennt_passende_modi(tmp_path):
    karten = _seite(_webroot(tmp_path), q="strategie")[1]
    assert "<span class='treffer'>Mein Weg</span>" in karten and "Schrittweise" not in karten
    assert "class='treffer'" not in _seite(tmp_path, q="rechenstrich")[1]


def test_katalog_im_browser(classroom, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    chromium = shutil.which("chromium")
    if not chromium:
        pytest.skip("Lokales Chromium fehlt")
    monkeypatch.setenv("OM_WEBROOT", str(_webroot(classroom / "web")))
    origin = "https://classroom.example.org"
    with TestClient(create_app(), base_url=origin) as client, playwright.sync_playwright() as pw:
        _login(client)
        browser = pw.chromium.launch(executable_path=chromium)
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.set_default_timeout(10000)
        fehler, seitenaufrufe = [], []
        page.on("pageerror", lambda error: fehler.append(str(error)))

        def dispatch(route):
            req = route.request
            if not req.url.startswith(origin + "/"):
                return route.abort()
            if req.is_navigation_request():
                seitenaufrufe.append(req.url)
            headers = {k: v for k, v in req.all_headers().items() if k in ("content-type", "origin", "sec-fetch-site", "referer")}
            res = client.request(req.method, req.url, headers=headers, content=req.post_data_buffer)
            route.fulfill(status=res.status_code, body=res.content, headers={
                k: v for k, v in res.headers.items() if k in ("content-type", "content-security-policy")})

        page.route("**/*", dispatch)
        sichtbar = page.locator(".appkarte:visible")
        page.goto(origin + "/classroom?neu=1#katalog")
        expect = playwright.expect
        expect(sichtbar).to_have_count(3)

        strich = page.locator("[data-karte='app|linie.html|']")
        strich.locator("summary").click()
        expect(strich.locator(".modus:visible")).to_have_count(1)
        assert strich.locator(".modus:visible input").first.evaluate("e => getComputedStyle(e).opacity") == "1"
        strich.get_by_role("button", name="Alle wählen").click()
        strich.locator(".modi button", has_text="Mein Weg").click()
        strich.get_by_label("Stufe 1: frei").check()
        expect(strich.locator(".gewaehlt")).to_have_text("✓ 3 ausgewählt")
        # Filtern ohne Seitenwechsel: Auswahl, offener Modus und Favorit bleiben erhalten
        page.get_by_role("radio", name="3", exact=True).check()
        expect(sichtbar).to_have_count(2)
        expect(strich.locator(".modus:visible h3")).to_have_text("Mein Weg")
        expect(strich.locator(".gewaehlt")).to_have_text("✓ 2 ausgewählt")     # Stufe 1 gilt nur für Klasse 2
        expect(page.locator("#korb-anzahl")).to_have_text("3")
        page.get_by_role("radio", name="Geometrie").check()
        expect(sichtbar).to_have_count(1)
        page.get_by_role("link", name="Zurücksetzen").click()
        expect(sichtbar).to_have_count(3)
        page.get_by_label("Übungen suchen").fill("binäre")
        expect(sichtbar).to_have_count(1)
        expect(page.locator(".treffer")).to_have_text("Binäre Suche")
        assert "q=bin" in page.url and len(seitenaufrufe) == 1

        page.locator("#auswahl summary").first.click()
        page.locator("#korb [data-aktion=entfernen]").first.click()
        page.get_by_label("Titel", exact=True).fill("Browserauftrag")
        for breite in (320, 390, 768, 1200):
            page.set_viewport_size({"width": breite, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), breite
        page.get_by_role("button", name="Auftrag anlegen").click()
        page.wait_for_url("**/classroom/auftraege**")
        positionen = json.loads(client.app.state.db.execute("SELECT positionen FROM classroom_auftraege").fetchone()[0])
        assert [p["set"] for p in positionen] == ["app|linie.html|schritt|2", "app|linie.html|weg|1"]
        assert not fehler
        browser.close()


def test_katalog_ist_startseite_und_uebersicht_in_der_navigation(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert "<h1>Katalog</h1>" in client.get("/classroom").text
        assert "Übersicht" not in client.get("/classroom").text
        _login(client)
        for url, start in (("/classroom", "katalog"), ("/classroom?ansicht=uebersicht", "auftraege")):
            page = client.get(url).text
            assert f"data-start='{start}'" in page and "Übungskatalog" not in page
            kopf, rest = page.split("</header>")
            assert "Übersicht" not in kopf
            menue = rest.split("aria-label='Ansicht'>")[1].split("</nav>")[0]
            aktiv = " aria-current='page'" if start == "auftraege" else ""
            assert menue.startswith(f"<a href='/classroom?ansicht=uebersicht'{aktiv}>Übersicht</a>"
                                    "<a href='/classroom#katalog'>Katalog</a>")
