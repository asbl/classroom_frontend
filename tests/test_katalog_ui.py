from pathlib import Path
from types import SimpleNamespace

from classroom_frontend import classroom_katalog as catalog


DEMO_WEBROOT = Path(catalog.__file__).parent / "demo"


def _filter_html(query_params=None):
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(webroot=str(DEMO_WEBROOT))))
    request = SimpleNamespace(query_params=query_params or {})
    return catalog._auswahl(request, app, checkbox=True)[0]


def test_filter_kompakt_und_reset_nur_bei_aktiven_filter():
    page = _filter_html()
    assert "class='filter-felder'" in page
    assert "class='filter-aktionen'" in page
    assert "placeholder='Übungen suchen …'" in page
    assert "Zurücksetzen" not in page
    assert "<span class='kmeta filter-anzahl'>1 Übung</span>" in page

    page = _filter_html({"thema": "Addition"})
    assert "class='filter-reset'" in page
    assert "<option selected>Addition</option>" in page


def test_auftrag_form_kompakt_mit_unveraenderten_werten():
    page = catalog._neu_auftrag_form(3)
    assert "Übungen links auswählen." in page
    assert "Ohne JavaScript" not in page
    assert "Freies Üben · Code und Pseudonym" not in page
    assert "Löschfrist (Tage" not in page
    for modus in ("code", "lti", "beide"):
        assert f"value='{modus}'" in page
    assert "type='number'" in page
    assert "min='1'" in page
    assert f"max='{catalog.MAX_EXPIRES_DAYS}'" in page
    assert f"value='{catalog.DEFAULT_EXPIRES_DAYS}'" in page
    assert "title='Auswahl und Eingaben bleiben beim Filtern in diesem Tab erhalten.'" in page
