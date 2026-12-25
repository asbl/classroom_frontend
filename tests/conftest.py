"""Gemeinsame Testvorbereitung."""

import bcrypt
import pytest
from fastapi.testclient import TestClient

from classroom_frontend.main import create_app
from support import B, _login, provision_classroom

# Volle bcrypt-Stärke kostet je Konto oder Anmeldung ~0,25 s und war der größte Teil der
# Testlaufzeit. Nur in Tests gilt die kleinste Stufe; der Anwendungscode bleibt unverändert.
_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda rounds=4, prefix=b"2b": _gensalt(4, prefix)


@pytest.fixture
def classroom(tmp_path, monkeypatch):
    return provision_classroom(tmp_path, monkeypatch)


@pytest.fixture
def classroom_fresh(tmp_path, monkeypatch):
    return provision_classroom(tmp_path, monkeypatch, owner=False, base_url=None)


@pytest.fixture
def player_classroom(tmp_path, monkeypatch):
    return provision_classroom(tmp_path, monkeypatch, owner=False, base_url=None, webroot=True)


@pytest.fixture
def gruppe(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        for name in ("6a", "6b"):
            assert client.post("/classroom/gruppen", data={"name": name}).is_success
        cards = client.post(B, data={"aktion": "hinzufuegen", "kuerzel": "Igel\nFuchs"})
        import re
        codes = re.findall(r"<code>([A-Z0-9-]+)</code>", cards.text)
        assert len(codes) == 2
        yield client, codes
