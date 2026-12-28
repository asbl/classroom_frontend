"""Tests für den Material-Plugin-Adapter (classroom.plugin/1, ID material)."""

import pytest

from classroom_core import plugins
from classroom_frontend.plugin_adapters import material
from classroom_frontend.plugin_adapters.material import (
    Materialkarte,
    karten_tabelle,
    validate_overview,
    validate_status,
)


def _karte(**werte):
    return {
        "klasse": "klasse-05",
        "titel": "Brüche kürzen",
        "kind": "worksheet",
        "url": "https://material.example.org/klasse-05/material/ab.pdf",
        **werte,
    }


def test_status_prueft_material_zaehlung():
    roh = {
        "protocol": "classroom.plugin/1", "ok": True,
        "name": "Online-Material (Materialwerkstatt)", "version": "0.5.0",
        "material": {"klassen": 2, "stunden": 3, "eintraege": 3},
    }
    status = validate_status(roh)
    assert status.model_extra["material"] == {"klassen": 2, "stunden": 3, "eintraege": 3}
    for falsch in (
        {**roh, "material": {"klassen": -1, "stunden": 3, "eintraege": 3}},
        {**roh, "material": {"klassen": True, "stunden": 3, "eintraege": 3}},
        {**roh, "material": {"klassen": 2, "stunden": 3}},
        {**roh, "material": "kaputt"},
    ):
        with pytest.raises(ValueError, match="Ungültige Material-Zählung"):
            validate_status(falsch)


def test_overview_reduziert_und_prueft_die_materialfelder():
    roh = {
        "protocol": "classroom.plugin/1",
        "cards": [
            _karte(author="Privat", quelle="lehrkraft/ab.qmd", geheim="x"),
            _karte(klasse="klasse-10", titel="Deck", kind="presentation",
                   url="https://material.example.org/klasse-10/viewer/excalideck/index.html?deck=x",
                   thumb="https://material.example.org/klasse-10/material/deck.jpg"),
        ],
    }
    uebersicht = validate_overview(roh)
    assert [karte.model_dump() for karte in uebersicht.cards] == [
        {"klasse": "klasse-05", "titel": "Brüche kürzen", "kind": "worksheet",
         "url": "https://material.example.org/klasse-05/material/ab.pdf", "thumb": None},
        {"klasse": "klasse-10", "titel": "Deck", "kind": "presentation",
         "url": "https://material.example.org/klasse-10/viewer/excalideck/index.html?deck=x",
         "thumb": "https://material.example.org/klasse-10/material/deck.jpg"},
    ]
    assert "author" not in uebersicht.model_dump_json()
    assert "quelle" not in uebersicht.model_dump_json()
    for falsch in (
        {"protocol": "classroom.plugin/2", "cards": []},
        {"protocol": "classroom.plugin/1", "cards": [{"klasse": "05", "titel": "x", "kind": "worksheet",
                                                     "url": "https://material.example.org/x"}]},
        {"protocol": "classroom.plugin/1", "cards": [_karte(kind="loesung")]},
        {"protocol": "classroom.plugin/1", "cards": [_karte(url="/material/ab.pdf")]},
        {"protocol": "classroom.plugin/1", "cards": [_karte(url="javascript:alert(1)")]},
        {"protocol": "classroom.plugin/1", "cards": [_karte(thumb="relative.jpg")]},
        {"protocol": "classroom.plugin/1", "cards": [_karte(titel="   ")]},
    ):
        with pytest.raises(ValueError, match="Ungültige Materialübersicht"):
            validate_overview(falsch)


def test_karten_tabelle_zeigt_materialien_und_escaped():
    karten = validate_overview({
        "protocol": "classroom.plugin/1",
        "cards": [
            _karte(),
            _karte(klasse="klasse-10", titel="<script>Deck</script>", kind="presentation",
                   url="https://material.example.org/klasse-10/dokumente/deck.html",
                   thumb="https://material.example.org/klasse-10/material/deck.jpg"),
            _karte(titel="Dokument", kind="qmd", url="https://material.example.org/klasse-05/dokumente/dok.html"),
        ],
    }).cards

    html_text = karten_tabelle(karten)

    assert "3 Materialien" in html_text and "2 Klassen" in html_text
    assert "Brüche kürzen" in html_text and "Arbeitsblatt" in html_text
    assert "Folien" in html_text and "Dokument" in html_text
    assert "<script>" not in html_text and "&lt;script&gt;Deck&lt;/script&gt;" in html_text
    assert "href='https://material.example.org/klasse-05/material/ab.pdf'" in html_text
    assert "Vorschau" in html_text
    assert html_text.count("<th scope='row'>") == 3
    assert html_text.count("action='/classroom/plugins/material/start'") == 1
    assert "name='url' value='https://material.example.org/klasse-10/dokumente/deck.html'" in html_text
    assert "Präsentieren" in html_text
    assert material.LAUNCH_UEBER_KARTEN is True
    assert karten_tabelle([]) == "<p>Noch keine Materialien vorhanden.</p>"


def test_karten_tabelle_bietet_praesentieren_nur_fuer_online_folien():
    karten = validate_overview({
        "protocol": "classroom.plugin/1",
        "cards": [
            _karte(klasse="klasse-05", titel="PDF-Folien", kind="presentation",
                   url="https://classroom.example.org/classroom/katalog-datei/klasse-05/material/slide.pdf"),
            _karte(klasse="klasse-05", titel="PDF groß", kind="presentation",
                   url="https://classroom.example.org/klasse-05/material/slide.PDF?x=1"),
            _karte(klasse="klasse-10", titel="Online-Deck", kind="presentation",
                   url="https://material.example.org/classroom/seite/klasse-10?seite=folien%2Fdeck.pdf"),
        ],
    }).cards

    html_text = karten_tabelle(karten)

    assert html_text.count("action='/classroom/plugins/material/start'") == 1
    assert html_text.count(">Präsentieren</button>") == 1
    assert ("value='https://material.example.org/classroom/seite/klasse-10?seite=folien%2Fdeck.pdf'"
            in html_text)
    assert ("value='https://classroom.example.org/classroom/katalog-datei/klasse-05/material/slide.pdf'"
            not in html_text)
    assert "value='https://classroom.example.org/klasse-05/material/slide.PDF?x=1'" not in html_text


def test_core_uebersicht_nutzt_den_material_adapter(monkeypatch):
    roh = {"protocol": "classroom.plugin/1", "cards": [_karte(author="Privat")]}
    monkeypatch.setattr(plugins, "hole_json", lambda *args, **kwargs: roh)
    monkeypatch.setattr(plugins, "adapter", lambda plugin_id: material)

    uebersicht = plugins.uebersicht_laden("https://material.example.org/plugin/api/v1", "token",
                                          plugin_id="material")

    assert len(uebersicht.cards) == 1
    assert uebersicht.cards[0].model_dump() == {
        "klasse": "klasse-05", "titel": "Brüche kürzen", "kind": "worksheet",
        "url": "https://material.example.org/klasse-05/material/ab.pdf", "thumb": None,
    }
    assert "Privat" not in uebersicht.model_dump_json()
