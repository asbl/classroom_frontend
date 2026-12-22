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


def test_alle_stufen_abgedeckt():
    assert [set(stufen) for _, stufen in PLAENE] == [
        *[{"Lücken", "ok"}] * 3, {"1a", "1b", "2", "3"}, {"1", "2a", "2b", "3"}]
