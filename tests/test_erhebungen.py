from datetime import date, timedelta
from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from test_ansichten import classroom, _login


def _werte(mid, *punkte):
    return {f"p{mid}_{i}": str(p) for i, p in enumerate(punkte)}


def test_erhebungen(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        route = "/classroom/gruppen/1"
        url = route + "/erhebungen"
        assert client.get(url, follow_redirects=False).status_code == 303
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        assert url in client.get(route).text
        assert "Zuerst Teilnehmer" in client.get(url).text
        client.post(route, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        db = client.app.state.db
        with db:
            db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,created,rolle)
                          SELECT 'andere',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
            db.execute("INSERT INTO classroom_gruppen(lehrer_id,name) VALUES(2,'5b')")
            db.execute("INSERT INTO classroom_mitglieder(gruppe,kuerzel) VALUES(2,'Eule')")
        test = {"datum": "2025-09-10", **_werte(1, 0, 4, 3, 5, 9)}
        fremd = "/classroom/gruppen/2/erhebungen"
        assert client.get(fremd).status_code == client.post(fremd, data=test).status_code == 404
        for change in ({"datum": "2025-02-29"}, {"datum": "2099-01-01"}, {"name": "Test"},
                       {"p1_0": "5"}, {"p1_0": "1.5"}, {"p1_2": ""}, {"p1_4": "15"},
                       _werte(3, 1, 2, 3, 4, 5)):
            assert client.post(url, data={**test, **change}).status_code == 400
        assert client.post(url, data=test, headers={"Origin": "https://fremd.example"}).status_code == 403
        assert not db.execute("SELECT * FROM classroom_lernstand5").fetchall()
        page = client.post(url, data=test)
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
        assert "Kompetenzen der Klasse" in page.text and "Erhebung eintragen" not in page.text
        assert 'id="ls-matrix"' in page.text and "Subtraktion · größter Förderbedarf" in page.text
        assert page.text.count('class="ls-bar"') == 5
        assert page.text.count('class="ls-fehlt"') == 6  # Je Bereich einmal und in der Legende
        assert client.get("/classroom-lernstand.js").status_code == 200
        assert client.get("/classroom-lernstand.css").status_code == 200
        entry = client.get(url + "?ansicht=eingabe&mitglied=1")
        assert "/classroom-erhebungen.js" in entry.text
        assert 'name="p1_0"' in entry.text and 'name="p2_0"' not in entry.text
        assert client.get(url + "?ansicht=verlauf&mitglied=3").status_code == 404
        assert client.post(url + "?ansicht=eingabe&mitglied=2", data=test).status_code == 400
        assert "Noch kein Test" in client.get(url + "?ansicht=verlauf&mitglied=2").text
        assert client.get("/classroom-erhebungen.js").status_code == 200
        assert "1b" in page.text and "2b" in page.text and "Eule" not in page.text
        # Fuchs steht alphabetisch zuerst. Ein Konflikt bei Igel muss beide Zeilen zurückrollen.
        both = {**test, **_werte(2, 1, 2, 3, 4, 5)}
        konflikt = client.post(url, data=both)
        assert konflikt.status_code == 409
        assert "Für Igel liegt am Testdatum" in konflikt.text
        assert 'name="p2_0" type="number" min="0" max="4" value="1"' in konflikt.text
        assert db.execute("SELECT mitglied FROM classroom_lernstand5").fetchall() == [(1,)]
        page = client.post(url, data={**both, "datum": "2025-10-10", "p1_0": "4", "p1_4": "7"})
        assert page.is_success and "Ohne Test<b>0" in page.text
        verlauf = url + "?ansicht=verlauf&mitglied=1"
        vergleich = client.get(verlauf)
        assert "Lernentwicklung · Igel" in vergleich.text
        assert "<td>+4</td>" in vergleich.text and "<td>-2</td>" in vergleich.text
        assert "10.09.2025 → 10.10.2025" in vergleich.text
        assert "10.09.2025" not in client.get(url + "?ansicht=verlauf&mitglied=2").text
        assert client.post(url, data={"loeschen": "1"}).status_code == 400
        delete = {"loeschen": "1", "bestaetigt": "ja"}
        assert client.post(fremd, data=delete).status_code == 404
        db.execute("INSERT INTO classroom_archiv VALUES(1)")
        assert client.post(url, data=delete).status_code == client.get(url).status_code == 404
        db.execute("DELETE FROM classroom_archiv WHERE gruppe=1")
        geloescht = client.post(verlauf, data=delete)
        assert "Lernentwicklung · Igel" in geloescht.text and "10.09.2025" not in geloescht.text
        assert client.post(url, data=delete).status_code == 400
        client.post(route, data={"aktion": "entfernen", "id": 1, "bestaetigt": "ja"})
        assert db.execute("SELECT mitglied FROM classroom_lernstand5").fetchall() == [(2,)]


def test_echtes_schuljahr_begrenzt_das_testdatum(classroom):
    heute = date.today()
    beginn = date(heute.year - (heute.month < 8), 8, 1)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Igel"})
        url = "/classroom/gruppen/1/erhebungen"
        assert f'min="{beginn}"' in client.get(url + "?ansicht=eingabe").text
        alt = client.post(url, data={"datum": str(beginn - timedelta(days=1)), **_werte(1, 1, 1, 1, 5, 5)})
        assert alt.status_code == 400
        assert client.post(url, data={"datum": str(beginn), **_werte(1, 1, 1, 1, 5, 5)}).status_code == 200
        assert client.app.state.db.execute("SELECT datum FROM classroom_lernstand5").fetchall() == [(str(beginn),)]
