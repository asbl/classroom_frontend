"""Live-Spiele: Beitrittsseite und Raumstart. Den Spiele-Dienst selbst bindet der Marketplace an."""
from fastapi import Request

from ..plugin_adapters.live_spiele import spiele_page, spiele_start


def _abmelden(antwort) -> None:
    antwort.delete_cookie("fern_admin", path="/spiele", secure=True, httponly=True, samesite="lax")


def register(app, host) -> None:
    host.menue["spiele"] = "/classroom/spiele"
    host.abmelden.append(_abmelden)

    @app.get("/classroom/spiele")
    async def _spiele_get(request: Request):
        return spiele_page(request, app)

    @app.post("/classroom/spiele/start")
    async def _spiele_start(request: Request):
        return await spiele_start(request, app)
