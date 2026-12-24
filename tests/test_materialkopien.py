"""Eigene Kopien von Präsentationen: anlegen, bearbeiten, speichern, nur für die eigene Lehrkraft."""

import json

from fastapi.testclient import TestClient

from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release
from classroom_core.catalog.schema_v1 import betrachter_summe
from classroom_core.config import Settings
from classroom_frontend.classroom_konten import _hash_pass
from classroom_frontend.main import create_app
from classroom_frontend.release_seiten import betrachter_sichern

from test_ansichten import ADMIN_PASSWORT, _login, _publish, classroom  # noqa: F401  Fixture

DECK = "folien/x/tafel.excalidraw"
ORIGIN = {"Origin": "https://classroom.example.org"}


def _szene(*ids):
    return json.dumps({"type": "excalidraw", "elements": [{"id": i} for i in ids]}).encode()


def _klasse(tmp_path, settings):
    ordner = tmp_path / "paket" / "viewer/excalideck"
    ordner.mkdir(parents=True)
    (ordner / "index.html").write_text("<p>Betrachter</p>")
    (ordner / "app.js").write_text("app();")
    summe = betrachter_summe(tmp_path / "paket")
    manifest = {"schema": 1, "klasse": "klasse-05", "stunden": [{"id": "s1", "datum": "2026-12-01", "material": [
        {"name": "tafel.qmd", "titel": "Tafel", "kind": "presentation", "deck": DECK,
         "url": f"viewer/excalideck/index.html?deck=../../{DECK}", "hashes": {"viewer": summe}}]}]}
    _publish(tmp_path, settings, normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05")),
             {f"klasse-05/{DECK}": _szene("vorlage")})
    betrachter_sichern(tmp_path / "paket", settings.data_dir)


def test_kopie_bearbeiten_und_speichern(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    _klasse(classroom, settings)
    with TestClient(create_app(), base_url="https://classroom.example.org", headers=ORIGIN) as client:
        assert client.get("/classroom/kopien", follow_redirects=False).headers["location"] == "/classroom/login"
        with client.app.state.db as db:
            db.execute("INSERT INTO classroom_lehrer(username, passwort_hash, rolle, created)"
                       " VALUES ('zweite', ?, 'lehrkraft', '2026-12-01')", (_hash_pass(ADMIN_PASSWORT),))
        _login(client)
        assert "Kopie anlegen" in client.get("/classroom/kopien").text
        antwort = client.post("/classroom/kopien", data={"klasse": "klasse-05", "deck": "../x"})
        assert antwort.status_code == 400
        assert client.post("/classroom/kopien", data={"klasse": "klasse-05", "deck": DECK},
                           follow_redirects=False).status_code == 303
        kid = client.app.state.db.execute("SELECT id FROM classroom_materialkopien").fetchone()[0]
        datei = f"/classroom/kopien/{kid}/datei"
        assert client.get(datei).content == _szene("vorlage")

        ziel = client.get(f"/classroom/kopien/{kid}/oeffnen", follow_redirects=False).headers["location"]
        assert ziel.endswith("/viewer/excalideck/index.html?deck=../../kopie.excalidraw&save=../../speichern&entwurf=1")
        basis = ziel.split("viewer/")[0]
        assert client.get(ziel).text == "<p>Betrachter</p>"
        # Unter dem Ticket liegt nur die Kopie, nicht das Release.
        assert client.get(basis + DECK).status_code == 404
        assert client.post(basis + "speichern", content=_szene("neu")).status_code == 200
        assert client.get(basis + "kopie.excalidraw").content == _szene("neu")
        assert client.post(basis + "speichern", content=b"{}").status_code == 400
        assert client.post(basis + "speichern", content=_szene("x"),
                           headers={"Origin": "https://fremd.example"}).status_code == 403
        monkeypatch.setattr("classroom_frontend.materialkopien.MAX_DECK", 10)
        assert client.post(basis + "speichern", content=_szene("gross")).status_code == 413
        monkeypatch.setattr("classroom_frontend.materialkopien.MAX_DECK", 1000)
        assert client.get(datei).content == _szene("neu")

        assert client.post(datei, files={"datei": ("a.excalidraw", _szene("hoch"))},
                           follow_redirects=False).status_code == 303
        assert client.get(datei).content == _szene("hoch")

        # Eine andere Lehrkraft sieht und ändert die Kopie nicht.
        client.cookies.clear()
        client.post("/classroom/login", data={"username": "zweite", "password": ADMIN_PASSWORT})
        assert "Noch keine eigene Fassung" in client.get("/classroom/kopien").text
        assert client.get(datei).status_code == 404
        assert client.get(f"/classroom/kopien/{kid}/oeffnen").status_code == 404
        assert client.post(datei, files={"datei": ("a.excalidraw", _szene("fremd"))}).status_code == 404
        client.post(f"/classroom/kopien/{kid}/loeschen")
        assert client.get(basis + "kopie.excalidraw").content == _szene("hoch")

        client.app.state.db.execute("UPDATE classroom_lehrer SET aktiv=0 WHERE username='admin'")
        client.app.state.db.commit()
        assert client.post(basis + "speichern", content=_szene("spaet")).status_code == 404
