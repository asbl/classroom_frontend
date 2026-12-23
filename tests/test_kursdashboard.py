"""Kursdashboard mit zwei Kapiteln, H5P und echten Classroom-Übungen."""
import re

from fastapi.testclient import TestClient
from classroom_core.catalog import Catalog, from_manifest_v1, normalize_paths_for_release
from classroom_core.config import Settings
from classroom_frontend.main import create_app
from test_ansichten import classroom, _catalog, _create, _item, _login, _publish


def _kurs(tmp_path, monkeypatch):
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    aufgaben = [("teilen", "Brüche teilen · Stufe 1"), ("mal", "Brüche multiplizieren · Stufe 2")]
    manifest = {"schema": 1, "klasse": "klasse-05", "stunden": [{
        "id": "stunde-1", "titel": "Brüche", "datum": "2026-12-01",
        "uebungen": [{"set": k, "titel": t, "url": f"/klasse-05/apps/{k}.html?modus={k}"}
                     for k, t in aufgaben]}]}
    catalog = normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05"))
    _publish(tmp_path, settings, catalog, {f"klasse-05/apps/{k}.html": b"test" for k, _ in aufgaben})
    course = _catalog("kurs-zahlen", "Brüche", kind="course").model_dump(mode="json", by_alias=True)
    sections = course["collections"][0]["sections"]
    sections.append({"slug": "kapitel-2", "title": "Zweites Kapitel", "entries": []})
    for i, (_, _, p) in enumerate(catalog.placement_refs()):
        mid = p.material_id
        course["items"][mid] = {**_item(mid, aufgaben[i][1], kind="exercise", category="activity"), "player": "lernapp"}
        sections[i]["entries"].append({"placement_id": f"ex{i}", "material_id": mid})
    _publish(tmp_path, settings, Catalog.model_validate(course))


def test_kursdashboard(classroom, monkeypatch):
    _kurs(classroom, monkeypatch)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        vid = _create(client, "course", "kurs-zahlen", "Bruchrechnung")
        url = f"/classroom/kurse/{vid}"
        client.post("/classroom/gruppen", data={"name": "6a"})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Fuchs\nIgel"})
        page = client.get(url).text
        assert 'class="kurs-banner"' in page and page.count('class="stundenwahl"') == 1
        assert page.count('name="pos"') == 2 and 'data-stufe="2"' in page
        assert "GEHEIM" not in page and "kurs-banner" not in client.get(url + "/vorschau").text
        form = dict(re.findall(r'<input type="hidden" name="(planung|stand|fassung)" value="([^"]+)"', page))
        form.update(titel="Wiederholung", lerngruppe="1", ziel="1", portal="ja",
                    pos=["klasse-05|stunde-1|teilen", "klasse-05|stunde-1|mal"])
        result = client.post("/classroom/auftraege", data=form)
        assert result.status_code == 200 and url + '?lerngruppe=1' in result.text
        detail = client.get("/classroom/auftraege/1").text
        assert "Zum Kursdashboard · Bruchrechnung" in detail
        assert f'href="/classroom/kurse/{vid}?lerngruppe=1"' in detail
        page = client.get(url).text
        assert 'data-gruppe="1" data-gesamt="1" data-fertig="0"' in page
        assert "Wiederholung" in page and '/classroom/auftraege/1#auswertung' in page
        db = client.app.state.db
        with db:
            db.execute("""INSERT INTO classroom_pseudonyme(auftrag_id,pseudonym,quelle,created)
                       SELECT 1,kuerzel,'gruppe','2026-01-01' FROM classroom_mitglieder WHERE id=1""")
            db.execute("""INSERT INTO classroom_fortschritt(pseudonym_id,pos,status,updated)
                       VALUES(1,0,'erledigt','2026-01-01')""")
        page = client.get(url).text
        assert 'data-gesamt="1" data-fertig="0"' in page and 'data-aktiv="1"' in page
        with db:
            db.execute("""INSERT INTO classroom_fortschritt(pseudonym_id,pos,status,updated)
                       VALUES(1,1,'erledigt','2026-01-01')""")
        assert 'data-gesamt="1" data-fertig="1"' in client.get(url).text
        assert client.post("/classroom/auftraege", data={**form, "stand": "999"}).status_code == 409
        begleit = {"titel": "Begleitung", "begleitkurs": str(vid), "pos": "app|addition.html|bis20|1"}
        assert client.post("/classroom/auftraege", data={**begleit, "begleitkurs": "999"}).status_code == 409
        assert client.post("/classroom/auftraege", data=begleit).status_code == 200
        assert "Begleitung" in client.get(url).text
        assert "Begleitung" not in client.get(url + "/vorschau").text


def test_kurs_nur_h5p(classroom):
    _publish(classroom, Settings.from_env(), _catalog("kurs-h5p", "Kursraum", kind="course"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        vid = _create(client, "course", "kurs-h5p")
        page = client.get(f"/classroom/kurse/{vid}").text
        assert "Kapitel durchsuchen" in page and "Begleitauftrag" in page
        assert 'name="pos"' not in page and 'id="kurs-vorbereiten"' not in page
        assert f'kurs={vid}&amp;kapitel=Erstes%20Kapitel' in page
        assert "GEHEIM" not in page
        assert client.get("/classroom-kurs.js").status_code == 200
        assert client.get("/classroom-kurs.css").status_code == 200


def test_kurs_im_browser(classroom, monkeypatch):
    import shutil
    import pytest

    playwright = pytest.importorskip("playwright.sync_api")
    chromium = shutil.which("chromium")
    if not chromium:
        pytest.skip("Lokales Chromium fehlt")
    _kurs(classroom, monkeypatch)
    origin = "https://classroom.example.org"
    with TestClient(create_app(), base_url=origin) as client, playwright.sync_playwright() as pw:
        _login(client)
        vid = _create(client, "course", "kurs-zahlen", "Bruchrechnung")
        for group in ["6a", "6b"]:
            client.post("/classroom/gruppen", data={"name": group})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Ameise\nFuchs"})

        def dispatch(route):
            req = route.request
            if not req.url.startswith(origin + "/"):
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
        page.goto(f"{origin}/classroom/kurse/{vid}")
        page.check("[name=pos]:visible")
        page.click("#kurs-vorbereiten")
        page.select_option("[name=modus]", "lti")
        page.fill("[name=titel]", "Moodle")
        page.select_option("[name=lerngruppe]", "1")
        page.select_option("[name=lerngruppe]", "")
        assert page.input_value("[name=modus]") == "lti"
        assert page.input_value("[name=titel]") == "Moodle"

        page.select_option("[name=lerngruppe]", "1")
        page.locator("[name=pos]").first.check()
        page.click(".kurs-banner button")
        page.fill("#kurs-filter input", "multiplizieren")
        page.select_option("#kurs-filter select", "1")
        assert page.locator("#kurs-kein-treffer").is_visible()
        page.select_option("#kurs-filter select", "2")
        page.locator("[name=pos]").last.check()
        page.select_option("[name=lerngruppe]", "2")
        assert page.inner_text("#kurs-zahl") == "0"
        page.select_option("[name=lerngruppe]", "1")
        assert page.inner_text("#kurs-zahl") == "2"
        for width in (320, 390, 728, 1024, 1280):
            page.set_viewport_size(dict(width=width, height=950))
            for mode in (0, 1):
                page.click(f'.kurs-tabs [data-plan="{mode}"]')
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        page.click("#kurs-vorbereiten")
        page.fill("[name=titel]", "Zusatz")
        page.click("#kurs-zurueck")
        page.click("#kurs-vorbereiten")
        assert page.input_value("[name=titel]") == "Zusatz"
        page.check("fieldset:visible [name=portal]")
        page.click("fieldset:visible summary")
        page.locator("[name=ziel]:visible").first.check()
        page.click("#kurs-felder [type=submit]")
        page.get_by_text("Zum Kursdashboard", exact=False).click()
        page.locator("#kurs-bilanz progress").first.wait_for()
        assert "0 von 1" in page.inner_text(".kurs-stand")
        page.click(".begleiten:visible")
        assert page.locator("[name=begleitkurs]").input_value() == str(vid)
        if not page.locator("#auftrag-form").is_visible():
            page.click("#auswahl > summary")
        page.click('#auftrag-form button:has-text("Zuordnung entfernen")')
        assert not page.locator("[name=begleitkurs]").count()
        assert not errors
        browser.close()
