"""Security-Regressionstests für die Audit-Fixes (2026-12-14)."""

import os

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.config import Settings

from classroom_frontend.admin import create_owner
from classroom_frontend.classroom_auftraege import _csv_zelle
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
    monkeypatch.setenv("OM_BASE_URL", "https://classroom.example.org")
    monkeypatch.setenv("CODE_PEPPER", "test-pepper")
    monkeypatch.setenv("TEACHER_PASSWORD_HASH", "test-hash")
    monkeypatch.setenv("PUBLISH_KEY", "test-key")
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)
    return tmp_path


def test_beitritt_rate_limit(classroom):
    with TestClient(create_app()) as client:
        codes = [client.post("/api/classroom/beitreten", json={"code": "AAAAAA", "pseudonym": "kind-1"})
                 for _ in range(6)]
        # FREI=4: die ersten 5 Versuche 404, ab dem 6. greift die Bremse (429)
        assert [r.status_code for r in codes] == [404, 404, 404, 404, 404, 429]
        assert codes[-1].json()["detail"] == "Zu viele Versuche. Warte ein paar Minuten und versuche es dann noch einmal."
        # unbekannter Code und abgelaufener Code liefern dieselbe Antwort (kein Oracle)
        assert codes[0].json()["detail"] == "Diesen Code gibt es nicht oder er ist abgelaufen. Prüfe die Eingabe oder frag deine Lehrkraft."


def test_csrf_origin_und_logout_post(classroom):
    with TestClient(create_app()) as client:
        response = client.post("/classroom/login",
                               data={"username": "admin", "password": "falsch"},
                               headers={"Origin": "https://evil.example"})
        assert response.status_code == 403
        response = client.post("/classroom/login",
                               data={"username": "admin", "password": "falsch"},
                               headers={"Origin": "https://classroom.example.org"})
        assert response.status_code == 401
        assert client.get("/classroom/logout").status_code in (404, 405)  # kein Logout per GET
        assert client.post("/classroom/logout", follow_redirects=False).status_code == 303


def test_html_seiten_tragen_security_header(classroom):
    with TestClient(create_app()) as client:
        response = client.get("/classroom/login")
        assert response.status_code == 200
        assert response.headers["content-security-policy"].startswith("default-src 'self'")
        assert response.headers["x-content-type-options"] == "nosniff"
        response = client.get("/classroom")
        assert response.headers["content-security-policy"].startswith("default-src 'self'")


def test_login_bremse_wird_nach_erfolg_zurueckgesetzt(classroom, monkeypatch):
    monkeypatch.setenv("OM_TRUST_PROXY", "1")
    with TestClient(create_app()) as client:
        # X-Real-IP wird mit OM_TRUST_PROXY=1 als Rate-Limit-Schlüssel vertraut
        for _ in range(3):
            assert client.post("/classroom/login", data={"username": "admin", "password": "falsch"},
                               headers={"X-Real-IP": "9.9.9.9"}).status_code == 401
        # anderer Client (andere IP) ist nicht betroffen
        assert client.post("/classroom/login", data={"username": "admin", "password": "falsch"},
                           headers={"X-Real-IP": "8.8.8.8"}).status_code == 401
        # erfolgreicher Login setzt die Bremse für diese IP zurück
        assert client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT},
                           headers={"X-Real-IP": "9.9.9.9"}, follow_redirects=False).status_code == 303
        # danach zählen Fehlversuche wieder von vorn: 5× 401, erst die 6. Anfrage ist 429
        # (ohne Reset wäre schon die 3. nach dem Erfolg eine 429)
        for _ in range(5):
            assert client.post("/classroom/login", data={"username": "admin", "password": "falsch"},
                               headers={"X-Real-IP": "9.9.9.9"}).status_code == 401
        assert client.post("/classroom/login", data={"username": "admin", "password": "falsch"},
                           headers={"X-Real-IP": "9.9.9.9"}).status_code == 429


def test_csv_zelle_formelinjection():
    assert _csv_zelle("=cmd|'/c calc'!A0") == "'=cmd|'/c calc'!A0"
    assert _csv_zelle("+1") == "'+1"
    assert _csv_zelle("-2") == "'-2"
    assert _csv_zelle("@x") == "'@x"
    assert _csv_zelle("normal") == "normal"
    assert _csv_zelle(5) == "5"
