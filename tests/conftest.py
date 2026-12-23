import pytest

from classroom_core import lernstand5


@pytest.fixture(autouse=True)
def feste_schuljahresgrenze(request, monkeypatch):
    """Ältere Beispieldaten sollen nicht durch den Schuljahreswechsel verschwinden."""
    if "echtes_schuljahr" not in request.node.name:
        monkeypatch.setattr(lernstand5, "schuljahresbeginn", lambda heute: "2000-08-01")
