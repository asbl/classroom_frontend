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
