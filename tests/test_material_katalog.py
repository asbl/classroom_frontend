import json
from types import SimpleNamespace

from classroom_frontend import classroom_katalog as catalog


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
