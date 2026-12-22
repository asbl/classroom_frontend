from datetime import date
import re

import pytest
from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from test_ansichten import classroom, _login, _publish, _catalog, _create, _publish_view
from classroom_core.config import Settings

B = "/classroom/gruppen/1"
P = "/classroom/mein"
HEUTE = date.today().isoformat()
FORM = {"titel": "Plus", "lerngruppe": "1", "pos": "app|addition.html|bis20|1",
        "portal": "ja", "faellig": HEUTE, "aufgabe": "Erkläre die Rechnung", "ziel": "1"}


@pytest.fixture
def gruppe(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        for name in ("6a", "6b"):
            assert client.post("/classroom/gruppen", data={"name": name}).is_success
        cards = client.post(B, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        codes = re.findall(r"<code>([A-Z0-9-]+)</code>", cards.text)
        assert len(codes) == 2
        yield client, codes


def test_portal(gruppe):
    c, codes = gruppe
    def login(n):
        return c.post(P + "/login", data={"code": codes[n]})
    for change in ({"ziel": "99"}, {"portal": ""}, {"faellig": "2000-01-01"}):
        assert c.post("/classroom/auftraege", data=FORM | change).status_code == 400
    res = c.post("/classroom/auftraege", data=FORM)
    code = re.search(r"<code>([A-Z0-9]+)</code>", res.text)[1]
    assert "Fuchs" not in c.get("/classroom/auftraege/1/matrix.json").text
    assert c.post("/api/classroom/beitreten", json={"code": code, "teilnehmercode": codes[1]}).status_code == 403
    assert "Erkläre" not in login(1).text
    assert c.post(P + "/start/1").status_code == 404
    assert c.post(P + "/abgabe/1", data={"text": "falsch"}).status_code == 404
    assert "Erkläre" in login(0).text
    assert "Erkläre" in c.get(B + "/vorschau/1").text
    assert "/start/1" not in c.get(B + "/vorschau/1").text
    res = c.post(P + "/start/1", follow_redirects=False)
    assert res.status_code == 303
    auth = {"Authorization": "Bearer " + res.headers["location"].split("#cr=")[1]}
    assert c.get("/api/classroom/auftrag", headers=auth).json()["pseudonym"] == "Igel"
    assert c.put("/api/classroom/fortschritt", headers=auth, json={"pos": 0, "status": "erledigt",
                 "zaehler": {"bearbeitet": 3, "geloest": 2, "selbst": 1, "falsch": 1}}).is_success
    assert "Letzte sechs Wochen" in c.get(B).text
    assert "1 / 1 erledigt" in c.get(P).text
    assert c.post(P + "/abgabe/1", data={"text": "Test <script>"}).is_success
    assert c.post(P + "/abgabe/1", data={"text": "erneut"}).status_code == 409
    assert "Test &lt;script&gt;" in c.get(B).text
    feedback = dict(auftrag=1, mitglied=1, version=1, text="Gut erklärt!")
    assert c.post(B + "/feedback", data=feedback).is_success
    assert c.post(B + "/feedback", data=feedback).status_code == 409
    assert "Gut erklärt!" in c.get(P).text
    c.post(P + "/logout")
    assert c.get("/api/classroom/auftrag", headers=auth).status_code == 401
    assert "Gut erklärt!" not in login(1).text
    login(0)
    assert c.post(B, data={"aktion": "archivieren", "bestaetigt": "ja"}).is_success
    assert "Erkläre" not in c.get(P).text and login(0).status_code == 403
    assert c.post(B, data={"aktion":"reaktivieren"}).is_success
    assert "Gut erklärt!" in login(0).text
    c.post(B, data={"aktion": "sperren", "id": 1, "bestaetigt": "ja"})
    assert "Gut erklärt!" not in c.get(P).text
    c.post(B, data={"aktion": "entfernen", "id": 1, "bestaetigt": "ja"})
    assert "Erkläre" not in login(1).text
    assert not c.app.state.db.execute("SELECT * FROM classroom_abgaben").fetchall()


def test_stunden(gruppe, classroom):
    c, codes = gruppe
    _publish(classroom, Settings.from_env(), _catalog("kurs-zahlen", "Test", kind="course"))
    vid = _create(c, "course", "kurs-zahlen", "Rechenkurs")
    c.post(B, data={"aktion": "verbinden", "id": vid})
    c.post("/classroom/auftraege", data=FORM)
    plan = dict(titel="Multiplikation", tag=HEUTE, revision="0", aktion="speichern", notiz="Privattext",
                p0="Start", m0=5, q0="Spiel", p1="Gruppenphase", m1=15, q1="Auftrag-1",
                p2="Quiz", m2=10, q2=f"Ansicht-{vid}")
    assert c.post(B + "/stunden/0", data=plan | {"q1": "Auftrag-999"}).status_code == 409
    res = c.post(B + "/stunden/0", data=plan)
    assert "30 Minuten" in res.text
    url = B + "/stunden/1"
    assert "Multiplikation" not in c.post(P + "/login", data={"code": codes[0]}).text
    assert c.post(url, data={"aktion":"Aktiv", "revision":1}).is_success
    assert c.post(url, data={"aktion":"Archiv", "revision":1}).status_code == 409
    page = c.get(P).text
    assert "Gruppenphase" in page and "Privattext" not in page and "Rechenkurs" not in page
    assert "Gruppenphase" not in c.post(P + "/login", data={"code": codes[1]}).text
    _publish_view(c, "course", vid)
    assert "Rechenkurs" in c.get(P).text
    assert c.post(f"/classroom/zuletzt/{vid}").status_code == 204
    assert c.post("/classroom/zuletzt/999").status_code == 404
    page = c.post(url, data={"aktion":"gast", "revision":2}).text
    path = re.search(r'/classroom/vertretung/[A-Za-z0-9_-]+', page)[0]
    gast = c.get(path).text
    assert "Rechenkurs" in gast and "Privattext" not in gast and "Igel" not in gast and "auftraege" not in gast
    kopie = c.post(url, data={"aktion":"kopie", "revision":3, "ziel":2, "tag":HEUTE})
    assert "Multiplikation" in kopie.text and "Rechenkurs" not in kopie.text and "Auftrag-1" not in kopie.text
    assert c.post(url, data={"aktion":"Archiv", "revision":3}).is_success
    assert c.get(path).status_code == 404 and "Multiplikation" not in c.get(P).text
    assert c.post(url, data={"aktion":"Entwurf", "revision":4}).is_success
    assert c.post("/classroom/favorit", data={"wert": "testwert", "aktiv": "1"}).status_code == 204
    assert "testwert" in c.get("/classroom").text
    assert not c.app.state.db.execute("PRAGMA foreign_key_check").fetchall()


def test_freigabe_und_wochenplan(gruppe):
    c, codes = gruppe
    form = FORM | {"niveau": "Basis"}
    assert c.post("/classroom/auftraege", data=form).is_success
    assert "Basis" in c.get("/classroom/auftraege/1").text
    page = c.post(P + "/login", data={"code":codes[0]})
    assert "Basis" not in page.text
    token = c.post(P + "/start/1", follow_redirects=False).headers["location"].split("#cr=")[1]
    def wechseln(aktion):
        stand = re.search(r'name="stand" value="([^"]+)"', c.get(B).text)[1]
        return c.post(B, data=dict(aktion=aktion, id=1, stand=stand))
    assert wechseln("zurueck").is_success
    assert "Erkläre" not in c.get(P).text
    assert wechseln("freigabe").is_success
    assert c.get("/api/classroom/auftrag", headers={"Authorization":"Bearer "+token}).status_code == 401
    assert "Erkläre" in c.get(P).text
    for i in range(2):
        data = dict(aktion="speichern", revision="0", titel=f"Lesestunde {i}", tag=HEUTE,
                    p0="Lesen", q0="Text", m0=20)
        assert c.post(B + "/stunden/0", data=data).is_success
    assert "Lesestunde 1" in c.get(B + "/woche").text
    assert "Lesestunde 1" in c.get("/classroom?q=Lesestunde").text
    auswahl = {"stunden":["1-1", "2-1"]}
    assert c.post(B + "/auswahl", data=auswahl | {"aktion":"kopie","ziel":"2"}).is_success
    assert "Lesestunde 1" in c.get("/classroom/gruppen/2").text
    assert c.post(B + "/auswahl", data=auswahl | {"aktion":"Archiv"}).is_success
    assert "Lesestunde" not in c.get(B + "/woche").text
    assert c.post(B + "/auswahl", data=auswahl | {"aktion":"Archiv"}).status_code == 409


def test_fremde_lehrkraft_hat_keinen_zugriff(gruppe):
    c, codes = gruppe
    assert c.post("/classroom/auftraege", data=FORM).is_success
    assert c.post(P + "/login", data={"code": codes[0]}).is_success
    assert c.post(P + "/abgabe/1", data={"text": "Nur für 6a"}).is_success
    db = c.app.state.db
    with db:
        db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,created,rolle)
                      SELECT 'zweite',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
    c.post("/classroom/logout")
    _login(c, "zweite")
    for route in (B, B + "/vorschau/1", B + "/stunden/0", B + "/woche"):
        assert c.get(route).status_code == 404
    assert c.post(B + "/feedback", data=dict(auftrag=1, mitglied=1, version=1, text="Fremd")).status_code == 409
    assert "Fremd" not in c.get(P).text
    assert B not in c.get("/classroom/gruppen").text
    assert "/classroom/auftraege/1" not in c.get("/classroom?q=Plus").text
