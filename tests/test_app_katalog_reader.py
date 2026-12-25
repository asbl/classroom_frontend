"""Kompatibilität der Frontend-Aufrufer mit dem AppCatalogReader."""

from types import SimpleNamespace

from classroom_frontend import classroom_katalog as catalog
from classroom_frontend import plugin_api


KARTEN = {
    "addition.html": {
        "app": "addition.html",
        "titel": "Kopfrechnen",
        "v": "v1",
        "modi": [{
            "id": "bis20",
            "titel": "Bis 20",
            "stufen": [{"id": "1", "titel": "Leicht", "url": "apps/addition.html?stufe=1"}],
        }],
    },
}


class _Reader:
    def __init__(self, daten):
        self.daten = daten
        self.aufrufe = 0

    def read(self):
        self.aufrufe += 1
        return self.daten


def test_appkatalog_adapter_nutzt_reader_und_behaelt_leerfall():
    leser = _Reader(KARTEN)
    assert catalog._appkatalog("nicht-verwendet", reader=leser) == KARTEN
    assert leser.aufrufe == 1
    assert catalog._appkatalog("nicht-verwendet", reader=_Reader(None)) == {}


def test_app_positionen_und_stufe_mit_app_reader():
    leser = _Reader(KARTEN)
    position = catalog.positionen_aus_text(
        "nicht-verwendet", "app|addition.html|bis20|1",
        reader=SimpleNamespace(), app_reader=leser,
    )[0]
    assert position["url"] == "apps/addition.html?stufe=1"
    assert position["v"] == "v1"
    assert catalog.app_stufe("nicht-verwendet", "addition", "bis20", "1", reader=leser) == {
        "titel": "Kopfrechnen · Bis 20",
        "href": "/klasse-katalog/apps/addition.html?stufe=1",
    }
    assert leser.aufrufe == 2


def test_katalog_und_plugin_fassade_verwenden_den_reader(tmp_path, monkeypatch):
    leser = _Reader(KARTEN)
    klassenleser = SimpleNamespace(scopes=lambda: [], manifest_v1=lambda scope: None)
    assert catalog.katalog(tmp_path, reader=klassenleser, app_reader=leser) == []
    assert leser.aufrufe == 1

    pluginleser = _Reader(KARTEN)
    monkeypatch.setattr("classroom_core.catalog.app_catalog_reader", lambda webroot: pluginleser)
    assert plugin_api.appkatalog(tmp_path) == KARTEN
    assert pluginleser.aufrufe == 1


def test_fehlender_appkatalog_bleibt_fuer_aufrufer_leer(tmp_path):
    assert catalog._appkatalog(tmp_path) == {}
    assert plugin_api.appkatalog(tmp_path) == {}
