"""Eigene bearbeitbare Arbeitsblattkopien: Quelle, Speichern, Renderer, Grenzen."""

import hashlib
from html import escape

import material_editor
from fastapi.testclient import TestClient

from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release
from classroom_core.config import Settings
from classroom_frontend.classroom_konten import _hash_pass
from classroom_frontend.main import create_app
from classroom_frontend.renderer_client import Rendered

from test_ansichten import ADMIN_PASSWORT, _login, _publish, classroom  # noqa: F401  Fixture

ORIGIN = {"Origin": "https://classroom.example.org"}
QMD = ("---\ntitle: Brüche\n---\n# Aufgabe 1\n[Modell bruchrechteck | werte={{1/2}}]\n"
       "Rechne **weiter**.\n")
RENDERPAKET = b"PK\x03\x04renderpaket-test"


def _klasse(tmp_path, settings):
    manifest = {"schema": 1, "klasse": "klasse-05", "stunden": [{"id": "s1", "datum": "2026-12-01", "material": [
        {"name": "ab.qmd", "titel": "Bruchblatt", "kind": "worksheet",
         "pdf": "dokumente/x/ab.pdf", "quelle": "lehrkraft/x/ab.qmd",
         "renderpaket": "lehrkraft/x/ab.render.zip"},
        {"name": "nur.pdf.qmd", "titel": "Nur PDF", "kind": "worksheet", "pdf": "dokumente/x/nur.pdf"},
        {"name": "folien.qmd", "titel": "Folien", "kind": "presentation",
         "pdf": "dokumente/x/folien.pdf", "url": "dokumente/x/folien.html"},
    ]}]}
    files = {"klasse-05/dokumente/x/ab.pdf": b"%PDF-1.4 ab",
             "klasse-05/lehrkraft/x/ab.qmd": QMD.encode(),
             "klasse-05/lehrkraft/x/ab.render.zip": RENDERPAKET,
             "klasse-05/dokumente/x/nur.pdf": b"%PDF-1.4 nur",
             "klasse-05/dokumente/x/folien.pdf": b"%PDF-1.4 folien",
             "klasse-05/dokumente/x/folien.html": b"<p>Folien</p>"}
    _publish(tmp_path, settings, normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05")), files)


def _renderer(calls):
    def render(settings, bundle, text, output):
        calls.append((bundle, text, output))
        assert bundle == RENDERPAKET
        if output == "pdf":
            return Rendered(b"%PDF-1.4\nfake")
        # Der Mock bildet die Service-Grenze ab: Roh-HTML wird nicht einfach
        # übernommen, sondern wie beim echten Renderer als Text ausgegeben.
        body = escape(text).replace("**weiter**", "<strong>weiter</strong>")
        return Rendered("<!doctype html><html><head><title>Blatt</title></head><body>"
                        + body + "</body></html>", ("Standardvorlage verwendet.",))
    return render


def test_kopie_aus_quelle_bearbeiten_vorschau_und_speichern(classroom, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    settings = Settings.from_env()
    _klasse(classroom, settings)
    calls = []
    monkeypatch.setattr("classroom_frontend.arbeitsblattkopien.render_document", _renderer(calls))
    with TestClient(create_app(), base_url="https://classroom.example.org", headers=ORIGIN) as client:
        assert client.get("/classroom/blaetter", follow_redirects=False).headers["location"] == "/classroom/login"
        bundle = client.get("/classroom-material-editor.js")
        assert bundle.status_code == 200 and bundle.content == material_editor.bundle_path().read_bytes()
        assert "SHORTCUTS" in bundle.text

        with client.app.state.db as db:
            db.execute("INSERT INTO classroom_lehrer(username, passwort_hash, rolle, created)"
                       " VALUES ('zweite', ?, 'lehrkraft', '2026-12-01')", (_hash_pass(ADMIN_PASSWORT),))
        _login(client)
        katalog = client.get("/classroom").text
        assert "Kopie bearbeiten" in katalog
        assert "Meine Arbeitsblätter" in katalog
        karten = katalog.split("<article ")
        nur_pdf = next(k for k in karten if "Nur PDF" in k)
        assert "Kopie bearbeiten" not in nur_pdf
        folien = next(k for k in karten if ">Folien<" in k)
        assert "Kopie bearbeiten" not in folien

        assert client.post("/classroom/blaetter", data={"klasse": "klasse-05", "quelle": "../x"},
                           follow_redirects=False).status_code == 400
        anlegen = client.post("/classroom/blaetter",
                              data={"klasse": "klasse-05", "quelle": "lehrkraft/x/ab.qmd"},
                              follow_redirects=False)
        assert anlegen.status_code == 303 and anlegen.headers["location"] == "/classroom/blaetter/1"
        editor = client.get("/classroom/blaetter/1").text
        assert f"/classroom-material-editor.js?v={material_editor.bundle_version()}" in editor
        assert "classroom-blatt-editor.js" in editor
        assert "[Modell bruchrechteck" in editor
        assert client.get("/classroom/blaetter/1/datei").content == QMD.encode()

        # Vorschau und Druck kommen vom Renderer, nicht aus einem zweiten Markdown-Parser.
        vorschau = client.get("/classroom/blaetter/1/vorschau")
        assert vorschau.status_code == 200
        assert "erscheinen hier als Quelltext" not in vorschau.text
        assert "Aufgabe 1" in vorschau.text and "<strong>weiter</strong>" in vorschau.text
        assert "Standardvorlage verwendet" in vorschau.text
        assert "classroom-blatt-print.css" in vorschau.text
        assert "<script>" not in vorschau.text and "alert(" not in vorschau.text
        assert "script-src 'none'" in vorschau.headers["content-security-policy"]
        assert calls[-1] == (RENDERPAKET, QMD, "html")
        druck = client.get("/classroom/blaetter/1/drucken")
        assert "data-blatt-drucken" in druck.text and "classroom-blatt-print.js" in druck.text
        assert "script-src 'self'" in druck.headers["content-security-policy"]
        pdf = client.get("/classroom/blaetter/1/pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert calls[-1][2] == "pdf"

        stand = hashlib.sha256(QMD.encode()).hexdigest()
        neu = "# Aufgabe 2\n<script>alert(1)</script>\n[Modell malkreuz | oben=20,6]\n"
        assert client.post("/classroom/blaetter/1", json={"inhalt": neu, "stand": stand},
                           headers={"Origin": "https://fremd.example"}).status_code == 403
        assert client.post("/classroom/blaetter/1", json={"inhalt": 5, "stand": stand}).status_code == 400
        monkeypatch.setattr("classroom_frontend.arbeitsblattkopien.MAX_QMD", 10)
        assert client.post("/classroom/blaetter/1", json={"inhalt": neu, "stand": stand}).status_code == 413
        monkeypatch.setattr("classroom_frontend.arbeitsblattkopien.MAX_QMD", 512 * 1024)
        assert client.post("/classroom/blaetter/1", json={"inhalt": neu, "stand": stand}).status_code == 200
        # Ein zweiter Tab mit altem Stand überschreibt die neue Fassung nicht.
        assert client.post("/classroom/blaetter/1", json={"inhalt": "alt", "stand": stand}).status_code == 409
        assert client.get("/classroom/blaetter/1/datei").content == neu.encode()
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in client.get("/classroom/blaetter/1/vorschau").text
        assert calls[-1][1] == neu

        # Eine andere Lehrkraft sieht, rendert und ändert die Kopie nicht.
        client.cookies.clear()
        client.post("/classroom/login", data={"username": "zweite", "password": ADMIN_PASSWORT})
        assert "Noch keine eigene Fassung" in client.get("/classroom/blaetter").text
        assert client.get("/classroom/blaetter/1").status_code == 404
        assert client.get("/classroom/blaetter/1/datei").status_code == 404
        assert client.get("/classroom/blaetter/1/vorschau").status_code == 404
        assert client.get("/classroom/blaetter/1/pdf").status_code == 404
        assert client.post("/classroom/blaetter/1", json={"inhalt": "fremd", "stand": hashlib.sha256(neu.encode()).hexdigest()}).status_code == 404
        assert client.post("/classroom/blaetter/1/loeschen").status_code == 404

        client.cookies.clear()
        _login(client)
        assert client.post("/classroom/blaetter/1/loeschen", follow_redirects=False).status_code == 303
        assert client.get("/classroom/blaetter/1").status_code == 404
        assert client.app.state.db.execute("SELECT COUNT(*) FROM classroom_arbeitsblatt_renderpakete").fetchone()[0] == 0


def test_quelle_liegt_nicht_oeffentlich_im_webroot(classroom, monkeypatch):  # noqa: F811
    klasse = classroom / "web" / "klasse-05"
    klasse.mkdir(parents=True)
    (klasse / "ab.qmd").write_text(QMD)
    (klasse / "ab.txt").write_text("frei")
    (klasse / "ab.render.zip").write_bytes(RENDERPAKET)
    monkeypatch.setenv("OM_WEBROOT", str(classroom / "web"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert client.get("/klasse-05/ab.txt").status_code == 200
        assert client.get("/klasse-05/ab.qmd").status_code == 404
        assert client.get("/klasse-05/ab.render.zip").status_code == 404
