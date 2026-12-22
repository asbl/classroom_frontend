"""Phase 4: Player-Vertrag Ende-zu-Ende im Classroom-Host (Attempt -> Events -> Lehrkraft-API)."""

import os

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.classroom_basis import create_auftrag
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
    webroot = tmp_path / "webroot"
    (webroot / "klasse-05" / "apps").mkdir(parents=True)
    (webroot / "klasse-05" / "apps" / "a1_test.html").write_bytes(b"<html>app</html>")
    monkeypatch.setenv("OM_WEBROOT", str(webroot))
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    return tmp_path


@pytest.mark.parametrize("url", ["apps/a1_test.html", "/klasse-05/apps/a1_test.html?modus=test&set=s1"])
def test_player_flow_komplett(classroom, url):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with TestClient(create_app(), base_url="https://testserver") as client:
        db = client.app.state.db
        auftrag, code = create_auftrag(
            db, settings, lehrer_id=1, titel="Woche 1", modus="code",
            positionen=[{"klasse": "klasse-05", "stunde": "s1", "set": "s1",
                         "url": url, "titel": "Test-App"}],
            expires="2099-12-31")
        # fremder Auftrag (lehrer_id=2) -> für admin nicht sichtbar
        db.execute("INSERT INTO classroom_lehrer(username, passwort_hash, created) VALUES ('zwei', 'x', '2026-01-01')")
        db.commit()
        fremd, _ = create_auftrag(db, settings, lehrer_id=2, titel="Fremd", modus="code",
                                  positionen=[{"klasse": "klasse-05", "url": "apps/a1_test.html",
                                               "titel": "X"}], expires="2099-12-31")

        # Schüler: Beitritt, Versuch, Legacy-Event
        ticket = client.post("/api/classroom/beitreten", json={"code": code, "pseudonym": "Fuchs"}).json()["token"]
        auth = {"Authorization": "Bearer " + ticket}
        href = "/klasse-05/apps/a1_test.html" + ("?modus=test" if "?" in url else "")
        launch = client.post("/api/player/attempts", headers=auth, json={"pos": 0, "href": href}).json()
        antwort = client.post("/api/player/legacy", headers=auth, json={
            "attempt_id": launch["attempt_id"],
            "messages": [dict(type="ggs-lernapp-result", version=1, app="a1", mode="blitz", level=1,
                              correct=7, total=8, withHelp=1, errors={}, durationMs=5000)]}).json()
        assert antwort["accepted"] == 2

        # Lehrkraft-Login und Player-API
        client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT})
        res = client.get(f"/classroom/api/player/{auftrag['id']}")
        assert res.status_code == 200
        data = res.json()
        assert data["titel"] == "Woche 1" and data["positionen"][0]["titel"] == "Test-App"
        item, = data["items"]
        assert item["pseudonym"] == "Fuchs" and item["pos"] == 0
        assert item["latest"]["scored"] == {"type": "scored", "earned": 7, "maximum": 8}
        assert item["latest"]["completed"] == {"type": "completed", "passed": None}
        # fremder Auftrag und fehlende Anmeldung
        assert client.get(f"/classroom/api/player/{fremd['id']}").status_code == 404
        with TestClient(create_app(), base_url="https://testserver") as client2:
            assert client2.get(f"/classroom/api/player/{auftrag['id']}",
                               follow_redirects=False).status_code in (303, 401)


def test_player_events_auf_detailseite(classroom):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with TestClient(create_app(), base_url="https://testserver") as client:
        db = client.app.state.db
        auftrag, code = create_auftrag(
            db, settings, lehrer_id=1, titel="Woche 2", modus="code",
            positionen=[{"klasse": "klasse-05", "stunde": "s1", "set": "s1",
                         "url": "apps/a1_test.html", "titel": "Test-App"}],
            expires="2099-12-31")
        ticket = client.post("/api/classroom/beitreten", json={"code": code, "pseudonym": "Hase"}).json()["token"]
        auth = {"Authorization": "Bearer " + ticket}
        launch = client.post("/api/player/attempts", headers=auth,
                             json={"pos": 0, "href": "/klasse-05/apps/a1_test.html"}).json()
        client.post("/api/player/legacy", headers=auth, json={
            "attempt_id": launch["attempt_id"],
            "messages": [dict(type="ggs-lernapp-result", version=1, app="a1", mode="blitz", level=1,
                              correct=5, total=8, withHelp=3, errors={}, durationMs=9000)]})
        client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT})
        seite = client.get(f"/classroom/auftraege/{auftrag['id']}")
        assert seite.status_code == 200
        assert "Player-Events" in seite.text
        assert "Hase" in seite.text and "Test-App" in seite.text
        assert "5/8 Punkte" in seite.text and "abgeschlossen" in seite.text
