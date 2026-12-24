"""Katalog aus dem Materialordner und Stände einer Lerngruppe für die Förderhefte."""

import io
import zipfile

from fastapi.testclient import TestClient

from classroom_frontend import lernstand_material
from classroom_frontend.main import create_app
from material_beispiel import blatt
from test_ansichten import classroom, _login

URL = "/classroom/lernstand/"
ORIGIN = {"origin": "https://testserver"}


def test_katalog_archiv_und_blaetter(classroom, tmp_path, monkeypatch):
    monkeypatch.setenv("OM_BASE_URL", "https://testserver")
    app, material = tmp_path / "app", tmp_path / "material"
    app.mkdir()
    (app / "index.html").write_text("<body></body>")
    blatt(material / "division" / "Stufe1" / "ab-10.pdf")
    blatt(material / "division" / "Stufe1" / "ab-2.pdf", 210)
    blatt(material / "division" / "Stufe1" / "ab-2-lösung.pdf", 220)
    blatt(material / "division" / "Stufe 9" / "neu.pdf")
    (material / "division" / "Stufe1" / "kaputt.pdf").write_bytes(b"kein pdf")
    (tmp_path / "fremd.pdf").write_bytes(b"geheim")
    (material / "division" / "Stufe1" / "link.pdf").symlink_to(tmp_path / "fremd.pdf")
    monkeypatch.setenv("OM_LERNSTAND_APP", str(app))
    monkeypatch.setenv("OM_LERNSTAND_MATERIAL", str(material))
    with TestClient(create_app(), base_url="https://testserver", headers=ORIGIN) as client:
        _login(client)
        katalog = client.get(URL + "catalog.json").json()
        assert [m["name"] for m in katalog["materials"]] == ["ab-2.pdf", "ab-10.pdf"]
        assert katalog["materialUpdatedAt"]
        hinweise = "\n".join(katalog["issues"])
        assert "Stufe 9" in hinweise and "kaputt.pdf" in hinweise and "Material fehlt: division / ok" in hinweise
        assert client.get(URL + katalog["materials"][0]["url"]).content.startswith(b"%PDF")
        assert client.get(URL + "materials/material-" + "0" * 24 + ".pdf").status_code == 404
        archiv = zipfile.ZipFile(io.BytesIO(client.get(URL + "foerdermaterial-komplett.zip").content))
        namen = archiv.namelist()
        assert "foerdermaterial/division/Stufe1/ab-2-lösung.pdf" in namen
        assert not any(n.endswith("link.pdf") for n in namen)

        blatt(material / "division" / "Stufe2" / "vertiefung.pdf")
        assert len(client.get(URL + "catalog.json").json()["materials"]) == 3


def test_ohne_materialordner_leer():
    assert lernstand_material.laden(None).katalog["materials"] == []


def test_daten_der_lerngruppe(classroom, monkeypatch):
    monkeypatch.setenv("OM_BASE_URL", "https://testserver")
    with TestClient(create_app(), base_url="https://testserver", headers=ORIGIN) as client:
        daten = "/classroom/gruppen/1/erhebungen/daten.json"
        assert client.get(daten, follow_redirects=False).status_code == 303
        _login(client)
        assert client.get(daten).status_code == 404
        client.post("/classroom/gruppen", data={"name": "5a"})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        igel = client.app.state.db.execute(
            "SELECT id FROM classroom_mitglieder WHERE kuerzel='Igel'").fetchone()[0]
        client.post("/classroom/gruppen/1/erhebungen", data={
            "datum": "2025-01-01", **{f"p{igel}_{i}": w for i, w in enumerate((1, 2, 3, 4, 5))}})
        antwort = client.get(daten)
        assert antwort.json() == {"gruppe": "5a", "personen": [
            {"id": igel, "kuerzel": "Igel", "datum": "2025-01-01", "punkte": [1, 2, 3, 4, 5]}]}
        assert "no-store" in antwort.headers["cache-control"]
