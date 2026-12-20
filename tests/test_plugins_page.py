"""Tests für die Marketplace-Seite /classroom/plugins (Admin-Installation, Lehrer-Status).

Netzzugriffe werden über Monkeypatch auf classroom_core.plugins ersetzt; die
DNS-Auflösung in der URL-Prüfung wird über socket.getaddrinfo auf eine öffentliche
Test-IP gefakt (plugin.example.org löst real nicht auf).
"""

from contextlib import contextmanager

import os
import socket

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.config import Settings
from classroom_core import plugins as core

from classroom_frontend.admin import create_owner
from classroom_frontend.classroom_konten import _hash_pass
from classroom_frontend.main import create_app

SECRET_KEYS = ("CODE_PEPPER", "TEACHER_PASSWORD_HASH", "PUBLISH_KEY")
ADMIN_PASSWORT = "Testpasswort-123"
LEHRER_PASSWORT = "Lehrerpasswort-456"
TOKEN = "plugin-token-0123456789abcdef"
MANIFEST_URL = "https://plugin.example.org/.well-known/classroom-plugin.json"


@pytest.fixture
def umgebung(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("OM_", "LTI_")) or key in SECRET_KEYS or key.endswith("_FILE"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OM_PRODUCT", "classroom")
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CODE_PEPPER", "test-pepper")
    monkeypatch.setenv("TEACHER_PASSWORD_HASH", "test-hash")
    monkeypatch.setenv("PUBLISH_KEY", "test-key")
    monkeypatch.setenv("OM_PLUGIN_ALLOW_PRIVATE", "1")  # Loopback für Entwicklungstests
    # DNS faken: Alle Test-Hosts lösen auf eine öffentliche Adresse auf.
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, *a, **kw: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))])
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    return tmp_path


def _manifest():
    return core.Manifest.model_validate({
        "protocol": "classroom.plugin/1",
        "id": "dungeonmaster",
        "name": "Dungeonmaster-Klausur",
        "version": "1.0.0",
        "description": "Klausur als Plugin",
        "api_base": "https://plugin.example.org/plugin/api/v1",
        "join_url": "https://plugin.example.org/",
        "capabilities": ["status", "overview"],
    })


def _status():
    return core.Status.model_validate({
        "protocol": "classroom.plugin/1", "ok": True,
        "name": "Dungeonmaster-Klausur", "version": "1.0.0",
        "cards": {"total": 32, "started": 13, "finished": 5},
    })


@pytest.fixture
def netz(monkeypatch):
    """Ersetzt Manifest-/Status-Abrufe durch Fakes (kein Netz)."""
    monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: _manifest())
    monkeypatch.setattr(core, "status_laden", lambda api_base, token, **kw: _status())


@contextmanager
def _admin_client(umgebung):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with TestClient(create_app(), base_url="https://testserver") as client:
        client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT})
        yield client


def test_anonymous_wird_zum_login_geleitet(umgebung):
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)  # App startet nur mit Admin-Konto
    with TestClient(create_app(), base_url="https://testserver") as client:
        antwort = client.get("/classroom/plugins", follow_redirects=False)
        assert antwort.status_code == 303
        assert "/classroom/login" in antwort.headers["location"]
        assert client.post("/classroom/plugins/installieren",
                           data={"manifest_url": MANIFEST_URL, "token": TOKEN}).status_code == 401


def test_admin_installiert_und_sieht_status(umgebung, netz):
    with _admin_client(umgebung) as client:
        seite = client.get("/classroom/plugins")
        assert seite.status_code == 200
        assert "Plugin-Marketplace" in seite.text
        assert "Noch keine Plugins installiert" in seite.text

        antwort = client.post("/classroom/plugins/installieren",
                              data={"manifest_url": MANIFEST_URL, "token": TOKEN},
                              follow_redirects=False)
        assert antwort.status_code == 303

        seite = client.get("/classroom/plugins")
        assert "Dungeonmaster-Klausur" in seite.text
        assert "erreichbar" in seite.text
        assert "13 gestartet, 5 fertig von 32" in seite.text
        assert "https://plugin.example.org/" in seite.text  # Öffnen-Link
        assert TOKEN not in seite.text  # Token niemals in HTML

        # Entfernen durch den Admin.
        antwort = client.post("/classroom/plugins/entfernen",
                              data={"plugin_id": "dungeonmaster"}, follow_redirects=False)
        assert antwort.status_code == 303
        assert "Noch keine Plugins installiert" in client.get("/classroom/plugins").text


def test_nur_admins_duerfen_installieren(umgebung, netz):
    with _admin_client(umgebung) as client:
        # Zweite Lehrkraft (keine Admin-Rolle) direkt in der DB anlegen.
        db = client.app.state.db
        with db:
            db.execute("INSERT INTO classroom_lehrer(username, passwort_hash, rolle, created)"
                       " VALUES ('lehrkraft', ?, 'lehrer', '2026-01-01')",
                       (_hash_pass(LEHRER_PASSWORT),))
        client.post("/classroom/logout")
        client.post("/classroom/login", data={"username": "lehrkraft", "password": LEHRER_PASSWORT})

        # Die Lehrkraft sieht die Seite, aber ohne Installationsdialog.
        seite = client.get("/classroom/plugins")
        assert seite.status_code == 200
        assert "Plugin installieren" not in seite.text

        antwort = client.post("/classroom/plugins/installieren",
                              data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        assert antwort.status_code == 403
        antwort = client.post("/classroom/plugins/entfernen", data={"plugin_id": "dungeonmaster"})
        assert antwort.status_code == 403


def test_installation_mit_fremder_herkunft_abgelehnt(umgebung, monkeypatch):
    """Ein Manifest, dessen api_base auf einen anderen Host zeigt, wird nicht gespeichert."""
    def falsches_manifest(url, **kw):
        return core.Manifest.model_validate({
            "protocol": "classroom.plugin/1", "id": "dungeonmaster", "name": "DM",
            "version": "1.0.0", "api_base": "https://evil.example.org/api",
            "join_url": "https://plugin.example.org/", "capabilities": ["status"],
        })
    monkeypatch.setattr(core, "manifest_laden", falsches_manifest)
    with _admin_client(umgebung) as client:
        antwort = client.post("/classroom/plugins/installieren",
                              data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        assert antwort.status_code == 200  # Seite mit Fehlermeldung
        assert "dieselbe Herkunft" in antwort.text
        assert "Noch keine Plugins installiert" in antwort.text


def test_verzeichnis_feed(umgebung, monkeypatch):
    monkeypatch.setenv("OM_PLUGIN_DIRECTORY_URL", "https://directory.example.org/plugins.json")
    monkeypatch.setattr(core, "hole_json", lambda url, **kw: {
        "plugins": [{"name": "Dungeonmaster", "description": "Klausur-Spiele",
                     "manifest_url": MANIFEST_URL}]})
    monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: _manifest())
    monkeypatch.setattr(core, "status_laden", lambda api_base, token, **kw: _status())
    with _admin_client(umgebung) as client:
        seite = client.get("/classroom/plugins")
        assert "Verzeichnis" in seite.text
        assert "Dungeonmaster" in seite.text
        assert "Klausur-Spiele" in seite.text


def _launch_manifest():
    daten = {
        "protocol": "classroom.plugin/1",
        "id": "dungeonmaster",
        "name": "Dungeonmaster-Klausur",
        "version": "1.0.0",
        "description": "Klausur als Plugin",
        "api_base": "https://plugin.example.org/plugin/api/v1",
        "join_url": "https://plugin.example.org/",
        "capabilities": ["status", "launch"],
    }
    return core.Manifest.model_validate(daten)


def test_start_button_und_launch(umgebung, monkeypatch):
    monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: _launch_manifest())
    monkeypatch.setattr(core, "status_laden", lambda api_base, token, **kw: _status())
    launches = []

    def fake_launch(api_base, token, user, **kw):
        launches.append({"api_base": api_base, "token": token, "user": user})
        return core.Launch(protocol="classroom.plugin/1",
                           launch_url="https://plugin.example.org/plugin/launch?ticket=abc",
                           expires_in=300)
    monkeypatch.setattr(core, "launch_anfordern", fake_launch)

    with _admin_client(umgebung) as client:
        client.post("/classroom/plugins/installieren",
                    data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        seite = client.get("/classroom/plugins")
        assert "Starten" in seite.text
        assert '/classroom/plugins/dungeonmaster/start' in seite.text

        # Launch leitet auf den vom Plugin geminteten Link um (303).
        antwort = client.post("/classroom/plugins/dungeonmaster/start", follow_redirects=False)
        assert antwort.status_code == 303
        assert antwort.headers["location"] == \
            "https://plugin.example.org/plugin/launch?ticket=abc"
        assert launches[0]["user"] == "admin"
        assert launches[0]["token"] == TOKEN  # serverseitig entschlüsselt verwendet
        assert TOKEN not in antwort.headers["location"]


def test_start_ohne_launch_capability_abgelehnt(umgebung, netz):
    with _admin_client(umgebung) as client:
        client.post("/classroom/plugins/installieren",
                    data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        seite = client.get("/classroom/plugins")
        assert "Starten" not in seite.text  # capabilities ohne launch
        antwort = client.post("/classroom/plugins/dungeonmaster/start")
        assert "unterstützt keinen Launch" in antwort.text


def test_start_anonymous_abgelehnt(umgebung):
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)
    with TestClient(create_app(), base_url="https://testserver") as client:
        antwort = client.post("/classroom/plugins/dungeonmaster/start", follow_redirects=False)
        assert antwort.status_code == 401
