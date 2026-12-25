"""Kompetenztest in der Materialansicht und als eigene Seite für Aufträge."""

import hashlib
import json
import re

from fastapi.testclient import TestClient

from classroom_core.config import Settings
from classroom_frontend.main import create_app

from test_ansichten import _create, _login, _publish, _publish_view, _submit, classroom  # noqa: F401

TEST = {"schema": "classroom.test/1", "titel": "Teste dich", "kompetenzen": [
    {"id": nr, "titel": f"Kompetenz {nr}", "aufgaben": [{"typ": "eingabe", "text": "Rechne", "erklaerung": "GEHEIM",
     "felder": [{"vor": "1 + 1 =", "loesung": 2}, {"vor": "2 + 2 =", "loesung": 4}]}]} for nr in ("1", "2")]}
DATEI = json.dumps(TEST).encode()


def _katalog(scope):
    from classroom_core.catalog.manifest_v1 import from_manifest_v1, normalize_paths_for_release
    stunde = {"id": "eins", "titel": "Stunde", "datum": "2026-12-01", "material": [
        {"name": "sd.qmd", "titel": "Bogen", "pdf": "sd.pdf", "kind": "worksheet", "diagnose": [
            {"nr": "1", "text": "Rechnen <b>", "kompetenzen": ["Ich kann addieren."], "beispiel": "3 + 4", "tipp": "TIPP",
             "test": "t"}, {"nr": "2", "text": "Ohne Test", "tipp": "ALTER TIPP"}]}],
        "uebungen": [{"set": "t", "titel": "Teste dich", "titel_alt": "Teste dich", "thema_alt": "Rechnen",
                      "url": f"/{scope}/tests/sd.json", "sha256": hashlib.sha256(DATEI).hexdigest()}]}
    return normalize_paths_for_release(from_manifest_v1({"schema": 1, "klasse": scope, "stunden": [stunde]}, scope))


def _start(client, url, headers, kompetenzen):
    response = client.post(url, headers=headers, json={"kompetenzen": kompetenzen})
    assert response.status_code == 200, response.text
    fassung = response.json()
    assert "seed" not in fassung and fassung["attempt"]
    assert "GEHEIM" not in json.dumps(fassung)
    return fassung


def test_test_in_der_materialansicht(classroom):  # noqa: F811
    from classroom_core.codes import create_code
    settings, scope = Settings.from_env(), "klasse-05"
    release = _publish(classroom, settings, _katalog(scope),
                       {scope + "/sd.pdf": b"%PDF-1.6 x", scope + "/tests/sd.json": DATEI})
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        base = _publish_view(client, "material", ident) + "/lernen"
        form = dict(release=release, subject="", topic="", subtopic="", category="", year="", order="newest", learning="yes")
        path = f"/classroom/ansichten/{ident}/bearbeiten"
        assert _submit(client, path, form).status_code == 200
        db = client.app.state.db

        def zugang(kind):
            return {"X-Code": create_code(db, klasse=scope, lerngruppe="", kind=kind,
                                          pepper=settings.code_pepper, expires="2099-12-31")}

        einzel, klasse = zugang("einzeln"), zugang("klasse")
        daten = client.get(base, headers=einzel).json()
        html = daten["html"]
        assert "Rechnen &lt;b&gt;" in html and "Ich kann addieren." in html and "3 + 4" in html
        assert "TIPP</p>" in html and html.count("ziel-tipp") == 1
        assert html.count("data-test-nr") == 1 and html.count("data-app") == 0 and daten["exercises"] == {}
        token = re.search('data-test="([a-f0-9]{64})"', html)[1]
        url = base + "/test/" + token

        fassung = _start(client, url, einzel, ["1"])
        assert [k["id"] for k in fassung["kompetenzen"]] == ["1"]
        assert db.execute("SELECT COUNT(*) FROM events WHERE type='test'").fetchone()[0] == 0
        antwort = {"kompetenzen": ["1"], "attempt": fassung["attempt"],
                   "antworten": {"1/1": ["2", "geheime Antwort"]}}
        ergebnis = client.post(url, headers=einzel, json=antwort).json()
        assert ergebnis["kompetenzen"][0]["aufgaben"][0]["erklaerung"] == "GEHEIM"

        klassen_fassung = _start(client, url, klasse, ["1"])
        klassen_antwort = {**antwort, "attempt": klassen_fassung["attempt"], "geraet": "abcdefgh1"}
        assert client.post(url, headers=klasse, json=klassen_antwort).status_code == 200
        zeilen = db.execute("SELECT set_id,stunde,version,data FROM events WHERE type='test' ORDER BY id").fetchall()
        assert [json.loads(z[3]) for z in zeilen] == [{"kompetenzen": {"1": [1, 2]}},
                                                     {"kompetenzen": {"1": [1, 2]}, "geraet": "abcdefgh1"}]
        assert zeilen[0][:2] == ("t", "eins") and zeilen[0][2]
        bogen, = client.get(base, headers=einzel).json()["diagnoses"].values()
        assert (bogen["geprueft"]["1"]["ok0"], bogen["geprueft"]["1"]["n"]) == (1, 2)
        bogen, = client.get(base, headers=klasse).json()["diagnoses"].values()
        assert bogen["geprueft"] == {}

        for falsch in ({"kompetenzen": ["9"]}, {**antwort, "attempt": None},
                       {**antwort, "antworten": []}, {**antwort, "seed": 123}, []):
            assert client.post(url, headers=einzel, json=falsch).status_code == 400
        assert client.post(url, headers=einzel, json=antwort).status_code == 400  # Replay
        runde = {"stars": 3, "correct": 2, "total": 2}
        assert client.post(base + "/stand/" + token, headers=einzel, json=runde).status_code == 404
        assert client.post(base + "/app/" + token, data={"code": einzel["X-Code"]}).status_code == 404
        # Ohne freigegebene Übungen bleibt der Bogen, der Test aber nicht.
        assert _submit(client, path, {**form, "category": "sheets"}).status_code == 200
        html = client.get(base, headers=einzel).json()["html"]
        assert "Ich kann addieren." in html and "data-test" not in html
        assert client.post(url, headers=einzel, json={}).status_code == 404


def test_eigene_seite_aus_webroot_und_release(classroom, monkeypatch):  # noqa: F811
    from classroom_core.classroom_basis import create_auftrag, make_token, token_ablauf, upsert_pseudonym

    web = classroom / "web"
    for klasse in ("klasse-05", "klasse-06"):
        (web / klasse / "tests").mkdir(parents=True)
    (web / "klasse-06/tests/sd.json").write_bytes(DATEI)
    monkeypatch.setenv("OM_WEBROOT", str(web))
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    _publish(classroom, settings, _katalog("klasse-05"),
             {"klasse-05/sd.pdf": b"%PDF-1.6 x", "klasse-05/tests/sd.json": DATEI})
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        for klasse in ("klasse-05", "klasse-06"):
            for path in (f"/{klasse}/tests/sd.json", f"/{klasse}/tests/sd.json/",
                         f"/{klasse}//tests/sd.json", f"/{klasse}/tests/%2e%2e/tests/sd.json",
                         f"/{klasse}/tests/%2e%2e%2ftests%2fsd.json"):
                response = client.get(path)
                assert response.status_code == 404 and "GEHEIM" not in response.text
            url = f"/classroom/test/{klasse}/sd"
            seite = client.get(url)
            assert seite.status_code == 200 and "Teste dich" in seite.text and "GEHEIM" not in seite.text
            assert "frame-ancestors 'self'" in seite.headers["content-security-policy"]
            for body in ({"kompetenzen": None}, {"seed": 123, "antworten": {}},
                         {"kompetenzen": ["1"], "antworten": {}}):
                anonym = client.post(url, json=body)
                assert anonym.status_code == 401 and "GEHEIM" not in anonym.text

            # Ein Schüler-Ticket gilt nur für die genau zugewiesene Position und deren Filter.
            auftrag, _ = create_auftrag(
                client.app.state.db, settings, lehrer_id=1, titel="Testauftrag", modus="code",
                positionen=[{"klasse": klasse, "stunde": "eins", "set": "t",
                             "url": f"/{klasse}/tests/sd.json?kompetenzen=1", "titel": "Teste dich"}],
                expires="2099-12-31")
            upsert_pseudonym(client.app.state.db, auftrag["id"], "Testfuchs", "code")
            token = make_token(settings, auftrag["id"], "Testfuchs", token_ablauf(settings, auftrag["expires"]))
            auth = {"Authorization": "Bearer " + token}
            start_url = url + "?kompetenzen=1&embed=1&pos=0"
            schueler_fassung = _start(client, start_url, auth, ["1"])
            assert [k["id"] for k in schueler_fassung["kompetenzen"]] == ["1"]
            antwort = {"kompetenzen": ["1"], "attempt": schueler_fassung["attempt"],
                       "antworten": {"1/1": ["2", "4"]}}
            ergebnis = client.post(start_url, headers=auth, json=antwort)
            assert ergebnis.status_code == 200 and (ergebnis.json()["richtig"], ergebnis.json()["gesamt"]) == (2, 2)
            assert client.post(start_url, headers=auth, json=antwort).status_code == 400  # Replay

            for path, body in (
                    (url + "?kompetenzen=1&embed=1", {"kompetenzen": ["1"]}),
                    (url + "?embed=1&pos=0", {"kompetenzen": ["1"]}),
                    (url + "?kompetenzen=2&embed=1&pos=0", {"kompetenzen": ["2"]}),
                    (url + "?kompetenzen=1&embed=1&pos=1", {"kompetenzen": ["1"]}),
                    (start_url + "&pos=0", {"kompetenzen": ["1"]}),
                    (url + "?kompetenzen=1&embed=0&pos=0", {"kompetenzen": ["1"]})):
                assert client.post(path, headers=auth, json=body).status_code == 403
            andere = _start(client, start_url, auth, ["1"])
            assert client.post(start_url, headers=auth, json={
                "kompetenzen": ["2"], "attempt": andere["attempt"], "antworten": {}}).status_code == 403

        # Lehrkräfte dürfen die Vorschau weiterhin mit ihrer Sitzung auswerten.
        _login(client)
        url = "/classroom/test/klasse-05/sd"
        fassung = _start(client, url, {}, None)
        ergebnis = client.post(url, json={"kompetenzen": ["1", "2"], "attempt": fassung["attempt"],
                                          "antworten": {"1/1": ["2", "4"], "2/1": ["2", "4"]}})
        assert ergebnis.status_code == 200 and (ergebnis.json()["richtig"], ergebnis.json()["gesamt"]) == (4, 4)
        assert client.post(url, json={"seed": 1, "antworten": {}}).status_code == 400
        assert client.post(url, content=b"x").status_code == 400
        assert client.post(url, content=b"x" * 70000).status_code == 413
        assert client.post(url, json={}, headers={"Origin": "https://fremd.example"}).status_code == 403
        assert client.get("/classroom/test/klasse-05/fehlt").status_code == 404
        assert "/classroom/test/klasse-05/sd" in client.get("/classroom").text


def test_kopfuebung_im_auftrag(classroom, monkeypatch):  # noqa: F811
    """Karte und Filter im Katalog, Übungslink nach einem Fehler, schwere Aufgaben für die Lehrkraft."""
    from classroom_core.classroom_basis import create_auftrag, make_token, token_ablauf, upsert_pseudonym

    kopfuebung = {"schema": "classroom.test/1", "titel": "Kopfübung: <b>", "kompetenzen": [
        {"id": kid, "titel": titel, "ueben": {"app": app, "modus": "bis20", "stufe": 1},
         "aufgaben": [{"typ": "eingabe", "text": "Rechne", "felder": [{"vor": "1 + 1 =", "loesung": 2}]}]}
        for kid, titel, app in (("plus", "Addieren", "addition"), ("minus", "Sub<i>", "gibt_es_nicht"))]}
    web = classroom / "web"
    (web / "klasse-06/tests").mkdir(parents=True)
    (web / "klasse-06/tests/ku.json").write_text(json.dumps(kopfuebung))
    (web / "klasse-06/tests/sd.json").write_bytes(DATEI)
    (web / "klasse-06/manifest.json").write_text(json.dumps({"schema": 1, "klasse": "klasse-06", "stunden": [
        {"id": "eins", "titel": "S", "datum": "2026-12-01", "thema": "Zahlen", "material": [], "uebungen": [
            {"set": "test-ku", "titel": "Kopfübung", "titel_alt": "Kopfübung Zahlen", "art": "Kopfübung", "url": "/klasse-06/tests/ku.json"},
            {"set": "test-sd", "titel": "Teste dich", "titel_alt": "Teste dich", "url": "/klasse-06/tests/sd.json"}]}]}))
    (web / "klasse-katalog").mkdir()
    (web / "klasse-katalog/katalog.json").write_text(json.dumps({"addition.html": {
        "app": "addition.html", "titel": "Kopfrechnen", "thema": "Addition", "subject": "mathematik", "klassen": [6], "bild": "",
        "modi": [{"id": "bis20", "titel": "Bis 20", "stufen": [{"id": "1", "titel": "Leicht", "url": "apps/addition.html?stufe=1"}]}]}}))
    monkeypatch.setenv("OM_WEBROOT", str(web))
    settings = Settings.from_env()
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        alle, gefiltert = client.get("/classroom").text, client.get("/classroom?sammlung=kopfuebung").text
        assert "Teste dich" in alle and "Kopfübung Zahlen" in alle and "Kopfübungen</option>" in alle
        assert "Kopfübung Zahlen" in gefiltert and "Teste dich" not in gefiltert and "Leicht" not in gefiltert

        db = client.app.state.db
        auftrag, _ = create_auftrag(db, settings, lehrer_id=1, titel="A", modus="code", expires="2099-12-31", positionen=[
            {"klasse": "klasse-06", "stunde": "eins", "set": "test-ku", "url": "/klasse-06/tests/ku.json", "titel": "Kopfübung"}])
        url, detail = "/classroom/test/klasse-06/ku?pos=0", f"/classroom/auftraege/{auftrag['id']}"
        for name, eingabe in (("Fuchs", "3"), ("Dachs", "2"), ("Luchs", "9")):
            assert "Welche Aufgabe fiel schwer?" not in client.get(detail).text
            upsert_pseudonym(db, auftrag["id"], name, "code")
            auth = {"Authorization": "Bearer " + make_token(settings, auftrag["id"], name, token_ablauf(settings, auftrag["expires"]))}
            for kid, antwort in (("plus", eingabe), ("minus", "2" if name == "Fuchs" else "0")):
                fassung = _start(client, url, auth, [kid])
                k, = client.post(url, headers=auth, json={"kompetenzen": [kid], "attempt": fassung["attempt"],
                                                          "antworten": {f"{kid}/1": [antwort]}}).json()["kompetenzen"]
                erwartet = ({"titel": "Kopfrechnen · Bis 20", "href": "/klasse-katalog/apps/addition.html?stufe=1"}
                            if kid == "plus" and eingabe != "2" else None)
                assert k.get("ueben") == erwartet
        seite = client.get(detail).text
        assert "Welche Aufgabe fiel schwer?" in seite and "Sub&lt;i&gt;: 33% richtig" in seite and "3 Personen" in seite
