"""Tests für die ausgelagerten Plugin-Adapter."""

import pytest

from classroom_core.plugin_adapters.dungeonmaster import Kartenstand
from classroom_frontend.plugin_adapters.dungeonmaster import karten_tabelle, kennzahlen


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

    werte, anteile = kennzahlen(status({"total": 32, "started": 13, "finished": 5}))
    assert werte == (("Karten", 32), ("gestartet", 13), ("fertig", 5))
    assert anteile == (5 / 32, 8 / 32)
    with pytest.raises(ValueError):
        kennzahlen(status({"total": -1, "started": 13, "finished": 5}))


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


def test_nrps_laedt_link_und_nextpage_seiten_vollstaendig():
    from types import SimpleNamespace

    from classroom_core.lti_core import pseudonym
    from classroom_frontend.plugin_adapters.lti.nrps import LEARNER_ROLE, NrpsCache

    class Res:
        def __init__(self, payload, headers=None):
            self.status_code = 200
            self._payload = payload
            self.headers = headers or {}

        def json(self):
            return self._payload

    class MockHttp:
        def __init__(self):
            self.calls = []

        def get(self, url, headers=None):
            self.calls.append((url, headers))
            if url.endswith("page=1"):
                return Res({"members": [{"user_id": "1", "roles": [LEARNER_ROLE]}]},
                           {"Link": '<https://moodle.example/members?page=2>; rel="next"'})
            if url.endswith("page=2"):
                return Res({"members": [{"user_id": "2", "roles": [LEARNER_ROLE]}],
                            "nextPage": "https://moodle.example/members?page=3"})
            return Res({"members": [{"user_id": "3", "roles": [LEARNER_ROLE]}]})

    http = MockHttp()
    cache = NrpsCache(client=http)
    cache.token = lambda settings, platform: "token"
    settings = SimpleNamespace(lti_salt=lambda year: "salt")
    platform = SimpleNamespace(issuer="https://issuer.example")

    result = cache.lerne_pseudonyme(
        settings, platform, memberships_url="https://moodle.example/members?page=1",
        deployment_id="dep", context_id="ctx",
    )

    expected = {
        pseudonym(salt="salt", issuer=platform.issuer, deployment_id="dep",
                  context_id="ctx", subject=str(number))
        for number in (1, 2, 3)
    }
    assert result == frozenset(expected)
    assert [url for url, _ in http.calls] == [
        "https://moodle.example/members?page=1",
        "https://moodle.example/members?page=2",
        "https://moodle.example/members?page=3",
    ]
    assert all(headers["Authorization"] == "Bearer token" for _, headers in http.calls)


def test_nrps_folgt_keiner_fremden_paginierungsorigin():
    from types import SimpleNamespace

    from classroom_frontend.plugin_adapters.lti.nrps import LEARNER_ROLE, NrpsCache

    class Res:
        status_code = 200
        headers = {}

        def json(self):
            return {"members": [{"user_id": "1", "roles": [LEARNER_ROLE]}],
                    "nextPage": "https://evil.example/collect"}

    class MockHttp:
        def __init__(self):
            self.calls = []

        def get(self, url, headers=None):
            self.calls.append(url)
            return Res()

    http = MockHttp()
    cache = NrpsCache(client=http)
    cache.token = lambda settings, platform: "token"
    result = cache.lerne_pseudonyme(
        SimpleNamespace(lti_salt=lambda year: "salt"),
        SimpleNamespace(issuer="https://issuer.example"),
        memberships_url="https://moodle.example/members", deployment_id="dep", context_id="ctx",
    )

    assert result is None
    assert http.calls == ["https://moodle.example/members"]
