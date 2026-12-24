import json
from types import SimpleNamespace

from classroom_frontend import classroom_katalog as catalog
from classroom_frontend.katalog_material import material_abschnitt


def test_material_nur_fuer_angemeldete_lehrkraft(tmp_path, monkeypatch):
    folder = tmp_path / "klasse-05"
    folder.mkdir()
    item = dict(kind="presentation", titel="Start & Ziel", url="folien/test.html", quelle="intern.qmd")
    (folder / "manifest.json").write_text(json.dumps(dict(schema=1, stunden=[dict(material=[item])])))
    app = SimpleNamespace(state=SimpleNamespace(db=None, settings=SimpleNamespace(webroot=tmp_path, product="legacy")))
    request = SimpleNamespace(query_params={}, state=SimpleNamespace())
    monkeypatch.setattr(catalog, "_auswahl", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(catalog, "_cr_page", lambda title, body, *a: body)
    monkeypatch.setattr(catalog, "_cr_user", lambda *a: None)
    monkeypatch.setattr(catalog, "_lehrer", lambda *a: {"aktiv": True, "id": 1})
    monkeypatch.setattr(catalog, "list_auftraege", lambda *a: [])
    assert b"folien/test.html" not in catalog.katalog_page(request, app).body
    monkeypatch.setattr(catalog, "_cr_user", lambda *a: "lehrer")
    page = catalog.katalog_page(request, app).body.decode()
    assert "/klasse-05/folien/test.html" in page and "Start &amp; Ziel" in page
    assert "intern.qmd" not in page
    assert "Meine Ansichten" not in page and "Meine Kurse" not in page
    request.query_params["klasse"] = "klasse-06"
    assert b"folien/test.html" not in catalog.katalog_page(request, app).body


def test_klassenquelle_fuer_karten_material_und_auftraege(tmp_path):
    stunde = dict(id="std-1", datum="2026-12-01",
                  uebungen=[dict(set="eins", url="/klasse-05/apps/m5_mal.html", titel_alt="Mal")],
                  material=[dict(kind="presentation", titel="Start", url="start.html")])
    reader = SimpleNamespace(scopes=lambda: ["klasse-05"], manifest_v1=lambda scope: dict(stunden=[stunde]))
    assert catalog.katalog(tmp_path) == []
    assert catalog.katalog(tmp_path, reader=reader)[0]["stunden"][0]["uebungen"][0]["titel"] == "Mal"
    settings = SimpleNamespace(webroot=tmp_path)
    assert "start.html" in material_abschnitt(settings, {}, reader=reader)[0]
    position = catalog.positionen_aus_text(tmp_path, "klasse-05|2026-12-01|eins", reader=reader)
    assert position[0]["stunde"] == "std-1"


def test_arbeitsblaetter_als_karten(tmp_path):
    material = [dict(name="ab.qmd", kind="worksheet", titel="Blatt", pdf="material/x/ab.pdf",
                     thumb="material/x/ab.jpg"),
                dict(name="l.qmd", kind="loesung", titel="Lösung", pdf="material/x/l.pdf")]
    reader = SimpleNamespace(scopes=lambda: ["klasse-05"], manifest_v1=lambda s: dict(stunden=[dict(material=material)]))
    seite, anzahl = material_abschnitt(SimpleNamespace(webroot=tmp_path), {}, reader=reader)
    assert anzahl == 1 and "Arbeitsblatt" in seite and "Lösung" not in seite
    assert "/classroom/katalog-datei/klasse-05/material/x/ab.pdf" in seite
    assert "/classroom/katalog-datei/klasse-05/material/x/ab.jpg" in seite
