"""Diagnose & Förderung: Test vergeben, Stand je Kompetenz, Förderung mit Nutzungsübersicht."""

import copy
import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import classroom_frontend
from classroom_core.classroom_basis import rotate_code
from classroom_core.config import Settings
from classroom_frontend.main import create_app

from test_ansichten import _login, classroom  # noqa: F401

TEST = {"schema": "classroom.test/1", "titel": "Startklar <b>", "kompetenzen": [
    {"id": nr, "titel": titel, "aufgaben": [{"typ": "eingabe", "text": "Rechne",
     "felder": [{"vor": "1 + 1 =", "loesung": 2}, {"vor": "2 + 2 =", "loesung": 4}]}]}
    for nr, titel in (("1", "Plus"), ("2", "Minus"))]}


def _webroot(klasse="klasse-05"):
    web = Path(Settings.from_env().webroot)
    ordner = web / klasse
    (ordner / "tests").mkdir(parents=True, exist_ok=True)
    (ordner / "tests/s.json").write_text(json.dumps(TEST))
    (ordner / "manifest.json").write_text(json.dumps({"schema": 1, "klasse": klasse, "stunden": [
        {"id": "eins", "titel": "Stunde", "datum": "2026-12-01", "uebungen": [
            {"set": "s", "titel": "Startklar", "url": f"/{klasse}/tests/s.json"}]}]}))


def test_diagnose_ablauf(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_WEBROOT", str(classroom / "web"))
    _webroot()
    shutil.copytree(Path(classroom_frontend.__file__).parent / "demo/klasse-katalog", classroom / "web/klasse-katalog")
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        db = client.app.state.db
        seite = "/classroom/diagnose"
        assert "Lerngruppe anlegen" in client.get(seite).text
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Fuchs\nIgel"})
        html = client.get(seite).text
        assert "Startklar &lt;b&gt;" in html and "Startklar <b>" not in html
        assert client.get(seite + "?gruppe=9").status_code == 404
        druck = client.get(seite + "/druck/klasse-05/s").text
        assert "1 + 1 = ________" in druck and "1 + 1 = <b>2</b>" not in druck
        assert "1 + 1 = <b>2</b>" in client.get(seite + "/druck/klasse-05/s?loesung=1").text

        assert client.post(seite, data={"gruppe": "1", "test": "klasse-05/nein"}).status_code == 404
        vergeben = client.post(seite, data={"gruppe": "1", "test": "klasse-05/s"})
        assert vergeben.url.path == "/classroom/auftraege/1"
        positionen = json.loads(db.execute("SELECT positionen FROM classroom_auftraege").fetchone()[0])
        assert [p["url"].split("?")[1] for p in positionen] == ["kompetenzen=1", "kompetenzen=2"]

        with db:
            db.execute("INSERT INTO classroom_pseudonyme(auftrag_id,pseudonym,quelle,created) "
                       "VALUES(1,'Fuchs','gruppe','2026-12-02')")
            for pos, ok in ((0, 2), (1, 0)):
                db.execute("INSERT INTO classroom_runden(pseudonym_id,pos,runde,erstellt,daten) VALUES(1,?,?,?,?)",
                           (pos, "diagnose", "2026-12-02", json.dumps({"bearbeitet": 2, "geloest": ok})))
        html = client.get(seite).text
        assert 'st-erledigt">2/2' in html and 'st-in_arbeit">0/2' in html
        ziel = re.search(r"ziel=(\d+)#katalog", html)[1]
        katalog = client.get(f"/classroom?neu=1&lerngruppe=1&ziel={ziel}").text
        assert f"&quot;ziel&quot;: [&quot;{ziel}&quot;]" in katalog

        assert client.post("/classroom/auftraege", data={"titel": "Üben", "lerngruppe": "1", "ziel": ziel, "portal": "ja", "niveau": "Förderung",
                                                  "pos": "app|addition.html|bis20|1"}).is_success
        html = client.get(seite).text
        assert "<h2>Förderung</h2>" in html and "<td>0 / 1</td>" in html and "<th>Geübt</th>" in html


def test_karte_nennt_die_eignung():
    from classroom_core.kompetenztest import pruefe_test
    from classroom_frontend.diagnose_seiten import EIGNUNG, _karten
    for titel, satz in EIGNUNG.items():
        assert f"<p>{satz}</p>" in _karten({("klasse-05", "s"): (pruefe_test(TEST | {"titel": titel}), {})}, 1)
    assert "Geeignet" not in _karten({("klasse-05", "s"): (pruefe_test(TEST), {})}, 1)


def test_druck_zeichnet_auszeichnungen_und_maskiert():
    from classroom_frontend.diagnose_seiten import _text
    assert _text("x^{2} + frac{1}{2} <b>") == "x<sup>2</sup> + <sup>1</sup>⁄<sub>2</sub> &lt;b&gt;"


def test_fehler_erscheinen_nur_fuer_die_lehrkraft():
    from classroom_frontend.diagnose_seiten import _raster
    werte = {(1, "t", "1"): (0, 4, "", ["Übertrag <b>", "Null", "Null"])}
    html = _raster([(1, "Fuchs")], {("t", "1"): ("Plus", "T")}, werte, 1)
    assert '0/4<small class="quelle">Null (2-mal)</small><small class="quelle">Übertrag &lt;b&gt;</small>' in html


@pytest.mark.parametrize("fehler", [False, True])
def test_server_wertet_den_ersten_versuch_ohne_loesungen(classroom, monkeypatch, fehler):  # noqa: F811
    monkeypatch.setenv("OM_WEBROOT", str(classroom / "web"))
    if fehler:
        test = copy.deepcopy(TEST)
        test["kompetenzen"][0]["aufgaben"][0]["felder"][1]["falsch"] = [
            {"wert": 0, "fehler": "Halbiert <b>", "fehler_id": "F-MULT-01", "hinweis": "Addiere."}]
        monkeypatch.setitem(globals(), "TEST", test)
    _webroot()
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        db = client.app.state.db
        client.post("/classroom/gruppen", data={"name": "5a"})
        karten = client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Fuchs"}).text
        persoenlich = re.search(r"<code>([A-Z0-9-]+)</code>", karten)[1]
        beamer = client.post("/classroom/diagnose", data={"gruppe": "1", "test": "klasse-05/s"})
        assert beamer.url.path == "/classroom/auftraege/1"
        code = rotate_code(db, client.app.state.settings, 1)
        ticket = client.post("/api/classroom/beitreten", json={"code": code, "teilnehmercode": persoenlich,
                                                              "pseudonym": "x"}).json()["token"]
        auth = {"Authorization": "Bearer " + ticket}
        url = "/classroom/test/klasse-05/s?kompetenzen=1&pos=0"

        def versuch(antworten):
            start = client.post(url, headers=auth, json={"kompetenzen": ["1"]}).json()
            return client.post(url, headers=auth, json={"kompetenzen": ["1"], "attempt": start["attempt"],
                                                        "antworten": {"1/1": antworten}}).json()

        erster = versuch(["2", "0"])["kompetenzen"][0]
        assert erster["richtig"] == 1 and erster["aufgaben"][0]["loesung"] == []
        assert "Halbiert" not in json.dumps(erster)
        versuch(["2", "4"])
        daten = [json.loads(r[0]) for r in db.execute("SELECT daten FROM classroom_runden WHERE runde='diagnose'")]
        assert [(d["geloest"], d["bearbeitet"]) for d in daten] == [(1, 2)]
        if fehler:
            assert daten[0]["fehler"] == ["Halbiert <b>"]
            assert daten[0]["fehler_ids"] == ["F-MULT-01"]
            eigener = client.get("/api/classroom/auftrag", headers=auth)
            assert eigener.status_code == 200 and "Halbiert" not in eigener.text
            html = client.get("/classroom/diagnose?gruppe=1").text
            assert '1/2<small class="quelle">Halbiert &lt;b&gt;</small>' in html
        falsch = client.put("/api/classroom/fortschritt", headers=auth, json={"pos": 1, "status": "erledigt",
            "runde": "diagnose", "zaehler": {"bearbeitet": 2, "geloest": 2, "selbst": 2, "falsch": 0}})
        assert falsch.status_code == 400
