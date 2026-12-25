import json
import re

import pytest
from fastapi.testclient import TestClient

from classroom_core import rueckmeldungen as rm
from classroom_core.config import Settings

from classroom_frontend.admin import create_owner
from classroom_frontend.classroom_konten import _hash_pass
from classroom_frontend.main import create_app
from classroom_frontend.rueckmeldungen import URL, melde_link

from test_smoke import ADMIN_PASSWORT, classroom  # noqa: F401  (Fixture)

ORIGIN = {"Origin": "https://testserver"}


@pytest.fixture
def client(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_BASE_URL", "https://testserver")
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)
    with TestClient(create_app(), base_url="https://testserver", follow_redirects=False) as client:
        client.app.state.db.execute("INSERT INTO classroom_lehrer(id,username,passwort_hash,created,rolle)"
                                    " VALUES(2,'kollegin',?,'2026','lehrer')", (_hash_pass(ADMIN_PASSWORT),))
        yield client


def anmelden(client, name):
    client.cookies.clear()
    assert client.post("/classroom/login", headers=ORIGIN,
                       data={"username": name, "password": ADMIN_PASSWORT}).status_code == 303


def senden(client, url=URL, **daten):
    return client.post(url, headers=ORIGIN, data=daten)


def test_melden_beantworten_und_sichtbarkeit(client):
    assert client.get(URL).headers["location"] == "/classroom/login"
    anmelden(client, "kollegin")
    seite = client.get("/classroom/auftraege/7")      # fremder Auftrag, trotzdem kein Leck
    assert seite.status_code == 404
    seite = client.get(URL + "?von=/classroom/auftraege/7").text
    assert 'name="bezug" value="/classroom/auftraege/7"' in seite and "Wo klemmt es?" not in seite
    assert "javascript" not in client.get(URL + "?von=javascript:alert(1)").text
    assert senden(client, aktion="melden", art="technik", titel="<b>Kaputt</b>", text="Seite leer",
                  bezug="/classroom/auftraege/7", quelle="betrieb").status_code == 303
    assert senden(client, aktion="melden", art="technik", titel=" ").status_code == 400
    assert senden(client, aktion="bearbeiten", id="1", status="geplant").status_code == 403
    assert senden(client, aktion="uebernehmen", bezug="x").status_code == 403
    assert client.post(URL, data={"aktion": "melden"}, headers={"Origin": "https://evil.example"}).status_code == 403

    anmelden(client, "admin")
    seite = client.get(URL).text
    assert "Wo klemmt es?" in seite and "&lt;b&gt;Kaputt" in seite and "<b>Kaputt" not in seite
    assert "Lehrkraft · kollegin" in seite and 'href="/classroom/auftraege/7"' in seite
    antwort = senden(client, aktion="bearbeiten", id="1", status="behoben")
    assert antwort.status_code == 400 and "Bereich und Aufwand" in antwort.text
    assert senden(client, aktion="bearbeiten", id="99", status="neu").status_code == 404
    assert senden(client, aktion="bearbeiten", id="1", status="behoben", bereich="classroom", aufwand="S",
                  antwort="Seite lädt wieder", oeffentlich="ja").status_code == 303
    assert "<td>1</td><td>0</td><td>0</td>" in client.get(URL).text
    anmelden(client, "kollegin")
    assert "Seite lädt wieder" in client.get(URL).text


def test_elternlink(client):
    anmelden(client, "kollegin")
    assert senden(client, aktion="link", name="6a", bis="2020-01-01").status_code == 400
    bis = client.get(URL).text.split('name="bis" required value="')[1][:10]
    assert senden(client, aktion="link", name="6a", bis=bis).status_code == 303
    pfad = re.search(r"https://testserver(/classroom/eltern/[\w-]+)", client.get(URL).text)[1]
    client.cookies.clear()
    seite = client.get(pfad)
    assert seite.status_code == 200 and "allein zurecht" in seite.text and "Rückmeldung für 6a" in seite.text
    assert seite.headers["cache-control"] == "private, no-store"
    assert senden(client, pfad, allein="ja").status_code == 400
    assert senden(client, pfad, allein="nein", hakt="unklar", text="Mehr Beispiele").status_code == 200
    # referrer-policy no-referrer: Browser senden Origin null, aber Sec-Fetch-Site
    assert client.post(pfad, data={"allein": "ja", "hakt": "lob"},
                       headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"}).status_code == 200
    eintrag = rm.liste(client.app.state.db)[1]
    assert (eintrag["quelle"], eintrag["art"], eintrag["gruppe"], eintrag["lehrer"]) == ("eltern", "unklar", "6a", 2)
    anmelden(client, "admin")
    assert "Mehr Beispiele" in client.get(URL).text and pfad not in client.get(URL).text
    anmelden(client, "kollegin")
    assert "Mehr Beispiele" in client.get(URL).text
    assert senden(client, aktion="widerrufen", id="1").status_code == 303
    assert client.get(pfad).status_code == 404 and "Mehr Beispiele" in client.get(URL).text


def test_pruefanlass_aus_auftrag_uebernehmen(client):
    from classroom_core.classroom_basis import create_auftrag
    db = client.app.state.db
    _, code = create_auftrag(db, client.app.state.settings, lehrer_id=1, titel="T", modus="code", expires="2099-12-31",
                             positionen=[{"klasse": "klasse-05", "stunde": "std-1", "set": "s1", "url": "a.html",
                                          "titel": "Potenzen"}])
    ticket = client.post("/api/classroom/beitreten", json={"code": code, "pseudonym": "Fuchs"}).json()["token"]

    def melden(**feedback):
        return client.put("/api/classroom/fortschritt", headers={"Authorization": "Bearer " + ticket},
                          json={"pos": 0, "status": "erledigt", "feedback": feedback}).status_code

    assert melden(wert="hilfreich", grund="technik") == 400
    assert melden(wert="nicht-hilfreich", grund=["technik"]) == 400
    assert melden(wert="nicht-hilfreich", grund="technik", text="Knopf fehlt") == 200
    anmelden(client, "admin")
    seite = client.get(URL).text
    assert "Technikproblem gemeldet" in seite and "Knopf fehlt" in seite
    bezug = re.search(r'name="bezug" value="(daten[^"]+)"', seite)[1]
    for _ in range(2):      # Doppelklick legt nichts doppelt an
        assert senden(client, aktion="uebernehmen", bezug=bezug).status_code == 303
    eintrag, = rm.liste(db)
    assert eintrag["quelle"] == "daten" and "Knopf" not in json.dumps(eintrag) and "Steht auf der To-do-Liste" in client.get(URL).text
    assert senden(client, aktion="uebernehmen", bezug="daten|x|y|z").status_code == 400
    assert "Technik defekt: 1" in client.get("/classroom/auftraege/1").text


@pytest.mark.parametrize("pfad", ["/classroom/einladung/geheim", "/classroom/vertretung/geheim",
                                  "/classroom/rueckmeldungen", "/classroom/lernstand/x.html"])
def test_melde_link_ohne_geheime_pfade(pfad):
    assert melde_link(pfad) == URL + "#melden"
    assert melde_link("/classroom/gruppen/3/stunden/4") == URL + "?von=/classroom/gruppen/3/stunden/4#melden"
