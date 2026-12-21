"""Tests für die ausgelagerten Plugin-Adapter."""

import pytest

from classroom_core.plugin_adapters.dungeonmaster import Kartenstand
from classroom_frontend.plugin_adapters.dungeonmaster import karten_status, karten_tabelle


def test_karten_tabelle_zaehlt_und_escaped():
    karten = [
        Kartenstand(gruppe="A", stand="Station 3", hp=12, hp_max=20, fertig=False),
        Kartenstand(gruppe="B", stand="fertig", hp=0, hp_max=18, fertig=True),
    ]

    html = karten_tabelle(karten)

    assert "1 im Spiel" in html and "1 fertig" in html
    assert "Station 3" in html and "12 / 20" in html
    assert "<script>" not in html


def test_leere_karten_tabelle():
    assert karten_tabelle([]) == "<p>Noch keine Karten vorhanden.</p>"


def test_dungeonmaster_statuszaehlung_bleibt_im_adapter():
    from classroom_core.plugins import Status

    def status(cards):
        return Status.model_validate({
            "protocol": "classroom.plugin/1", "ok": True,
            "name": "DM", "version": "1", "cards": cards,
        })

    assert karten_status(status({"total": 32, "started": 13, "finished": 5})) == (
        "Karten: 13 gestartet, 5 fertig von 32"
    )
    with pytest.raises(ValueError, match="Karten-Zählung"):
        karten_status(status({"total": -1, "started": 13, "finished": 5}))


def test_live_spiele_alias_teilt_adapterzustand():
    import classroom_frontend.classroom_spiele as legacy
    from classroom_frontend.plugin_adapters import live_spiele

    assert legacy is live_spiele


def test_lti_alimporte_und_produktivimporte_zeigen_auf_adapter():
    import classroom_frontend.classroom as classroom
    import classroom_frontend.classroom_deeplink as deeplink_alias
    import classroom_frontend.classroom_nrps as nrps_alias
    from classroom_frontend.plugin_adapters.lti import classroom as adapter
    from classroom_frontend.plugin_adapters.lti import deeplink, nrps

    assert nrps_alias is nrps
    assert deeplink_alias is deeplink
    assert classroom.lti_join is adapter.lti_join
    assert classroom.lti_auftrag_id is adapter.lti_auftrag_id
    assert classroom.deep_link_page is deeplink.deep_link_page
