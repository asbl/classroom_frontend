"""Tests für die Marketplace-Seite /classroom/plugins (Admin-Installation, Lehrer-Status).

Netzzugriffe werden über Monkeypatch auf classroom_core.plugins ersetzt; die
DNS-Auflösung in der URL-Prüfung wird über socket.getaddrinfo auf eine öffentliche
Test-IP gefakt (plugin.example.org löst real nicht auf).
"""

from contextlib import contextmanager

import http.client
import multiprocessing
import os
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.config import Settings
from classroom_core import plugins as core
from dungeonmaster_classroom.adapter import Kartenuebersicht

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
    # Beispieldomains simulieren, lokale Testdienste real auflösen.
    original = socket.getaddrinfo

    def aufloesen(host, port, *args, **kwargs):
        if host.endswith(".example.org"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return original(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", aufloesen)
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


def _als_lehrkraft_anmelden(client):
    db = client.app.state.db
    with db:
        db.execute("INSERT INTO classroom_lehrer(username, passwort_hash, rolle, created)"
                   " VALUES ('lehrkraft', ?, 'lehrer', '2026-01-01')",
                   (_hash_pass(LEHRER_PASSWORT),))
    client.post("/classroom/logout")
    client.post("/classroom/login", data={"username": "lehrkraft", "password": LEHRER_PASSWORT})


def _dienst(ordner, art, daten, kanal):
    """Eigener Prozess je Dienst, da beide ein Modul namens plugin importieren."""
    from http.server import ThreadingHTTPServer

    sys.path.insert(0, str(ordner))
    with ThreadingHTTPServer(("127.0.0.1", 0), None) as httpd:
        basis = f"http://127.0.0.1:{httpd.server_port}"
        if art == "dungeon":
            from app import baue_handler
            from kampagne import Kampagne, neue_codes

            spiel = Kampagne(daten / "test.json", neue_codes(4, 123), [], "test")
            httpd.RequestHandlerClass = baue_handler(
                spiel, "", plugin_token=TOKEN, plugin_basis_url=basis)
        else:
            for key in list(os.environ):
                if key.startswith("FERN_"):
                    del os.environ[key]
            os.environ.update(FERN_PLUGIN_TOKEN=TOKEN, FERN_PLUGIN_BASE_URL=basis,
                              FERN_REQUIRE_OWNER="1", FERN_COOKIE_SECURE="1")
            from server import Handler
            httpd.RequestHandlerClass = Handler
        kanal.send(basis)
        httpd.serve_forever()


@contextmanager
def _lokal(art, ordner, daten):
    ctx = multiprocessing.get_context("spawn")
    empfang, sender = ctx.Pipe(duplex=False)
    with empfang, sender:
        prozess = ctx.Process(target=_dienst, args=(Path(ordner).resolve(), art, daten, sender))
        prozess.start()
        try:
            sender.close()
            assert empfang.poll(10), f"{art} startet nicht"
            yield empfang.recv()
        finally:
            prozess.terminate()
            prozess.join()
            prozess.close()


@pytest.mark.skipif(not (os.getenv("DUNGEONMASTER_DIR") and os.getenv("LIVESPIELE_DIR")),
                    reason="Lokale Referenzdienste nicht konfiguriert")
def test_beide_referenzdienste(umgebung):
    with (_lokal("dungeon", os.environ["DUNGEONMASTER_DIR"], umgebung) as dungeon,
          _lokal("spiele", os.environ["LIVESPIELE_DIR"], umgebung) as spiele,
          _admin_client(umgebung) as client):
        for basis in (dungeon, spiele):
            manifest = basis + "/.well-known/classroom-plugin.json"
            antwort = client.post("/classroom/plugins/installieren",
                                  data={"manifest_url": manifest, "token": TOKEN},
                                  follow_redirects=False)
            assert antwort.status_code == 303
        _als_lehrkraft_anmelden(client)
        seite = client.get("/classroom/plugins").text
        assert "Dienst verbinden" not in seite
        assert "<b>4</b> <span class='kmeta'>Karten</span>" in seite
        assert "bingo" in seite and TOKEN not in seite
        assert "/classroom/plugins/dungeonmaster/overview" in seite
        assert "/classroom/plugins/lernspiele/overview" not in seite
        assert client.get("/classroom/plugins/lernspiele/overview").status_code == 404
        karten = client.get("/classroom/plugins/dungeonmaster/overview")
        assert karten.status_code == 200 and "4 noch nicht gestartet" in karten.text
        assert karten.text.count("<th scope='row'>") == 4
        assert TOKEN not in karten.text
        spiele_seite = client.get("/classroom/spiele").text
        assert f'action="{spiele}/pad"' in spiele_seite
        assert 'action="/classroom/spiele/start"' in spiele_seite
        gruppen = client.post("/classroom/spiele/start", follow_redirects=False, data={
            "spiel": "bingo", "raum": "probe", "modus": "gruppen", "gruppen": "2"})
        assert gruppen.status_code == 303 and gruppen.headers["cache-control"] == "no-store"
        link = urlsplit(gruppen.headers["location"])
        assert link.netloc == urlsplit(spiele).netloc
        gruppe = http.client.HTTPConnection(link.hostname, link.port, timeout=5)
        try:
            gruppe.request("GET", link.path + "?" + link.query)
            html = gruppe.getresponse().read()
            assert b"probe-g01" in html and b"probe-g02" in html and b"spiel=bingo" in html
        finally:
            gruppe.close()
        antwort = client.post("/classroom/plugins/lernspiele/start", follow_redirects=False)
        assert antwort.status_code == 303
        ziel = urlsplit(antwort.headers["location"])
        assert ziel.netloc == urlsplit(spiele).netloc and ziel.path == "/plugin/launch"
        verbindung = http.client.HTTPConnection(ziel.hostname, ziel.port, timeout=5)
        try:
            verbindung.request("GET", ziel.path + "?" + ziel.query)
            raum = verbindung.getresponse()
            assert raum.status == 200 and b"Raum bereit" in raum.read()
            cookie = raum.getheader("Set-Cookie", "")
            assert all(teil in cookie for teil in ("fern_admin=", "HttpOnly", "Secure"))
            verbindung.request("GET", ziel.path + "?" + ziel.query)
            assert verbindung.getresponse().status == 403
        finally:
            verbindung.close()
        client.post("/classroom/logout")
        client.post("/classroom/login", data={"username": "admin", "password": ADMIN_PASSWORT})
        for plugin_id in ("dungeonmaster", "lernspiele"):
            client.post("/classroom/plugins/entfernen", data={"plugin_id": plugin_id})
        assert "Noch keine Dienste verbunden" in client.get("/classroom/plugins").text


def test_anonymous_wird_zum_login_geleitet(umgebung):
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)  # App startet nur mit Admin-Konto
    with TestClient(create_app(), base_url="https://testserver") as client:
        antwort = client.get("/classroom/plugins", follow_redirects=False)
        assert antwort.status_code == 303
        assert "/classroom/login" in antwort.headers["location"]
        antwort = client.get("/classroom/plugins/dungeonmaster/overview", follow_redirects=False)
        assert antwort.status_code == 303 and antwort.headers["location"] == "/classroom/login"
        assert client.post("/classroom/plugins/installieren",
                           data={"manifest_url": MANIFEST_URL, "token": TOKEN}).status_code == 401


def test_kartenansicht_aktualisierung_und_fehler(umgebung, netz, monkeypatch):
    pfad = "/classroom/plugins/dungeonmaster/overview"
    karten = []

    def abruf(api_base, token, **kwargs):
        assert api_base == _manifest().api_base and token == TOKEN
        return Kartenuebersicht(protocol=core.PROTOCOL, cards=karten)

    monkeypatch.setattr(core, "uebersicht_laden", abruf)
    with _admin_client(umgebung) as client:
        assert client.get(pfad).status_code == 404
        client.post("/classroom/plugins/installieren", data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        assert "Noch keine Karten" in client.get(pfad).text
        karten.extend([
            dict(gruppe="A", stand="Station 3", hp=12, hp_max=20, fertig=False,
                 tan="Geheimtext", name="Geheimtext", antwort="Geheimtext", code="Geheimtext"),
            dict(gruppe="B", stand="fertig", hp=0, hp_max=18, fertig=True),
        ])
        antwort = client.get(pfad)
        assert antwort.status_code == 200 and "no-store" in antwort.headers["cache-control"]
        assert "1 im Spiel" in antwort.text and "1 fertig" in antwort.text
        assert "Station 3" in antwort.text and "12 / 20" in antwort.text
        assert "Geheimtext" not in antwort.text and TOKEN not in antwort.text
        with client.app.state.db as db:
            db.execute("UPDATE classroom_plugins SET token_enc='defekt'")
        fehler = client.get(pfad)
        assert fehler.status_code == 502 and "erneut versuchen" in fehler.text
        assert "Station 3" not in fehler.text and "defekt" not in fehler.text


def test_admin_installiert_und_sieht_status(umgebung, netz):
    with _admin_client(umgebung) as client:
        seite = client.get("/classroom/plugins")
        assert seite.status_code == 200
        assert "<h1>Plugins</h1>" in seite.text
        assert "Noch keine Dienste verbunden" in seite.text

        antwort = client.post("/classroom/plugins/installieren",
                              data={"manifest_url": MANIFEST_URL, "token": TOKEN},
                              follow_redirects=False)
        assert antwort.status_code == 303

        seite = client.get("/classroom/plugins")
        assert "Dungeonmaster-Klausur" in seite.text
        assert "erreichbar" in seite.text
        assert "<b>32</b> <span class='kmeta'>Karten</span>" in seite.text
        assert "<b>13</b> <span class='kmeta'>gestartet</span>" in seite.text
        assert "https://plugin.example.org/" in seite.text  # Öffnen-Link
        assert TOKEN not in seite.text  # Token niemals in HTML

        # Entfernen durch den Admin.
        antwort = client.post("/classroom/plugins/entfernen",
                              data={"plugin_id": "dungeonmaster"}, follow_redirects=False)
        assert antwort.status_code == 303
        assert "Noch keine Dienste verbunden" in client.get("/classroom/plugins").text


def test_nur_admins_duerfen_installieren(umgebung, netz):
    with _admin_client(umgebung) as client:
        _als_lehrkraft_anmelden(client)

        # Die Lehrkraft sieht die Seite, aber ohne Installationsdialog.
        seite = client.get("/classroom/plugins")
        assert seite.status_code == 200
        assert "Dienst verbinden" not in seite.text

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
        assert "Noch keine Dienste verbunden" in antwort.text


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


def test_spieleformular_startet_installiertes_plugin(umgebung, monkeypatch):
    manifest = _launch_manifest().model_copy(update={"id": "lernspiele"})
    monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: manifest)
    aufrufe = []

    def launch(api_base, token, user, **kwargs):
        assert token == TOKEN and user == "lehrkraft"
        aufrufe.append(kwargs["optionen"])
        return core.Launch(protocol=core.PROTOCOL, expires_in=60,
                           launch_url="https://plugin.example.org/start")

    monkeypatch.setattr(core, "launch_anfordern", launch)
    with _admin_client(umgebung) as client:
        client.post("/classroom/plugins/installieren",
                    data={"manifest_url": MANIFEST_URL, "token": TOKEN}, follow_redirects=False)
        _als_lehrkraft_anmelden(client)
        result = client.post("/classroom/spiele/start", follow_redirects=False, data={
            "modus": "gruppen", "gruppen": "2", "raum": "raum", "spiel": "quiz", "kandidat": "1"})
        assert result.status_code == 303 and result.headers["location"] == "https://plugin.example.org/start"
        assert aufrufe == [dict(modus="gruppen", gruppen=2, raum="raum", spiel="quiz", kandidat=True)]
        assert client.post("/classroom/spiele/start", data={"spiel": "unbekannt"}).status_code == 400
        assert len(aufrufe) == 1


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


def test_manifest_neu_einlesen_behaelt_token(umgebung, netz, monkeypatch):
    with _admin_client(umgebung) as client:
        client.post("/classroom/plugins/installieren", data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        db = client.app.state.db
        vorher = db.execute("SELECT token_enc FROM classroom_plugins").fetchone()[0]
        neu = _manifest().model_copy(update={"version": "1.1.0",
                                             "repository": "https://github.com/beispiel/dm"})
        monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: neu)
        antwort = client.post("/classroom/plugins/aktualisieren", data={"plugin_id": "dungeonmaster"})
        assert "Version 1.1.0" in antwort.text and "href='https://github.com/beispiel/dm'" in antwort.text
        assert db.execute("SELECT token_enc FROM classroom_plugins").fetchone()[0] == vorher
        fremd = neu.model_copy(update={"id": "anderes"})
        monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: fremd)
        antwort = client.post("/classroom/plugins/aktualisieren", data={"plugin_id": "dungeonmaster"})
        assert "andere Kennung" in antwort.text
        _als_lehrkraft_anmelden(client)
        assert client.post("/classroom/plugins/aktualisieren",
                           data={"plugin_id": "dungeonmaster"}).status_code == 403


def test_fremder_dienst_wird_generisch_angezeigt(umgebung, monkeypatch):
    manifest = _manifest().model_copy(update={"id": "anderes"})
    status = core.Status.model_validate({"protocol": "classroom.plugin/1", "ok": True, "name": "Anderes",
                                         "version": "1.0.0", "cards": 7})
    monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: manifest)
    monkeypatch.setattr(core, "status_laden", lambda api_base, token, **kw: status)
    with _admin_client(umgebung) as client:
        client.post("/classroom/plugins/installieren", data={"manifest_url": MANIFEST_URL, "token": TOKEN})
        seite = client.get("/classroom/plugins").text
        assert "erreichbar" in seite and "<dt>cards</dt><dd>7</dd>" in seite
        assert "/classroom/plugins/anderes/overview" not in seite
        assert client.get("/classroom/plugins/anderes/overview").status_code == 404


def test_material_plugin_startet_folien_aus_der_uebersicht(umgebung, monkeypatch):
    from classroom_frontend.plugin_adapters import material as material_adapter

    manifest = core.Manifest.model_validate({
        "protocol": "classroom.plugin/1", "id": "material",
        "name": "Online-Material (Materialwerkstatt)", "version": "0.5.0",
        "description": "Material", "api_base": "https://plugin.example.org/plugin/api/v1",
        "join_url": "https://plugin.example.org/", "capabilities": ["status", "overview", "launch"],
    })
    monkeypatch.setattr(core, "manifest_laden", lambda url, **kw: manifest)
    monkeypatch.setattr(core, "status_laden", lambda api_base, token, **kw: core.Status.model_validate({
        "protocol": "classroom.plugin/1", "ok": True,
        "name": "Online-Material (Materialwerkstatt)", "version": "0.5.0",
        "material": {"klassen": 1, "stunden": 1, "eintraege": 1},
    }))
    original_adapter = core.adapter
    monkeypatch.setattr(core, "adapter",
                        lambda pid: material_adapter if pid == "material" else original_adapter(pid))
    launches = []

    def fake_launch(api_base, token, user, **kw):
        launches.append({"api_base": api_base, "token": token, "user": user, "optionen": kw.get("optionen")})
        return core.Launch(protocol=core.PROTOCOL, expires_in=60,
                           launch_url="https://plugin.example.org/plugin/launch?ticket=x")
    monkeypatch.setattr(core, "launch_anfordern", fake_launch)

    with _admin_client(umgebung) as client:
        client.post("/classroom/plugins/installieren",
                    data={"manifest_url": MANIFEST_URL, "token": TOKEN}, follow_redirects=False)
        _als_lehrkraft_anmelden(client)
        seite = client.get("/classroom/plugins").text
        assert "Online-Material (Materialwerkstatt)" in seite
        assert "Kartenübersicht" in seite
        assert "/classroom/plugins/material/start" not in seite
        ziel = ("https://classroom.example.org/classroom/seite/klasse-05"
                "?seite=dokumente%2Fx%2Fdeck.html")
        antwort = client.post("/classroom/plugins/material/start", data={"url": ziel},
                              follow_redirects=False)
        assert antwort.status_code == 303
        assert antwort.headers["location"] == "https://plugin.example.org/plugin/launch?ticket=x"
        assert launches == [{"api_base": "https://plugin.example.org/plugin/api/v1", "token": TOKEN,
                             "user": "lehrkraft", "optionen": {"url": ziel}}]
