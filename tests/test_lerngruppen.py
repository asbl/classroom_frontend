"""Lerngruppen und Gruppenaufträge mit temporären Testdaten."""
import re

from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from test_ansichten import classroom, _login


def test_gruppenauftrag(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        db = client.app.state.db
        route = "/classroom/gruppen/1"
        assert client.post("/classroom/gruppen", data={"name": "6a"}).url.path == route
        with db:
            db.execute("""INSERT INTO classroom_lehrer(username, passwort_hash, created, rolle)
                        SELECT 'andere',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
            db.execute("INSERT INTO classroom_gruppen(lehrer_id,name) VALUES(2,'6b')")
        assert client.get("/classroom/gruppen/2").status_code == 404
        add = {"aktion": "hinzufuegen", "kuerzel": "Fuchs\nIgel"}
        assert client.post("/classroom/gruppen/2", data=add).status_code == 404
        cards = client.post(route, data=add)
        assert cards.headers["cache-control"] == "no-store"
        personal = re.findall(r"<code>([A-Z0-9-]+)</code>", cards.text)
        assert len(personal) == 2 and personal[0] not in client.get(route).text
        assert client.post(route, data={**add, "kuerzel": "Eule\nIgel"}).status_code == 409
        assert "Eule" not in client.get(route).text
        form = {"titel": "Plus", "lerngruppe": "1", "pos": "app|addition.html|bis20|1"}
        for change in ({"modus": "beide"}, {"lerngruppe": "2"}):
            assert client.post("/classroom/auftraege", data={**form, **change}).status_code == 400
        beamer = client.post("/classroom/auftraege", data=form)
        assert "Code von deiner Karte" in beamer.text and personal[0] not in beamer.text
        code = re.search(r"<code>([A-Z0-9]+)</code>", beamer.text)[1]
        url = "/classroom/auftraege/1/matrix.json"
        assert "Igel" in client.get(url).text and client.get(url + "?anzahl=1").json()["anzahl"] == 0
        assert "lerngruppe&quot;: &quot;1" in client.get("/classroom?kopie=1").text

        def join(secret):
            return client.post("/api/classroom/beitreten", json={"code": code, "teilnehmercode": secret,
                                                                 "pseudonym": "Igel"})

        assert join("").status_code == join("falsch").status_code == 403
        result = join(personal[0]).json()
        assert result["pseudonym"] == "Fuchs" and result["quelle"] == "gruppe"
        auth = {"Authorization": "Bearer " + result["token"]}
        assert client.get("/api/classroom/auftrag", headers=auth).json()["pseudonym"] == "Fuchs"
        assert client.put("/api/classroom/fortschritt", headers=auth, json={"pos": 0, "status": "erledigt"}).is_success
        assert join(personal[0]).json()["fortschritt"][0]["status"] == "erledigt"
        assert client.get(url + "?anzahl=1").json() == {"anzahl": 1}
        assert client.post(route, data={"aktion": "loeschen", "bestaetigt": "ja"}).status_code == 409
        for action in ("sperren", "entfernen"):
            assert client.post(route, data={"aktion": action, "id": 1, "bestaetigt": "ja"}).is_success
            assert client.get("/api/classroom/auftrag", headers=auth).status_code == 401
            assert join(personal[0]).status_code == 403
            if action == "sperren":
                assert "Gesperrt" in client.post(route, data={"aktion": "ausgeben"}).text
                assert not db.execute("SELECT code_hash FROM classroom_mitglieder WHERE id=1").fetchone()[0]
        assert "Fuchs" not in client.get(url).text
        assert not db.execute("SELECT * FROM classroom_fortschritt").fetchall()


def test_tafelcode_im_portal_fuehrt_zum_auftrag(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        antwort = client.post("/classroom/mein/login", data={"code": "abc 123"}, follow_redirects=False)
        assert antwort.status_code == 303
        assert antwort.headers["location"] == "/classroom.html#code=ABC123"


def test_gruppenauftraege_ohne_freigabe_werden_nachgeholt(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        db = client.app.state.db
        client.post("/classroom/gruppen", data={"name": "6a"})
        karte = re.findall(r"<code>([A-Z0-9-]+)</code>", client.post(
            "/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Fuchs"}).text)[0]
        assert client.post("/classroom/auftraege", data={
            "titel": "Plus", "modus": "code", "tage": "7", "lerngruppe": "1",
            "pos": "app|addition.html|bis20|1"}).status_code == 200
        client.post("/classroom/mein/login", data={"code": karte})
        assert "Plus" in client.get("/classroom/mein").text
        with db:
            db.execute("UPDATE classroom_ausgaben SET portal=0")
        assert "Plus" not in client.get("/classroom/mein").text
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        client.post("/classroom/mein/login", data={"code": karte})
        assert "Plus" in client.get("/classroom/mein").text
