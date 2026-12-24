"""Angemeldet erscheint kein Anmeldeformular; „Plugins“ steht nur angemeldet im Menü."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from classroom_frontend import bereichskonten
from classroom_frontend.main import create_app

from test_security import ADMIN_PASSWORT, classroom  # noqa: F401  (Fixture)

BASIS = "https://classroom.example.org"
FORMULAR = 'name="password"'


def test_ausgeloggt_formular_ohne_plugins_im_menue(classroom):
    with TestClient(create_app(), base_url=BASIS) as client:
        for pfad in ("/classroom", "/classroom/login"):
            seite = client.get(pfad).text
            assert "/classroom/plugins" not in seite
        assert FORMULAR in seite


def test_angemeldete_lehrkraft_wird_weitergeleitet(classroom):
    with TestClient(create_app(), base_url=BASIS) as client:
        client.post("/classroom/login", headers={"Origin": BASIS},
                    data={"username": "admin", "password": ADMIN_PASSWORT})
        antwort = client.get("/classroom/login", follow_redirects=False)
        assert (antwort.status_code, antwort.headers["location"]) == (303, "/classroom")
        assert "/classroom/plugins" in client.get("/classroom").text


def test_angemeldetes_bereichskonto(classroom, monkeypatch):
    with TestClient(create_app(), base_url=BASIS) as client:
        monkeypatch.setitem(bereichskonten.BEREICHE, "test", ("Test", "/classroom?bereich=test"))
        db = client.app.state.db
        with db:
            ident = db.execute("INSERT INTO classroom_bereichskonten(username,passwort_hash,created)"
                               " VALUES('bereich','x','2026-01-01')").lastrowid
            db.execute("INSERT INTO classroom_bereichsrechte(konto,recht) VALUES(?,'test')", (ident,))
        antwort = client.get("/classroom/login")
        assert FORMULAR in antwort.text
        cookies = SimpleNamespace(set_cookie=lambda name, wert, **_: client.cookies.set(name, wert))
        bereichskonten.sitzung_setzen(cookies, db, ident)
        for ziel in ("", "?ziel=test", "?ziel=unbekannt"):
            antwort = client.get("/classroom/login" + ziel, follow_redirects=False)
            assert (antwort.status_code, antwort.headers["location"]) == (303, "/classroom?bereich=test")
        seite = client.get("/classroom").text
        assert "Abmelden" in seite
        assert "Lehrkraft-Login" not in seite and "/classroom/plugins" not in seite
