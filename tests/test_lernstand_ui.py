"""Lokaler Browsertest mit temporärer Instanz und abgefangenen HTTP-Anfragen."""

import shutil
import subprocess
from datetime import date, timedelta

from classroom_core.cleanup import cleanup_expired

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
        assert not group.locator('[name=verlauf]').is_checked()
        daily = group.locator('[name=tageswerte]')
        assert daily.is_hidden() and daily.is_disabled()
        group.locator('[name=verlauf]').check()
        assert daily.is_visible() and not daily.is_checked()
        daily.check()
        group.locator('[name=verlauf]').uncheck()
        assert not daily.is_checked()
        group.locator('[name=verlauf]').check()
        daily.check()
        group.locator("button[type=submit]").click()
        assert "90 Tage" in page.locator("dialog .ls-retention").inner_text()
        assert "Tageswerte" in page.locator("dialog .ls-retention").inner_text()
        page.locator("dialog .ls-primary").click()
        page.locator("dialog[open]").wait_for(state="detached")
        assert db.execute("SELECT mitglied FROM classroom_zielgruppe").fetchall() == [(1,)]
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=1")
        assert "Division üben" in page.locator(".ls").inner_text()
        page.goto(origin + BASIS + "/foerdergruppen?bereich=2")
        group = page.locator(".ls-group:visible")
        igel = group.locator('[name=ziel][value="1"]')
        fuchs = group.locator('[name=ziel][value="2"]')
        assert not igel.is_checked() and fuchs.is_checked()
        assert "Auftrag aktiv" in group.inner_text()
        group.locator(".ls-all").click()
        assert not igel.is_checked() and not fuchs.is_checked()
        group.get_by_text("Nur offene auswählen", exact=True).click()
        assert not igel.is_checked() and fuchs.is_checked()
        igel.check()
        group.locator("button[type=submit]").click()
        assert page.locator("dialog .ls-repeat").inner_text() == "Erneuter Auftrag für Igel"
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        page.locator(".ls-edit").click()
        group.get_by_text("Nur offene auswählen", exact=True).click()
        group.locator("button[type=submit]").click()
        assert page.locator("dialog .ls-repeat").is_hidden()
        assert page.locator("dialog .ls-recipients").inner_text() == "Fuchs"
        page.keyboard.press("Escape")
        page.goto(origin + BASIS)
        for key in ("planung", "uebungen", "nachtests"):
            page.locator(f"#ls-{key} summary").click()
        assert "Fuchs" in page.locator("#ls-planung").inner_text()
        assert "Igel" not in page.locator("#ls-planung").inner_text()
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        page.locator("#ls-uebungen a").click()
        page.locator("#auftrag-1").wait_for()
        assert "mitglied=1#auftrag-1" in page.url
        page.get_by_text("Persönliche Förderung planen →").click()
        assert not page.locator('.ls-plan [name=pos]:checked').count()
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
        db.execute("""INSERT INTO classroom_pseudonyme(auftrag_id,pseudonym,quelle,created)
                    VALUES(1,'Igel','gruppe','2025-01-11')""")
        db.execute("""INSERT INTO classroom_runden(pseudonym_id,pos,erstellt,daten)
                    VALUES(1,0,'2025-01-11T13:00:00+00:00','{"bearbeitet":5,"geloest":4,"selbst":2}')""")
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=1")
        page.get_by_text("Nachtest erfassen", exact=True).click()
        assert "ansicht=eingabe&mitglied=1" in page.url
        client.post(BASIS, data={"datum": "2025-01-12", **_werte(1, 4, 4, 3, 9, 10)})
        page.goto(origin + BASIS)
        page.get_by_text("Nachtests · 1 von 1").click()
        assert "+2" in page.locator(".ls-compare").inner_text()
        page.locator(".ls-results summary").click()
        assert "80,0 %" in page.locator(".ls-results").inner_text()
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=1")
        page.locator(".ls-nachtest select").select_option(label="12.01.2025 festlegen")
        page.get_by_text("Zuordnung speichern", exact=True).click()
        page.get_by_text("Nachtest vom 12.01.2025 (festgelegt)", exact=False).wait_for()
        page.get_by_text("Förderbericht öffnen", exact=True).click()
        page.get_by_text("Drucken / als PDF speichern", exact=True).wait_for()
        assert "Aktiv bis" in page.locator("main").inner_text()
        assert "Fuchs" not in page.content() and "Biber" not in page.content()
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        page.emulate_media(media="print")
        assert page.locator("nav").is_hidden()
        pdf = page.pdf(prefer_css_page_size=True)
        assert pdf.startswith(b"%PDF")
        if shutil.which("pdftotext"):
            text = subprocess.run(["pdftotext", "-", "-"], input=pdf, stdout=subprocess.PIPE,
                                  check=True).stdout.decode()
            assert "Igel" in text and "Fuchs" not in text and "Einzelverlauf" not in text
            assert "80,0 %" in text and "Vereinbarungen" in text
        page.emulate_media(media="screen")
        db.execute("UPDATE classroom_auftraege SET expires=?", ((date.today()-timedelta(days=1)).isoformat(),))
        cleanup_expired(db)
        page.goto(origin + BASIS + "?ansicht=verlauf&mitglied=1")
        page.get_by_text("Abgeschlossene Förderaufträge", exact=True).wait_for()
        page.locator("details summary").filter(has_text="Division · 0 / 1").click()
        assert "+2" in page.locator(".ls-compare").inner_text()
        page.locator(".ls-results summary").click()
        assert "80,0 %" in page.locator(".ls-results").inner_text()
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        assert "12.01.2025 (festgelegt)" in page.locator("#historie-1").inner_text()
        bericht = client.get(BASIS + "/bericht/1").text
        assert "Beendet am" in bericht and "80,0 %" in bericht and "Nachtest 12.01.2025" in bericht
        page.locator(".ls-nachtest select").select_option("offen")
        page.get_by_text("Zuordnung speichern", exact=True).click()
        page.get_by_text("Nachtest offen", exact=False).wait_for()
        assert page.locator("#historie-1[open]").count() == 1
        page.goto(origin + BASIS)
        page.locator("#ls-nachtests summary").click()
        page.get_by_text("Test zuordnen →", exact=True).click()
        page.locator("#historie-1[open]").wait_for()
        db.execute("DELETE FROM classroom_lernstand5 WHERE mitglied=1 AND datum='2025-01-10'")
        assert not db.execute("SELECT id FROM classroom_lernstand5_verlauf").fetchall()
        page.goto(origin + BASIS + "?ansicht=eingabe")
        page.locator('[name="datum"]').fill("2025-03-01")
        panel = page.locator("#ls-import")
        selects = panel.locator("select")
        apply = panel.locator(".ls-primary")
        first = "0\tPrivat\t1\t\t3\t\t\t14\t\t\t8"
        second = "4\tok\t2\tLücken\t0\tLücken\t\t3\tStufe 1a\t\t10"
        absent = "\tLücken\t\tLücken\t\tLücken\t\t\tStufe 1a\t\t"
        original = "0\tLücken\t1\tLücken\t3\tok\t\t14\tStufe 3\t\t8"

        def paste(text):
            panel.locator("textarea").evaluate("""(input, text) => {
                const data = new DataTransfer();
                data.setData("text/plain", text);
                input.dispatchEvent(new ClipboardEvent("paste", {clipboardData:data, bubbles:true, cancelable:true}));
            }""", text)

        page.locator('[name="p3_0"]').fill("0")
        page.locator("#ls-import-open").click()
        paste(first + "\n" + second.replace("10", "15"))
        assert "Zeile 2" in panel.inner_text() and apply.is_disabled()
        paste("\n".join([first, second, first]))
        assert "Zu viele" in panel.inner_text()
        paste(first + "\r\n" + "\t" * 10 + "\r\n" + second + "\r\n")
        assert "Privat" not in panel.inner_text() and "Zeile 3" in panel.inner_text()
        assert selects.count() == 2 and selects.first.input_value() == ""
        assert selects.first.locator("option", has_text="Biber").is_disabled()
        selects.first.select_option(label="Igel")
        selects.last.select_option(label="Igel")
        assert apply.is_disabled() and "nur einmal" in panel.inner_text()
        panel.get_by_text("Abbrechen").click()
        assert page.locator('[name="p1_0"]').input_value() == ""
        assert page.locator('[name="p3_0"]').input_value() == "0"
        page.locator('[name="p3_0"]').fill("")
        page.locator("#ls-import-open").click()
        paste(absent)
        assert "Keine Punkte" in panel.inner_text() and apply.is_disabled()
        paste(absent + "0")
        assert "Zeile 1" in panel.inner_text() and apply.is_disabled()
        paste("\r\n".join([original, absent, second]))
        assert selects.count() == 2 and "Zeile 3" in panel.inner_text()
        for width in (320, 390, 728, 1200):
            page.set_viewport_size({"width": width, "height": 900})
            fits()
        selects.first.select_option(label="Igel")
        selects.last.select_option(label="Fuchs")
        apply.click()
        assert page.locator('[name="p1_3"]').input_value() == "14"
        assert page.locator('[name="p2_3"]').input_value() == "3"
        assert not db.execute("SELECT id FROM classroom_lernstand5 WHERE datum='2025-03-01'").fetchall()
        with page.expect_request(lambda r: r.method == "POST") as submitted:
            page.get_by_text("Ergebnisse speichern", exact=True).click()
        assert "Stufe" not in submitted.value.post_data
        assert db.execute("""SELECT mitglied,subtraktion,multiplikation,division,operationen,zahlen
            FROM classroom_lernstand5 WHERE datum='2025-03-01' ORDER BY mitglied""").fetchall() == [
                (1, 0, 1, 3, 14, 8), (2, 4, 2, 0, 3, 10)]
        fits()
        browser.close()
