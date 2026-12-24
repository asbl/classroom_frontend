"""Ein Bereichskonto öffnet nur seinen Bereich."""

import pytest
from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from test_ansichten import classroom, _login
from material_beispiel import blatt

ORIGIN = {"origin": "https://testserver"}
DATEN = {"username": "lernstand", "password": "gemeinsam-123"}
GESPERRT = ("/classroom/lehrer", "/classroom/gruppen", "/classroom/konto", "/classroom/plugins",
            "/classroom/2fa/einrichten")


@pytest.fixture
def clients(classroom, tmp_path, monkeypatch):
    build = tmp_path / "build"
    build.mkdir()
    (build / "index.html").write_text("<html><body><div id='app'></div></body></html>")
    blatt(tmp_path / "material" / "division" / "Stufe1" / "blatt.pdf")
    monkeypatch.setenv("OM_LERNSTAND_APP", str(build))
    monkeypatch.setenv("OM_LERNSTAND_MATERIAL", str(tmp_path / "material"))
    monkeypatch.setenv("OM_BASE_URL", "https://testserver")
    with TestClient(create_app(), base_url="https://testserver", headers=ORIGIN) as admin:
        _login(admin)
        yield admin, TestClient(admin.app, base_url="https://testserver", headers=ORIGIN)


def _anlegen(admin, **daten):
    return admin.post("/classroom/lehrer/bereichskonten", data=DATEN | {"recht": "lernstand"} | daten,
                      follow_redirects=False)


def test_bereichskonto_nur_lernstand(clients):
    admin, gast = clients
    assert _anlegen(admin).status_code == 303
    assert "lernstand" in admin.get("/classroom/lehrer").text

    anonym = gast.get("/classroom/lernstand/", follow_redirects=False)
    assert anonym.headers["location"] == "/classroom/login?ziel=lernstand"
    assert 'name="ziel" value="lernstand"' in gast.get(anonym.headers["location"]).text

    antwort = gast.post("/classroom/login", data=DATEN, follow_redirects=False)
    assert antwort.headers["location"] == "/classroom/lernstand/"
    seite = gast.get("/classroom/lernstand/")
    assert "Abmelden" in seite.text and "Lerngruppe" not in seite.text
    assert gast.get("/classroom/lernstand/foerdermaterial-komplett.zip").status_code == 200

    # keine Lehrkraftrechte
    assert gast.get("/api/zugang/lehrkraft").status_code == 401
    for pfad in GESPERRT:
        antwort = gast.get(pfad, follow_redirects=False)
        assert antwort.status_code in (303, 401, 403, 404), pfad
        assert antwort.status_code != 303 or antwort.headers["location"].startswith("/classroom/login"), pfad
    assert gast.post("/classroom/lehrer/bereichskonten", data=DATEN | {"recht": "lernstand"}).status_code == 401

    gast.post("/classroom/logout", follow_redirects=False)
    assert gast.get("/classroom/lernstand/", follow_redirects=False).status_code == 303


def test_passwortwechsel_entfernen_und_namen(clients):
    admin, gast = clients
    _anlegen(admin)
    gast.post("/classroom/login", data=DATEN)
    assert _anlegen(admin, password="neues-passwort").status_code == 303
    assert gast.get("/classroom/lernstand/", follow_redirects=False).status_code == 303
    assert gast.post("/classroom/login", data=DATEN).status_code == 401
    gast.post("/classroom/login", data=DATEN | {"password": "neues-passwort"})
    assert gast.get("/classroom/lernstand/").status_code == 200

    ident = admin.app.state.db.execute("SELECT id FROM classroom_bereichskonten").fetchone()[0]
    admin.post(f"/classroom/lehrer/bereichskonten/{ident}/loeschen")
    assert gast.get("/classroom/lernstand/", follow_redirects=False).status_code == 303

    assert _anlegen(admin, username="admin").status_code == 400
    assert _anlegen(admin, password="kurz").status_code == 400
    assert _anlegen(admin, recht="alles").status_code == 400
    _anlegen(admin)
    assert admin.post("/classroom/lehrer/einladen", data={"username": "lernstand"}).status_code == 400


def test_lehrkraft_kommt_zum_ziel(clients):
    _, gast = clients
    antwort = gast.post("/classroom/login", follow_redirects=False,
                        data={"username": "admin", "password": "Testpasswort-123", "ziel": "lernstand"})
    assert antwort.headers["location"] == "/classroom/lernstand/"
