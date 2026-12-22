import json
import re

from fastapi.testclient import TestClient

from classroom_frontend.foerderung import PLAENE
from classroom_frontend.main import create_app
from test_ansichten import classroom, _login
from test_erhebungen import _werte

GRUPPE = "/classroom/gruppen/1"
BASIS = GRUPPE + "/erhebungen"
URL = BASIS + "/1/foerderung"
PORTAL = "/classroom/mein"


def _katalog(root):
    ordner = root / "klasse-katalog"
    (ordner / "apps").mkdir(parents=True)
    datei = "c4_teilen.html"
    (ordner / "apps" / datei).write_text("Test")
    karte = {"titel": "Aufteilen & Verteilen", "v": "test1", "modi": [
        {"id": "verteilen", "titel": "Teller", "stufen": [
            {"id": "1", "titel": "Einstieg", "url": "apps/c4_teilen.html?modus=verteilen&stufe=1"}]},
        {"id": "aufteilen", "titel": "Tüten", "stufen": [
            {"id": "2", "titel": "Gruppen", "url": "apps/c4_teilen.html?modus=aufteilen&stufe=2"}]}]}
    katalog = ordner / "katalog.json"
    katalog.write_text(json.dumps({datei: karte}))
    return katalog


def _material(root):
    (root / "materials").mkdir(parents=True)
    (root / "index.html").write_text("<body></body>")
    url = "materials/material-" + "a" * 24 + ".pdf"
    (root / url).write_bytes(b"PDF")
    item = dict(area="division", level="Lücken", name="Teilen & Malnehmen", url=url)
    (root / "catalog.json").write_text(json.dumps({"materials": [
        item, dict(item, level="ok", name="Vertiefung Division"),
        dict(item, url="foerdermaterial-komplett.zip", name="Archiv"),
        dict(item, url="materials/../beispielbrief.pdf", name="Pfad")]}))
    return "/classroom/lernstand/" + url


def test_persoenliche_foerderung(classroom, monkeypatch):
    root, build = classroom / "web", classroom / "lernstand"
    katalog = _katalog(root)
    pdf = _material(build)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    monkeypatch.setenv("OM_LERNSTAND_DIR", str(build))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert client.get(URL, follow_redirects=False).status_code == 303
        assert client.get(pdf, follow_redirects=False).status_code == 303
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        cards = client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        codes = re.findall(r"<code>([A-Z0-9-]+)</code>", cards.text)
        data = {"datum": "2025-01-01", **_werte(1, 3, 4, 1, 5, 9)}
        assert URL in client.post(BASIS, data=data).text
        db = client.app.state.db
        page = client.get(URL)
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
        assert "Förderung für Igel" in page.text and "Fuchs" not in page.text
        assert "Teilen &amp; Malnehmen" in page.text and pdf in page.text
        assert "Vertiefung Division" not in page.text and "foerdermaterial-komplett" not in page.text
        assert "beispielbrief" not in page.text and client.get(pdf).content == b"PDF"
        assert "Keine passende Lernapp" in page.text
        keys = re.findall(r'name="pos" value="([a-f0-9]+)"', page.text)
        assert len(keys) == 2 and f'value="{keys[0]}" checked' in page.text
        selected = {"pos": keys[0]}
        for invalid in ({}, {"pos": "falsch"}, {**selected, "ziel": "2"}, {"pos": [keys[0]] * 2}):
            assert client.post(URL, data=invalid).status_code == 409
        orig = katalog.read_text()
        katalog.write_text(orig.replace("test1", "andere-version"))
        assert client.post(URL, data=selected).status_code == 409
        katalog.write_text(orig)
        assert not db.execute("SELECT id FROM classroom_auftraege").fetchall()
        db.execute("INSERT INTO classroom_archiv VALUES(1)")
        assert client.post(URL, data=selected).status_code == 404
        db.execute("DELETE FROM classroom_archiv")
        with db:
            db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,created,rolle)
                          SELECT 'andere',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
            db.execute("UPDATE classroom_gruppen SET lehrer_id=2")
        assert client.get(URL).status_code == client.post(URL, data=selected).status_code == 404
        db.execute("UPDATE classroom_gruppen SET lehrer_id=1")
        created = client.post(URL, data=selected, follow_redirects=False)
        assert created.status_code == 303 and created.headers["location"] == "/classroom/auftraege/1"
        assert client.get(created.headers["location"]).status_code == 200
        assert db.execute("SELECT * FROM classroom_zielgruppe").fetchall() == [(1, 1)]
        title, positions = db.execute("SELECT titel,positionen FROM classroom_auftraege").fetchone()
        assert "Igel" not in title and "Lücken" not in positions and "pdf" not in positions
        assert [p["set"] for p in json.loads(positions)] == ["app|c4_teilen.html|verteilen|1"]
        assert db.execute("SELECT * FROM classroom_lernstand5_auftraege").fetchall() == [(1, 1, 1)]
        assert title not in client.post(PORTAL + "/login", data={"code": codes[1]}).text
        assert client.post(PORTAL + "/start/1").status_code == 404
        assert title in client.post(PORTAL + "/login", data={"code": codes[0]}).text
        assert client.post(PORTAL + "/start/1", follow_redirects=False).status_code == 303
        latest = client.post(BASIS, data={**data, "datum": "2025-01-02", "p1_2": "4"})
        assert URL not in latest.text and latest.text.count("Förderung planen") == 1
        assert client.post(URL, data=selected).status_code == 404
        page = client.get(BASIS + "/2/foerderung")
        assert "Persönlichen Auftrag vergeben" not in page.text
        assert "Teilen &amp; Malnehmen" not in page.text and "Vertiefung Division" in page.text
        profil = BASIS + "?ansicht=verlauf&mitglied=1"
        assert "Erhebung vom 01.01.2025" in client.get(profil).text
        assert "Nachtest ab " in client.get(profil).text
        assert "Erhebung vom 02.01.2025" not in client.get(profil).text
        assert "Aktive Förderaufträge" not in client.get(BASIS + "?ansicht=verlauf&mitglied=2").text
        assert client.post(profil, data={"loeschen": "1", "bestaetigt": "ja"}).is_success
        assert "Erhebung gelöscht" in client.get(profil).text
        assert title in client.get(PORTAL).text
        db.execute("UPDATE classroom_auftraege SET expires='2000-01-01'")
        assert "Aktive Förderaufträge" not in client.get(profil).text
        assert "Förderaufträge<b>0" in client.get(BASIS).text


def test_alle_stufen_abgedeckt():
    assert [set(stufen) for _, stufen in PLAENE] == [
        *[{"Lücken", "ok"}] * 3, {"1a", "1b", "2", "3"}, {"1", "2a", "2b", "3"}]


def test_foerdergruppen(classroom, monkeypatch):
    root, build = classroom / "web", classroom / "lernstand"
    katalog = _katalog(root)
    pdf = _material(build)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    monkeypatch.setenv("OM_LERNSTAND_DIR", str(build))
    url = BASIS + "/foerdergruppen"
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert client.get(url, follow_redirects=False).status_code == 303
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        cards = client.post(GRUPPE, data={"aktion": "hinzufuegen",
                                       "kuerzel": "Igel\nFuchs\nEule\nLuchs\nWolf\nBiber"})
        codes = re.findall(r"<code>([A-Z0-9-]+)</code>", cards.text)
        assert "Zuerst eine Erhebung" in client.get(url).text
        data = {"datum": "2025-01-01"}
        for mid in range(1, 6):
            data.update(_werte(mid, 4, 3, 1, 5, 6))
        assert url in client.post(BASIS, data=data).text
        client.post(BASIS, data={"datum": "2025-02-01", **_werte(3, 4, 4, 4, 10, 12)})
        client.post(GRUPPE, data={"aktion": "sperren", "id": 4, "bestaetigt": "ja"})
        db = client.app.state.db
        page = client.get(url)
        assert page.headers["cache-control"] == "no-store"
        assert "Ohne Erhebung · Biber" in page.text

        def division():
            html = client.get(url).text.split('id="division"')[1].split("</details>")[0]
            assert "Lücken · 3 von 4" in html and "Zugang inaktiv" in html
            assert set(re.findall(r'name="ziel" value="(\d+)"', html)) == {"1", "2", "5"}
            assert pdf in html and "Eule" not in html and "Biber" not in html
            return {"stand": re.search(r'name="stand" value="(\w+)"', html)[1],
                    "pos": re.findall(r'name="pos" value="(\w+)"', html), "ziel": ["1", "2"]}

        selected = division()
        assert len(selected["pos"]) == 2
        for change in ({"ziel": []}, {"ziel": ["1", "1"]}, {"ziel": ["3"]}, {"ziel": ["4"]},
                       {"ziel": ["6"]}, {"stand": "alt"}, {"pos": []}, {"pos": ["falsch"]}):
            assert client.post(url, data=selected | change).status_code == 409
        assert client.post(url, data=selected, headers={"Origin": "https://fremd.example"}).status_code == 403
        client.post(BASIS, data={"datum": "2025-02-01", **_werte(1, 3, 4, 1, 9, 5)})
        assert client.post(url, data=selected).status_code == 409
        selected = division()
        orig = katalog.read_text()
        katalog.write_text(orig.replace("test1", "version2"))
        assert client.post(url, data=selected).status_code == 409
        katalog.write_text(orig)
        db.execute("INSERT INTO classroom_archiv VALUES(1)")
        assert client.post(url, data=selected).status_code == client.get(url).status_code == 404
        db.execute("DELETE FROM classroom_archiv")
        db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,created,rolle)
                      SELECT 'andere',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
        db.execute("UPDATE classroom_gruppen SET lehrer_id=2")
        assert client.get(url).status_code == client.post(url, data=selected).status_code == 404
        db.execute("UPDATE classroom_gruppen SET lehrer_id=1")
        assert not db.execute("SELECT id FROM classroom_auftraege").fetchall()
        response = client.post(url, data=selected, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/classroom/auftraege/1"
        assert db.execute("SELECT * FROM classroom_zielgruppe ORDER BY mitglied").fetchall() == [(1, 1), (1, 2)]
        title, positions = db.execute("SELECT titel,positionen FROM classroom_auftraege").fetchone()
        assert title == "[5a] Division üben" and len(json.loads(positions)) == 2
        assert all(w not in positions for w in ("Lücken", "Igel", "Fuchs", ".pdf", "2025-"))
        for index in (0, 1, 2, 4, 5):
            portal = client.post(PORTAL + "/login", data={"code": codes[index]})
            assert (title in portal.text) == (index in (0, 1))
            start = client.post(PORTAL + "/start/1", follow_redirects=False)
            assert start.status_code == (303 if index in (0, 1) else 404)
            if index == 0:
                auth = {"Authorization": "Bearer " + start.headers["location"].split("#cr=")[1]}
                for pos in range(2):
                    res = client.put("/api/classroom/fortschritt", headers=auth,
                                     json={"pos": pos, "status": "erledigt"})
                    assert res.is_success
        # Derselbe Titel aus einem normalen Auftrag darf nicht als Förderung gezählt werden.
        normal = client.post("/classroom/auftraege", data={"titel": "Division üben", "lerngruppe": "1",
                             "portal": "ja", "pos": json.loads(positions)[0]["set"]})
        assert normal.is_success
        seite = client.get(BASIS).text
        assert "Förderaufträge<b>1" in seite and "Alle Übungen erledigt · 1 von 2" in seite
        assert "Erhebung vom 01.02.2025 · 2 / 2 erledigt" in seite
        assert "Erhebung vom 01.01.2025 · 0 / 2 erledigt" in seite
        assert "Division üben · Nr. 2" in seite.split("Weitere aktive Portalaufträge")[1]
        person = client.get(BASIS + "?ansicht=verlauf&mitglied=2").text
        assert "Erhebung vom 01.01.2025 · 0 / 2 erledigt" in person
        assert "Erhebung vom 01.02.2025" not in person

        # Vergabe am 03.02. (Schulzeit). Nachgetragene Tests und Runden am
        # jeweiligen Stichtag dürfen die zeitliche Reihenfolge nicht verfälschen.
        db.execute("UPDATE classroom_auftraege SET created='2025-02-02T23:30:00+00:00' WHERE id=1")
        pid, = db.execute("SELECT id FROM classroom_pseudonyme WHERE auftrag_id=1 AND pseudonym='Igel'").fetchone()
        for pos, zeit, n in [(0, "04T10:00", 1), (0, "04T11:00", 2), (1, "02T23:29", 1),
                             (1, "04T12:00", 0), (1, "04T23:00", 1), (1, "06T12:00", 2)]:
            db.execute("INSERT INTO classroom_runden(pseudonym_id,pos,erstellt,daten) VALUES(?,?,?,?)",
                       (pid, pos, f"2025-02-{zeit}:00+00:00", json.dumps({"bearbeitet": n})))
        for tag, wert in [(3, 0), (7, 4), (5, 3)]:
            assert client.post(BASIS, data={"datum": f"2025-02-{tag:02}", **_werte(1, 4, 3, wert, 5, 6)}).is_success
        seite = client.get(BASIS).text
        assert "Nachtests · 1 von 2" in seite and "Nachtest vom 05.02.2025" in seite
        assert 'data-label="Vor Nachtest geübt">1 von 2' in seite
        assert 'data-label="Nachtest">3/4' in seite and "<strong>+2</strong>" in seite
        assert 'mitglied=2">Nachtest erfassen' in seite and "Keine Runde erfasst" in seite
        assert "Nachtest vom" not in client.get(BASIS + "?ansicht=verlauf&mitglied=2").text
        db.execute("DELETE FROM classroom_lernstand5 WHERE datum='2025-02-05'")
        assert "Nachtest vom 07.02.2025" in client.get(BASIS).text
        db.execute("DELETE FROM classroom_lernstand5 WHERE datum='2025-02-01' AND mitglied=1")
        seite = client.get(BASIS).text
        assert "Erhebung gelöscht" in seite and "Nachtests · 0 von 2" in seite


def test_mehrere_bereiche(classroom, monkeypatch):
    root = classroom / "web"
    _katalog(root)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel"})
        client.post(BASIS, data={"datum": "2025-01-01", **_werte(1, 4, 3, 1, 5, 9)})
        key = re.search(r'name="pos" value="([a-f0-9]+)"', client.get(URL).text)[1]
        assert client.post(URL, data={"pos": key}).is_success
        db = client.app.state.db
        pos = json.loads(db.execute("SELECT positionen FROM classroom_auftraege").fetchone()[0])
        pos.extend([{"set": "app|e6_sachaufgaben.html|wichtig|3"}, {"set": "unbekannt"}])
        db.execute("UPDATE classroom_auftraege SET positionen=?,created='2025-01-01T10:00:00+00:00'",
                   (json.dumps(pos),))
        client.post(BASIS, data={"datum": "2025-01-02", **_werte(1, 3, 3, 1, 3, 10)})
        vergleich = client.get(BASIS).text.split("Aktive Förderaufträge")[1]
        assert "Division" in vergleich and "Operationsverständnis" in vergleich
        assert "Subtraktion" not in vergleich and "ohne eindeutige Zuordnung" in vergleich
        assert "<strong>±0</strong>" in vergleich and "<strong>-2</strong>" in vergleich
