"""Lokaler Browsertest mit temporärer Instanz und abgefangenen HTTP-Anfragen."""

import shutil

import pytest
from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from test_ansichten import classroom, _login
from test_erhebungen import _werte
from test_foerderung import BASIS, GRUPPE, _katalog


def test_lernstand_im_browser(classroom, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    chromium = shutil.which("chromium")
    if not chromium:
        pytest.skip("Lokales Chromium fehlt")
    root = classroom / "web"
    _katalog(root)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    origin = "https://classroom.example.org"
    with TestClient(create_app(), base_url=origin) as client, playwright.sync_playwright() as pw:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs\nBiber"})
        data = {"datum": "2025-01-10", **_werte(1, 4, 4, 1, 9, 10), **_werte(2, 4, 4, 2, 8, 8)}
        assert client.post(BASIS, data=data).is_success
        db = client.app.state.db
        browser = pw.chromium.launch(executable_path=chromium)
        page = browser.new_page()
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def dispatch(route):
            req = route.request
            if not req.url.startswith(origin + "/"):
                route.abort()
                return
            headers = {key: value for key, value in req.all_headers().items() if key in ("content-type", "origin", "sec-fetch-site", "referer")}
            response = client.request(req.method, req.url, headers=headers, content=req.post_data_buffer)
            route.fulfill(status=response.status_code, body=response.content, headers={
                key: value for key, value in response.headers.items()
                if key in ("content-type", "content-security-policy", "referrer-policy")})

        page.route("**/*", dispatch)

        def fits():
            assert not errors
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.evaluate("[...document.querySelectorAll('.ls table,dialog[open]')].every(e => e.scrollWidth <= e.clientWidth+1)")

        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(origin + BASIS)
            fits()
            assert page.locator("a.ls-primary").first.evaluate(
                "e => getComputedStyle(e).color") == "rgb(255, 255, 255)"
            page.locator("#ls-switch").click()
            fits()
            page.get_by_text("Igel ›", exact=True).click()
            page.get_by_text("Lernentwicklung · Igel", exact=True).wait_for()
            fits()
            page.get_by_text("＋ Test eintragen", exact=True).click()
            page.locator("#erhebung").wait_for()
            assert page.locator('input[type="number"]').count() == 5
            fits()
            page.goto(origin + BASIS)
            page.get_by_text("Gruppe prüfen →", exact=True).click()
            page.locator("#ls-area").wait_for()
            assert page.locator("#ls-area").input_value() == "2"
            assert page.locator(".ls-group:visible").count() == 1
            fits()
            group = page.locator(".ls-group:visible")
            group.locator(".ls-all").click()
            assert group.locator("button[type=submit]").is_disabled()
            group.locator('[name=ziel][value="1"]').check()
            group.locator("button[type=submit]").click()
            page.locator("dialog[open]").wait_for()
            assert page.locator(".ls-recipients").inner_text() == "Igel"
            assert "Teller" in page.locator("dialog ol").inner_text()
            fits()
            page.locator(".ls-edit").click()
            assert group.locator("[name=ziel]:checked").count() == 1
            assert not db.execute("SELECT id FROM classroom_auftraege").fetchall()
        group.locator("button[type=submit]").click()
        page.locator("dialog .ls-primary").click()
        page.locator("dialog[open]").wait_for(state="detached")
        assert db.execute("SELECT mitglied FROM classroom_zielgruppe").fetchall() == [(1,)]
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=1")
        assert "Division üben" in page.locator(".ls").inner_text()
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=2")
        assert "Division üben" not in page.locator(".ls").inner_text()
        page.get_by_text("Persönliche Förderung planen →").click()
        page.locator(".ls-plan button[type=submit]").click()
        assert page.locator(".ls-recipients").inner_text() == "Fuchs"
        page.keyboard.press("Escape")
        assert db.execute("SELECT COUNT(*) FROM classroom_auftraege").fetchone() == (1,)
        page.goto(origin + BASIS + "?ansicht=eingabe&mitglied=2")
        page.locator('input[name="datum"]').fill("2025-02-01")
        page.locator('input[type="number"]').first.evaluate("""(input) => {
            const data = new DataTransfer();
            data.setData("text/plain", [3,"",4,"",4,"","",8,"","",10].join("\t"));
            input.dispatchEvent(new ClipboardEvent("paste", {clipboardData:data, bubbles:true, cancelable:true}));
        }""")
        page.get_by_text("Ergebnisse speichern", exact=True).click()
        page.get_by_text("Lernentwicklung · Fuchs", exact=True).wait_for()
        assert "+2" in page.locator(".ls-score").inner_text()
        db.execute("UPDATE classroom_auftraege SET created='2025-01-11T12:00:00+00:00'")
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=1")
        page.get_by_text("Nachtest erfassen", exact=True).click()
        assert "ansicht=eingabe&mitglied=1" in page.url
        client.post(BASIS, data={"datum": "2025-01-12", **_werte(1, 4, 4, 3, 9, 10)})
        page.goto(origin + BASIS)
        page.get_by_text("Nachtests · 1 von 1").click()
        assert "+2" in page.locator(".ls-compare").inner_text()
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        browser.close()
