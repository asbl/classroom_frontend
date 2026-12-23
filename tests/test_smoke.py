"""Smoke-Tests für eine frisch installierte Kopie der Anwendung.

Ablauf wie in der README: Secrets in die Umgebung, Classroom-Instanz
provisionieren, erstes Admin-Konto lokal anlegen, App starten.
"""

import os

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.config import Settings

from classroom_frontend.admin import create_owner
from classroom_frontend.main import create_app

SECRET_KEYS = ("CODE_PEPPER", "TEACHER_PASSWORD_HASH", "PUBLISH_KEY")
ADMIN_PASSWORT = "Testpasswort-123"


@pytest.fixture
def classroom(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("OM_", "LTI_")) or key in SECRET_KEYS or key.endswith("_FILE"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OM_PRODUCT", "classroom")
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CODE_PEPPER", "test-pepper")
    monkeypatch.setenv("TEACHER_PASSWORD_HASH", "test-hash")
    monkeypatch.setenv("PUBLISH_KEY", "test-key")
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    return tmp_path


def test_erstes_admin_konto(classroom):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with pytest.raises(RuntimeError, match="Bereits eingerichtet"):
        create_owner(settings, "zweites", ADMIN_PASSWORT)


def test_runden_und_feedback(classroom, monkeypatch):
    from classroom_core.classroom_basis import create_auftrag, delete_auftrag
    monkeypatch.setenv('TEACHER_API_TOKEN', 'statistik-test')
    settings = Settings.from_env()
    create_owner(settings, 'admin', ADMIN_PASSWORT)
    with TestClient(create_app(), base_url='https://testserver') as client:
        db = client.app.state.db
        auftrag, code = create_auftrag(db, settings, lehrer_id=1, titel='Privat', modus='code',
            positionen=[{'klasse': 'klasse-05', 'stunde': 'std-1', 'set': 's1', 'url': 'a.html',
                         'titel': 'Lokaler Titel'}], expires='2099-12-31')
        ticket = client.post('/api/classroom/beitreten', json={'code': code, 'pseudonym': 'Testfuchs'}).json()['token']
        auth = {'Authorization': 'Bearer ' + ticket}
        def melden(**daten):
            return client.put('/api/classroom/fortschritt', headers=auth,
                              json={'pos': 0, 'status': 'erledigt', **daten}).status_code
        for runde in ['eins', 'eins', 'zwei', 'drei']:
            assert melden(runde=runde, zaehler={'bearbeitet': 3, 'geloest': 2, 'selbst': 1, 'falsch': 1},
                          ms=3000, fehler={'TEST': 1}) == 200
        assert melden(feedback={'wert': 'hilfreich'}) == 200
        assert melden(feedback={'wert': 'nicht-hilfreich', 'text': '<b>Privat</b>'}) == 200
        assert melden(feedback={'wert': 'hilfreich', 'text': 'x' * 281}) == 400
        assert melden(status='in_arbeit') == 200
        url = '/lehrkraft/api/statistik'
        assert client.get(url, headers=auth).status_code == 401
        antwort = client.get(url, headers={'Authorization': 'Bearer statistik-test'})
        assert antwort.status_code == 200
        assert all(wort not in antwort.text for wort in ['Privat', 'Lokaler Titel', 'Testfuchs', 'kommentar'])
        gruppe, = antwort.json()['pro_set']
        assert (gruppe['n'], gruppe['ok0'], gruppe['okHint'], gruppe['wrong']) == (9, 3, 3, 3)
        assert gruppe['median_ms'] == 1000 and gruppe['erledigt'] == 0
        assert sum(sum(tag.values()) for tag in gruppe['pro_tag'].values()) == 9
        assert gruppe['feedback'] == {'gesamt': 1, 'hilfreich': 0, 'nicht_hilfreich': 1, 'negativquote': None}
        client.post('/classroom/login', data={'username': 'admin', 'password': ADMIN_PASSWORT})
        seite = client.get(f"/classroom/auftraege/{auftrag['id']}")
        assert '&lt;b&gt;Privat&lt;/b&gt;' in seite.text
        assert '3/9 · 33% → 33%' in seite.text
        delete_auftrag(db, auftrag['id'])
        for tabelle in ('classroom_runden', 'classroom_feedback'):
            assert not db.execute(f'SELECT 1 FROM {tabelle}').fetchone()


def test_app_startet(classroom):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with TestClient(create_app()) as client:
        assert client.get("/api/health").json() == {"status": "ok", "product": "classroom"}
        response = client.get("/", follow_redirects=False)
        assert response.status_code in (302, 303, 307)
        assert response.headers["location"] == "/classroom.html"
        assert client.get("/classroom.html").status_code == 200
        assert client.get("/klasse-katalog/katalog.json").status_code == 200
        assert client.get("/classroom").status_code == 200
        assert client.get("/classroom/login").status_code == 200
        assert client.post("/classroom/login", data={"username": "admin", "password": "falsch"}
                           ).status_code == 401
        response = client.post("/classroom/login", follow_redirects=False,
                               data={"username": "admin", "password": ADMIN_PASSWORT})
        assert response.status_code == 303
        assert response.headers["location"] == "/classroom"


def test_unterricht_beamer_und_kopie(classroom, monkeypatch):
    import html
    import json
    import re

    monkeypatch.setenv("OM_BASE_URL", "https://testserver")
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)
    with TestClient(create_app(), base_url="https://testserver") as client:
        client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT})
        auswahl = "app|addition.html|bis20|1"
        form = {"titel": "Plus & Minus", "gruppe": "6a", "pos": auswahl}
        beamer = client.post("/classroom/auftraege", data=form)
        assert beamer.status_code == 200 and "QR-Code" in beamer.text
        assert "[6a] Plus &amp; Minus" in beamer.text
        code = re.search(r"<code>([A-Z0-9]+)</code>", beamer.text)[1]
        pfad = re.search(r'(/classroom/auftraege/\d+)/matrix', beamer.text)[1]
        for i in range(3):
            beitritt = {"code": code, "pseudonym": f"Tisch {i}"}
            token = client.post("/api/classroom/beitreten", json=beitritt).json()["token"]
            res = client.put("/api/classroom/fortschritt", headers={"Authorization": "Bearer " + token},
                             json={"status": "erledigt", "pos": 0, "ms": (i+1)*30000, "runde": "eins",
                                   "zaehler": {"bearbeitet": 3, "geloest": 2, "selbst": 1, "falsch": 1}})
            assert res.status_code == 200
        assert client.post("/api/classroom/beitreten", json=beitritt).json()["fortschritt"][0]["status"] == "erledigt"
        assert client.get(pfad + "/matrix.json?anzahl=1").json() == {"anzahl": 3}
        matrix = client.get(pfad + "/matrix.json").json()
        assert "3</strong>Fertig" in matrix["zahlen"]
        detail = client.get(pfad).text
        assert detail.index('id="live"') < detail.index('id="auswertung"') < detail.index('id="verwaltung"')
        assert detail.count('<input required type="checkbox">') == 2
        assert 'Ohne Hilfe 33%' in detail
        kopie = client.get("/classroom?neu=1&kopie=" + pfad.split("/")[-1]).text
        daten = json.loads(html.unescape(re.search(r"data-katalog='([^']+)'", kopie)[1]))
        assert daten["kopie"]["gruppe"] == "6a"
        assert daten["kopie"]["liste"][0]["wert"] == auswahl
        assert daten["dauer"] == {auswahl: 60}
        assert "Tisch 2" not in kopie
        moodle = client.post("/classroom/auftraege", data={**form, "modus": "lti"}).text
        assert "QR-Code" not in moodle and "classroom=" in moodle
        client.post("/classroom/logout")
        assert client.get(pfad + "/matrix.json?anzahl=1", follow_redirects=False).status_code == 303


def test_lernstand_nur_fuer_angemeldete_lehrkraefte(classroom, monkeypatch):
    root = classroom / "lernstand"
    root.mkdir()
    (root / "index.html").write_text('<body><div id="app"></div></body>')
    files = ("catalog.json", "assets/index-Test.js", "assets/index-Test.css",
             "assets/worker-Test.js", "assets/DejaVuSans-test.ttf",
             "materials/material-123b6713afeba703b763cff1.pdf",
             "beispielbrief.pdf", "foerdermaterial-komplett.zip", "favicon.svg")
    for name in files + ("temp/klasse.xlsx", "assets/index.js.map", "secret.pdf"):
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(name)
    (root / "assets/leak.js").symlink_to(root / "temp/klasse.xlsx")
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)
    url = "/classroom/lernstand/"
    with TestClient(create_app(), base_url="https://testserver", follow_redirects=False) as client:
        assert client.get(url).status_code == 404
        monkeypatch.setenv("OM_LERNSTAND_DIR", str(root))
        assert url not in client.get("/classroom").text
        for name in ("", *files):
            response = client.get(url + name)
            assert response.status_code == 303
            assert response.headers["location"] == "/classroom/login"
        client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT})
        assert url in client.get("/classroom").text
        page = client.get(url)
        assert page.status_code == 200
        assert 'href="/classroom"' in page.text and 'id="app"' in page.text
        assert 'href="/classroom/gruppen" target="_blank" rel="noopener"' in page.text
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        for name in files:
            response = client.get(url + name)
            assert response.text == name
            assert "no-store" in response.headers["cache-control"]
        for name in ("assets/leak.js", "assets/index.js.map", "temp/klasse.xlsx",
                     "secret.pdf", "assets/missing.js", "%2e%2e/secret.pdf"):
            assert client.get(url + name).status_code == 404
        client.app.state.db.execute("UPDATE classroom_lehrer SET aktiv=0")
        assert client.get(url + "foerdermaterial-komplett.zip").status_code == 303
        (root / "catalog.json").unlink()
        assert client.get(url).status_code == 404
