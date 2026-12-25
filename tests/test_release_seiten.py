"""Seiten, Folien und Decks aus Releases: nur angemeldet öffnen, nur freigegebene Dateien."""

import json
import re
from urllib.parse import quote

from fastapi.testclient import TestClient

from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release
from classroom_core.catalog.schema_v1 import betrachter_summe
from classroom_core.codes import create_code
from classroom_core.config import Settings
from classroom_core.view_rules import ViewRules
from classroom_frontend.main import create_app
from classroom_frontend.release_seiten import betrachter_sichern

from test_ansichten import _create, _login, _publish, _publish_view, classroom  # noqa: F401  Fixture

DECK = "viewer/excalideck/index.html?deck=../../folien/x/tafel.excalidraw"


def _klasse(tmp_path, settings):
    paket = tmp_path / "paket" / "viewer/excalideck/assets"
    paket.mkdir(parents=True)
    (paket.parent / "index.html").write_text("<p>Betrachter</p>")
    (paket / "app.js").write_text("app();")
    summe = betrachter_summe(tmp_path / "paket")
    manifest = {"schema": 1, "klasse": "klasse-05", "stunden": [{"id": "s1", "datum": "2026-12-01", "material": [
        {"name": "text.qmd", "titel": "Lesetext", "kind": "qmd", "url": "dokumente/x/mein text.html",
         "quelle": "dokumente/x/text.qmd"},
        {"name": "tafel.qmd", "titel": "Tafel", "kind": "presentation", "url": DECK,
         "deck": "folien/x/tafel.excalidraw", "hashes": {"viewer": summe}},
        {"name": "ab.qmd", "titel": "Blatt", "kind": "worksheet", "pdf": "material/x/ab.pdf"},
        {"name": "zu.qmd", "titel": "Gesperrt", "kind": "qmd", "url": "dokumente/x/gesperrt.html",
         "lizenz_gesperrt": True},
    ]}]}
    files = {"klasse-05/dokumente/x/mein text.html": b"<p>Lesen</p>", "klasse-05/dokumente/x/text.qmd": b"# Quelle",
             "klasse-05/folien/x/tafel.excalidraw": b"{}", "klasse-05/dokumente/x/gesperrt.html": b"<p>zu</p>",
             "klasse-05/material/x/ab.pdf": b"%PDF-1.4 blatt"}
    _publish(tmp_path, settings, normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05")), files)


def test_seiten_aus_dem_release(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    _klasse(classroom, settings)
    oeffnen = "/classroom/seite/klasse-05?seite="
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert client.get(oeffnen + quote("dokumente/x/mein text.html"),
                          follow_redirects=False).headers["location"] == "/classroom/login"
        blatt = "/classroom/katalog-datei/klasse-05/material/x/ab.pdf"
        assert client.get(blatt, follow_redirects=False).status_code == 303
        _login(client)
        katalog = client.get("/classroom").text
        assert blatt in katalog and client.get(blatt).content == b"%PDF-1.4 blatt"
        assert client.get("/classroom/katalog-datei/klasse-05/material/x/fremd.pdf").status_code == 404
        assert "/classroom/seite/klasse-05?seite=dokumente%2Fx%2Fmein%20text.html" in katalog
        assert "/klasse-05/dokumente" not in katalog

        ziel = client.get(oeffnen + quote("dokumente/x/mein text.html"), follow_redirects=False).headers["location"]
        assert re.fullmatch(r"/classroom/inhalt/[\w-]+\.[\w-]+/dokumente/x/mein%20text\.html", ziel)
        basis = ziel.split("dokumente/")[0]
        seite = client.get(ziel)
        assert seite.content == b"<p>Lesen</p>"
        csp = seite.headers["content-security-policy"]
        assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
        assert f"script-src https://classroom.example.org{basis};" in csp
        # Quelle, gesperrte Seite und Pfadtricks bleiben zu.
        for pfad in ("dokumente/x/text.qmd", "dokumente/x/gesperrt.html", "%2e%2e/klasse-05/dokumente/x/text.qmd"):
            assert client.get(basis + pfad).status_code == 404, pfad
        assert client.get(oeffnen + "dokumente/x/gesperrt.html").status_code == 404
        assert client.get(oeffnen + "dokumente/x/text.qmd").status_code == 404

        # Ohne gesicherten Betrachter gibt es eine Erklärung, danach die Seite samt Deck.
        assert "erneut veröffentlichen" in client.get(oeffnen + quote(DECK, safe="")).text
        betrachter_sichern(classroom / "paket", settings.data_dir)
        betrachter_sichern(classroom / "paket", settings.data_dir)
        ziel = client.get(oeffnen + quote(DECK, safe=""), follow_redirects=False).headers["location"]
        assert ziel.endswith("/viewer/excalideck/index.html?deck=../../folien/x/tafel.excalidraw")
        basis = ziel.split("viewer/")[0]
        seite = client.get(ziel)
        assert seite.text == "<p>Betrachter</p>"
        assert f"connect-src https://classroom.example.org{basis}" in seite.headers["content-security-policy"]
        assert client.get(basis + "viewer/excalideck/assets/app.js").text == "app();"
        assert client.get(basis + "folien/x/tafel.excalidraw").json() == {}

        client.cookies.clear()
        assert client.get(basis + "folien/x/tafel.excalidraw").status_code == 200   # Ticket ist der Zugang
        ticket = basis.split("/")[3]
        falsch = basis.replace(ticket, ticket[:-2] + ("AA" if ticket[-2:] != "AA" else "BB"))
        assert client.get(falsch + "folien/x/tafel.excalidraw").status_code == 404
        client.app.state.db.execute("UPDATE classroom_lehrer SET aktiv=0")
        client.app.state.db.commit()
        assert client.get(basis + "folien/x/tafel.excalidraw").status_code == 404


def test_schueler_oeffnen_nur_die_angeklickte_seite(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    _klasse(classroom, settings)
    betrachter_sichern(classroom / "paket", settings.data_dir)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        view_id = _create(client, "material", "klasse-05")
        db = client.app.state.db
        with db:
            db.execute("UPDATE classroom_views SET rules=? WHERE id=?",
                       (ViewRules(learning=True).model_dump_json(), view_id))
        public = _publish_view(client, "material", view_id)
        code = create_code(db, klasse="klasse-05", lerngruppe="", pepper=settings.code_pepper, expires="2999-12-31")
        client.cookies.clear()
        seite = client.get(public + "/lernen", headers={"X-Code": code}).json()["html"]
        knoepfe = dict((aktion, token) for token, aktion in
                       re.findall(r'data-seite="([a-f0-9]{64})">(\w+)<', seite))
        assert set(knoepfe) == {"Lesen", "Präsentieren"} and "Gesperrt" in seite
        assert client.post(f"{public}/lernen/seite/{knoepfe['Lesen']}").status_code == 403

        def oeffnen(aktion):
            antwort = client.post(f"{public}/lernen/seite/{knoepfe[aktion]}", headers={"X-Code": code})
            assert antwort.status_code == 200, antwort.text
            return antwort.json()["url"]

        lesen, deck = oeffnen("Lesen"), oeffnen("Präsentieren")
        assert client.get(lesen).content == b"<p>Lesen</p>"
        basis = lesen.split("dokumente/")[0]
        # Weder andere Seiten noch Quellen sind über dieses Ticket erreichbar.
        for pfad in ("folien/x/tafel.excalidraw", "dokumente/x/text.qmd", "dokumente/x/gesperrt.html"):
            assert client.get(basis + pfad).status_code == 404, pfad
        assert client.get(deck.split("viewer/")[0] + "folien/x/tafel.excalidraw").status_code == 200
        # Dieselbe Ansicht auf der eigenen Materialdomain: eigene Adresse, eigene Herkunft in der CSP.
        monkeypatch.setenv("OM_MATERIAL_HOST", "material.example.org")
        monkeypatch.setenv("OM_MATERIAL_VIEWS", f"klasse-05={public.rsplit('/', 1)[1]}")
        with TestClient(create_app(), base_url="https://material.example.org") as portal:
            url = portal.post(f"/lernen/seite/{knoepfe['Lesen']}", headers={"X-Code": code,
                              "Origin": "https://material.example.org"}).json()["url"]
            assert url.startswith("/inhalt/")
            antwort = portal.get(url)
            assert antwort.content == b"<p>Lesen</p>"
            assert "script-src https://material.example.org/inhalt/" in antwort.headers["content-security-policy"]
        with db:
            db.execute("UPDATE codes SET revoked=1")
        assert client.get(lesen).status_code == 404
        with db:
            db.execute("UPDATE codes SET revoked=0")
            db.execute("UPDATE classroom_views SET revision=revision+1 WHERE id=?", (view_id,))
        assert client.get(lesen).status_code == 404


def test_lernapps_aus_dem_release(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    manifest = {"schema": 1, "klasse": "klasse-05", "stunden": [{"id": "s1", "datum": "2026-12-01", "uebungen": [
        {"set": "eins", "url": "/klasse-05/apps/m5_mal.html?modus=a", "titel_alt": "Mal",
         "thumb": "apps/vorschau/m5_mal.jpg"}]}]}
    files = {"klasse-05/apps/m5_mal.html": b"<p>Mal</p>", "klasse-05/apps/vorschau/m5_mal.jpg": b"bild"}
    _publish(classroom, settings, normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05")), files)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        seite = client.get("/klasse-05/apps/m5_mal.html?modus=a")
        assert seite.content.startswith(b"<p>Mal</p>") and b"classroom-ergebnis" in seite.content
        sandbox = seite.headers["content-security-policy"].split(";")[0]
        assert sandbox.startswith("sandbox allow-scripts") and "allow-same-origin" not in sandbox
        assert "script-src 'self' 'unsafe-inline'" in seite.headers["content-security-policy"]
        assert client.get("/klasse-05/apps/fremd.html").status_code == 404
        assert client.get("/classroom/katalog-datei/klasse-05/apps/vorschau/m5_mal.jpg").content == b"bild"
