from datetime import date, timedelta
import json
import re

from fastapi.testclient import TestClient

from classroom_core.cleanup import cleanup_expired
from classroom_frontend.foerderung import PLAENE
from classroom_frontend.main import create_app
from test_ansichten import classroom, _login
from material_beispiel import blatt
from classroom_frontend import lernstand_material
from test_erhebungen import _werte

GRUPPE = "/classroom/gruppen/1"
BASIS = GRUPPE + "/erhebungen"
URL = BASIS + "/1/foerderung"
PORTAL = "/classroom/mein"


def _liste(html, name):
    return html.split(f'id="ls-{name}"')[1].split("</details>")[0]


def _vorgang(html):
    return re.search(r'name="vorgang" value="([a-f0-9]{32})"', html)[1]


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


def _material(root, monkeypatch):
    """Gebaute App und Materialordner; gibt die Adresse des Lücken-Blatts zur Division zurück."""
    (root / "app").mkdir(parents=True)
    (root / "app" / "index.html").write_text("<body></body>")
    for ordner, name, breite in (("Stufe1", "Teilen & Malnehmen", 200), ("Stufe2", "Vertiefung Division", 300)):
        blatt(root / "material" / "division" / ordner / f"{name}.pdf", breite)
    monkeypatch.setenv("OM_LERNSTAND_APP", str(root / "app"))
    monkeypatch.setenv("OM_LERNSTAND_MATERIAL", str(root / "material"))
    ident = lernstand_material.laden(root / "material").katalog["materials"]
    return "/classroom/lernstand/" + next(m["url"] for m in ident if m["level"] == "Lücken")


def test_persoenliche_foerderung(classroom, monkeypatch):
    root, build = classroom / "web", classroom / "lernstand"
    katalog = _katalog(root)
    pdf = _material(build, monkeypatch)
    monkeypatch.setenv("OM_WEBROOT", str(root))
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
        assert "beispielbrief" not in page.text and client.get(pdf).content.startswith(b"%PDF")
        assert "Keine passende Lernapp" in page.text
        keys = re.findall(r'name="pos" value="([a-f0-9]+)"', page.text)
        assert len(keys) == 2 and f'value="{keys[0]}" checked' in page.text
        selected = {"pos": keys[0], "vorgang": _vorgang(page.text)}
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
        zugang = db.execute("SELECT code_hash,ticket FROM classroom_mitglieder WHERE id=1").fetchone()
        db.execute("UPDATE classroom_mitglieder SET gesperrt=1,code_hash=NULL,ticket=NULL WHERE id=1")
        inaktiv = client.get(URL).text
        assert "Zugang ist inaktiv" in inaktiv and "Persönlichen Auftrag vergeben" not in inaktiv
        assert client.post(URL, data=selected).status_code == 409
        assert not db.execute("SELECT id FROM classroom_auftraege").fetchall()
        db.execute("UPDATE classroom_mitglieder SET gesperrt=0,code_hash=?,ticket=? WHERE id=1", zugang)
        created = client.post(URL, data=selected, follow_redirects=False)
        assert created.status_code == 303 and created.headers["location"] == "/classroom/auftraege/1"
        assert client.post(URL, data=selected).status_code == 409
        assert db.execute("SELECT bereiche FROM classroom_lernstand5_vergabe").fetchall() == [("[2]",)]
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
    pdf = _material(build, monkeypatch)
    monkeypatch.setenv("OM_WEBROOT", str(root))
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
            return {"vorgang": _vorgang(html), "stand": re.search(r'name="stand" value="(\w+)"', html)[1],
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
        selected["verlauf"] = "ja"
        response = client.post(url, data=selected, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/classroom/auftraege/1"
        assert client.post(url, data=selected).status_code == 409
        assert db.execute("SELECT bereiche FROM classroom_lernstand5_vergabe").fetchall() == [("[2, 2]",)]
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
        planung = _liste(seite, "planung")
        assert "Förderbedarf ohne Auftrag · 3" in planung and "Igel" not in planung and "Zugang prüfen" in planung
        assert "Fuchs</strong> · Operationsverständnis" in planung
        assert "Wolf</strong> · Division, Operationsverständnis" in planung
        assert "Biber" not in planung and "Eule" not in planung
        uebungen = _liste(seite, "uebungen")
        assert "Aufträge mit offenen Übungen · 1" in uebungen
        assert "Fuchs" in uebungen and "Igel" not in uebungen and "Nr. 2" not in uebungen
        nachtests = _liste(seite, "nachtests")
        assert "Nachtests offen · 2" in nachtests and "Test eintragen" not in nachtests
        assert "Division üben · Nr. 2" in seite.split("Weitere aktive Portalaufträge")[1]
        person = client.get(BASIS + "?ansicht=verlauf&mitglied=2").text
        assert "Erhebung vom 01.01.2025 · 0 / 2 erledigt" in person
        assert "Erhebung vom 01.02.2025" not in person

        # Eine spätere Änderung des Plans darf Division nicht umklassifizieren.
        monkeypatch.setattr("classroom_frontend.foerdervergleich.APP_BEREICHE", {})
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
        basis2, = db.execute("SELECT erhebung FROM classroom_lernstand5_auftraege WHERE mitglied=2").fetchone()
        offen = {"auftrag": "1", "ausgangstest": str(basis2), "vorgang": selected["vorgang"], "nachtest": "offen"}
        assert client.post(BASIS + "?ansicht=verlauf&mitglied=2", data=offen).is_success
        assert "Nachtest offen" not in client.get(BASIS + "?ansicht=verlauf&mitglied=1").text
        db.execute("DELETE FROM classroom_lernstand5 WHERE datum='2025-02-05'")
        assert "Nachtest vom 07.02.2025" in client.get(BASIS).text
        db.execute("DELETE FROM classroom_lernstand5 WHERE datum='2025-02-01' AND mitglied=1")
        seite = client.get(BASIS).text
        assert "Erhebung gelöscht" in seite and "Nachtests · 0 von 2" in seite

        # Nur das Mitglied mit weiterhin vorhandenem Ausgangstest bleibt im Verlauf.
        db.execute("UPDATE classroom_auftraege SET expires=? WHERE id=1",
                   ((date.today() - timedelta(days=1)).isoformat(),))
        cleanup_expired(db)
        assert db.execute("""SELECT e.mitglied,h.erledigt FROM classroom_lernstand5_verlauf h
                             JOIN classroom_lernstand5 e ON e.id=h.erhebung""").fetchall() == [(2, 0)]
        db.execute("DELETE FROM classroom_mitglieder WHERE id=2")
        assert not db.execute("SELECT id FROM classroom_lernstand5_verlauf").fetchall()


def test_mehrere_bereiche(classroom, monkeypatch):
    root = classroom / "web"
    _katalog(root)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel"})
        client.post(BASIS, data={"datum": "2025-01-01", **_werte(1, 4, 3, 1, 5, 9)})
        page = client.get(URL).text
        key = re.search(r'name="pos" value="([a-f0-9]+)"', page)[1]
        assert client.post(URL, data={"pos": key, "vorgang": _vorgang(page)}).is_success
        db = client.app.state.db
        zweite = _vorgang(client.get(URL).text)
        assert zweite != _vorgang(page)
        assert client.post(URL, data={"pos": key, "vorgang": zweite}).is_success
        assert db.execute("SELECT COUNT(*) FROM classroom_auftraege").fetchone() == (2,)
        db.execute("DELETE FROM classroom_auftraege WHERE id=2")
        # Altauftrag ohne gespeicherte Kompetenzbereiche.
        db.execute("DELETE FROM classroom_lernstand5_vergabe")
        pos = json.loads(db.execute("SELECT positionen FROM classroom_auftraege").fetchone()[0])
        pos.extend([{"set": "app|e6_sachaufgaben.html|wichtig|3"}, {"set": "unbekannt"}])
        db.execute("UPDATE classroom_auftraege SET positionen=?,created='2025-01-01T10:00:00+00:00'",
                   (json.dumps(pos),))
        client.post(BASIS, data={"datum": "2025-01-02", **_werte(1, 3, 3, 1, 3, 10)})
        vergleich = client.get(BASIS).text.split("Aktive Förderaufträge")[1]
        assert "Division" in vergleich and "Operationsverständnis" in vergleich
        assert "Subtraktion" not in vergleich and "ohne eindeutige Zuordnung" in vergleich
        assert "<strong>±0</strong>" in vergleich and "<strong>-2</strong>" in vergleich


def test_foerderverlauf_nach_ablauf(classroom, monkeypatch):
    root = classroom / "web"
    _katalog(root)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    heute = date.today()
    def tag(n):
        return (heute + timedelta(days=n)).isoformat()

    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        client.post(BASIS, data={"datum": tag(-15), **_werte(1, 4, 4, 1, 9, 10),
                                 **_werte(2, 4, 4, 1, 9, 10)})
        db = client.app.state.db
        test_id, = db.execute("SELECT id FROM classroom_lernstand5 WHERE mitglied=1").fetchone()
        plan = f"{BASIS}/{test_id}/foerderung"
        for opt in (False, True, True, True, True):
            page = client.get(plan).text
            assert 'name="verlauf" value="ja">' in page
            form = {"pos": re.findall(r'name="pos" value="([a-f0-9]+)"', page), "vorgang": _vorgang(page)}
            if opt:
                form["verlauf"] = "ja"
            assert client.post(plan, data=form, follow_redirects=False).status_code == 303
        db.execute("DELETE FROM classroom_auftraege WHERE id=2")
        db.execute("UPDATE classroom_auftraege SET created=?,expires=?", (tag(-12)+"T10:00:00+00:00", tag(-1)))
        db.execute("UPDATE classroom_auftraege SET expires=? WHERE id=5", (tag(-91),))
        db.execute("""INSERT INTO classroom_pseudonyme(auftrag_id,pseudonym,quelle,created)
                    VALUES(3,'Igel','gruppe',?)""", (tag(-11),))
        for pos, offset in enumerate((-10, -8)):
            db.execute("""INSERT INTO classroom_runden(pseudonym_id,pos,erstellt,daten)
                          VALUES(1,?,?,?)""", (pos, tag(offset)+"T12:00:00+00:00", '{"bearbeitet":2}'))
        db.execute("INSERT INTO classroom_fortschritt VALUES(1,0,'erledigt','{}',?)", (tag(-4),))
        cleanup_expired(db)
        cleanup_expired(db)
        assert not db.execute("SELECT id FROM classroom_auftraege").fetchall()
        assert not db.execute("SELECT id FROM classroom_runden").fetchall()
        sql = "SELECT id,bis FROM classroom_lernstand5_verlauf ORDER BY id"
        assert db.execute(sql).fetchall() == [(1, tag(89)), (2, tag(89))]
        profil = BASIS + "?ansicht=verlauf&mitglied="
        assert "Abgeschlossene Förderaufträge" not in client.get(profil+"2").text
        assert "Nachtest erfassen" in client.get(profil+"1").text
        assert "Keine Tageswerte aufbewahrt" in client.get(profil+"1").text
        assert not db.execute("SELECT * FROM classroom_lernstand5_tageswerte").fetchall()
        seite = client.get(BASIS).text
        assert "Igel" not in _liste(seite, "planung") and "Fuchs" in _liste(seite, "planung")
        assert "Nachtests offen · 2" in _liste(seite, "nachtests")
        assert "Aufträge mit offenen Übungen · 0" in seite
        assert "bereits ein Förderauftrag" in client.get(plan).text
        client.post(BASIS, data={"datum": tag(-8), **_werte(1, 4, 4, 3, 9, 10)})
        html = client.get(profil+"1").text.split("Abgeschlossene Förderaufträge")[1]
        assert "1 / 2 erledigt" in html and 'data-label="Vor Nachtest geübt">1 von 2' in html
        assert "<strong>+2</strong>" in html and "/classroom/auftraege/" not in html
        delete = {"verlauf_loeschen": "1", "bestaetigt": "ja"}
        assert client.post(profil+"2", data=delete).status_code == 400
        assert client.post(profil+"1", data={"verlauf_loeschen": "1"}).status_code == 400
        assert client.post(profil+"1", data=delete).is_success
        assert db.execute("SELECT COUNT(*) FROM classroom_lernstand5").fetchone() == (3,)
        cleanup_expired(db, tag(89))
        assert db.execute(sql).fetchall() == [(2, tag(89))]
        cleanup_expired(db, tag(90))
        assert db.execute(sql).fetchall() == []


def test_nachtest_pro_auftrag_und_verlauf(classroom, monkeypatch):
    root = classroom / "web"
    _katalog(root)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    profil = BASIS + "?ansicht=verlauf&mitglied=1"
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        db = client.app.state.db

        def testtag(tag, wert, mid=1):
            datum = f"2025-01-{tag:02d}"
            assert client.post(BASIS, data={"datum": datum, **_werte(mid, 4, 4, wert, 8, 8)}).is_success
            return str(db.execute("SELECT id FROM classroom_lernstand5 WHERE mitglied=? AND datum=?",
                                  (mid, datum)).fetchone()[0])

        basis = testtag(1, 1)
        for nummer in range(2):
            html = client.get(URL).text
            form = {"pos": re.findall(r'name="pos" value="([a-f0-9]+)"', html),
                    "vorgang": _vorgang(html), "verlauf": "ja"}
            if nummer == 0:
                form["tageswerte"] = "ja"
                ohne_verlauf = {k: v for k, v in form.items() if k != "verlauf"}
                assert client.post(URL, data=ohne_verlauf).status_code == 409
                assert not db.execute("SELECT id FROM classroom_auftraege").fetchall()
            assert client.post(URL, data=form, follow_redirects=False).status_code == 303
        db.execute("UPDATE classroom_auftraege SET created='2025-01-02T10:00:00+00:00'")
        db.execute("""INSERT INTO classroom_pseudonyme(auftrag_id,pseudonym,quelle,created)
                    VALUES(1,'Igel','gruppe','2025-01-02')""")
        db.execute("""INSERT INTO classroom_runden(pseudonym_id,pos,erstellt,daten)
                      VALUES(1,0,'2025-01-05T12:00:00+00:00','{"bearbeitet":2,"geloest":1,"selbst":0}'),
                          (1,0,'2025-01-05T14:00:00+00:00','{"bearbeitet":8,"geloest":7,"selbst":5}'),
                          (1,0,'2025-01-06T23:00:00+00:00','{"bearbeitet":10,"geloest":2,"selbst":1}')""")
        gleich = testtag(2, 1)
        frueh = testtag(4, 2)
        spaet = testtag(7, 4)
        fremd = testtag(7, 3, 2)
        v1, v2 = [row[0] for row in db.execute("SELECT vorgang FROM classroom_lernstand5_vergabe ORDER BY auftrag")]
        wahl = {"auftrag": "1", "ausgangstest": basis, "nachtest": spaet, "vorgang": v1}
        assert client.post(profil, data=wahl | {"vorgang": v2}).status_code == 400
        assert client.get(profil).text.count("Nachtest vom 04.01.2025 (automatisch)") == 2
        for ungueltig in (basis, gleich, fremd, "999", "abc", [spaet, frueh]):
            assert client.post(profil, data=wahl | {"nachtest": ungueltig}).status_code == 400
        assert client.post(profil, data=wahl | {"ausgangstest": fremd}).status_code == 400
        assert client.post(BASIS, data=wahl).status_code == 400
        html = client.post(profil, data=wahl).text
        assert "Nachtest vom 07.01.2025 (festgelegt)" in html and "Nachtest vom 04.01.2025 (automatisch)" in html
        assert 'data-label="Vor Nachtest geübt">1 von 2' in html and "<strong>+3</strong>" in html
        assert "Übungsergebnisse · 2 Runden vor dem Nachtest" in html
        assert 'data-label="Richtig">8 von 10' in html and "<strong>80,0 %</strong>" in html
        assert 'data-label="Selbstständig">5 von 10' in html
        testtag(3, 0)
        assert "Nachtest vom 07.01.2025 (festgelegt)" in client.get(BASIS).text
        assert client.post(profil, data=wahl | {"auftrag": "2", "nachtest": "offen", "vorgang": v2}).is_success
        assert "Nachtests · 0 von 1" in client.get(BASIS).text
        liste = _liste(client.get(BASIS).text, "nachtests")
        assert "Nachtests offen · 1" in liste and "Test zuordnen" in liste
        assert "#auftrag-2" in liste and "#auftrag-1" not in liste

        db.execute("UPDATE classroom_auftraege SET expires=?", ((date.today()-timedelta(days=1)).isoformat(),))
        assert client.post(profil, data=wahl).status_code == 400
        cleanup_expired(db)
        sql = "SELECT verlauf,nachtest FROM classroom_lernstand5_nachtest ORDER BY verlauf"
        assert db.execute(sql).fetchall() == [(1, None), (2, int(spaet))]
        werte, = db.execute("SELECT werte FROM classroom_lernstand5_tageswerte").fetchone()
        assert sorted(json.loads(werte)) == [[2, "2025-01-05", [2, 10, 8, 5]], [2, "2025-01-07", [1, 10, 2, 1]]]
        assert "<strong>80,0 %</strong>" in client.get(profil).text
        liste = _liste(client.get(BASIS).text, "nachtests")
        assert "vergleich=historie-1#historie-1" in liste and "Test zuordnen" in liste
        assert "Nachtest vom 07.01.2025 (festgelegt)" in client.get(profil).text
        db.execute("DELETE FROM classroom_lernstand5 WHERE id=?", (spaet,))
        assert client.get(profil).text.count("Nachtest offen") == 2
        assert "<strong>50,0 %</strong>" in client.get(profil).text
        alt = {"historie": "2", "ausgangstest": basis, "nachtest": frueh}
        assert client.post(BASIS+"?ansicht=verlauf&mitglied=2", data=alt).status_code == 400
        html = client.post(profil, data=alt).text
        assert 'id="historie-2" open' in html and "Nachtest vom 04.01.2025 (festgelegt)" in html
        assert 'data-label="Vor Nachtest geübt">1 von 2' not in html
        assert "Übungsergebnisse" not in html
        assert "Nachtest vom 03.01.2025 (automatisch)" in client.post(profil, data=alt | {"nachtest":"auto"}).text
        db.execute("DELETE FROM classroom_lernstand5 WHERE id=?", (basis,))
        assert not db.execute(sql).fetchall()
        assert not db.execute("SELECT * FROM classroom_lernstand5_tageswerte").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_gruppenplanung_vergabe_pro_test_und_bereich(classroom, monkeypatch):
    root = classroom / "web"
    _katalog(root)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    url = BASIS + "/foerdergruppen"
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post(GRUPPE, data={"aktion": "hinzufuegen", "kuerzel": "Igel"})
        werte = _werte(1, 1, 4, 1, 8, 8)
        client.post(BASIS, data={"datum": "2025-01-01", **werte})
        db = client.app.state.db

        def gruppe():
            html = client.get(url).text
            sub = html.split('id="subtraktion"')[1].split("</details>")[0]
            assert 'name="ziel" value="1" checked' in sub
            div = html.split('id="division"')[1].split("</details>")[0]
            return div, {"stand": re.search(r'name="stand" value="(\w+)"', div)[1],
                         "vorgang": _vorgang(div), "ziel": "1",
                         "pos": re.search(r'name="pos" value="(\w+)"', div)[1]}

        div, alt = gruppe()
        assert 'name="ziel" value="1" checked' in div
        # Eine parallele persönliche Vergabe macht das offene Gruppenformular ungültig.
        page = client.get(URL).text
        form = {"pos": re.search(r'name="pos" value="(\w+)"', page)[1],
                "vorgang": _vorgang(page), "verlauf": "ja"}
        assert client.post(URL, data=form, follow_redirects=False).status_code == 303
        assert client.post(url, data=alt).status_code == 409
        div, erneut = gruppe()
        assert 'name="ziel" value="1" data-vergeben="ja"' in div and "Auftrag aktiv" in div
        assert db.execute("SELECT COUNT(*) FROM classroom_auftraege").fetchone() == (1,)
        db.execute("UPDATE classroom_auftraege SET expires=?", ((date.today()-timedelta(days=1)).isoformat(),))
        cleanup_expired(db)
        assert client.post(url, data=erneut).status_code == 409
        div, bewusst = gruppe()
        assert "Im Förderverlauf" in div and "Auftrag aktiv" not in div
        assert 'name="ziel" value="1" checked' not in div
        assert client.post(url, data=bewusst, follow_redirects=False).status_code == 303
        assert "Auftrag aktiv · Im Förderverlauf" in gruppe()[0]
        client.post(BASIS, data={"datum": "2025-01-02", **werte})
        div, _ = gruppe()
        assert 'name="ziel" value="1" checked' in div and "ls-assigned" not in div
