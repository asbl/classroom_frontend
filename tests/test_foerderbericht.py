from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from test_ansichten import classroom, _login
from test_erhebungen import _werte
from test_foerderung import BASIS, GRUPPE


def test_bericht_nur_fuer_ein_kind_der_eigenen_gruppe(classroom):
    url = BASIS + "/bericht/1"
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert client.get(url, follow_redirects=False).status_code == 303
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        db = client.app.state.db
        assert client.get(url).status_code == 404
        client.post(BASIS, data={"datum": "2025-01-10", **_werte(1, 4, 4, 1, 9, 10),
                                 **_werte(2, 1, 0, 0, 1, 1)})
        assert url in client.get(BASIS + "?ansicht=verlauf&mitglied=1").text
        page = client.get(url)
        assert page.status_code == 200 and "no-store" in page.headers["cache-control"]
        assert "content-security-policy" in page.headers
        assert "Igel" in page.text and "Fuchs" not in page.text and "<form" not in page.text
        assert "Verteilen und Gruppen bilden" in page.text and "Ergänzen und entbündeln" not in page.text
        assert "Änderung" not in page.text and "Förderaufträge" not in page.text
        assert client.post(url).status_code == 405
        assert client.get(BASIS + "/bericht/999").status_code == 404
        for tag, wert in [(11, 1), (12, 4)]:
            client.post(BASIS, data={"datum": f"2025-01-{tag}", **_werte(1, 4, 4, wert, 8, 10)})
        db.execute("UPDATE classroom_gruppen SET name='5a & <Test>' WHERE id=1")
        html = client.get(url).text
        assert "5a &amp; &lt;Test&gt;" in html and "10.01.2025" not in html
        assert "11.01.2025" in html and "12.01.2025" in html and "+3" in html
        assert "keinem Bereich" in html
        db.execute("INSERT INTO classroom_archiv VALUES(1)")
        assert client.get(url).status_code == 404
        db.execute("DELETE FROM classroom_archiv")
        db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,created,rolle)
                      SELECT 'andere',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
        db.execute("UPDATE classroom_gruppen SET lehrer_id=2")
        assert client.get(url).status_code == 404
