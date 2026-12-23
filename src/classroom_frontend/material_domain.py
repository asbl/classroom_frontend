"""Explizit gebundene Materialdomain ohne Zugriff auf den Classroom-Webroot."""

import os
import re
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from starlette.routing import Host

from classroom_core.security import csrf_middleware, html_header_middleware

from .material_lernen import learn_material
from .material_zeitstrahl import material_page
from .release_seiten import inhalt

_ASSETS = ("classroom-zeitstrahl.css", "classroom-lernen.css", "classroom-lernen.js",
           "classroom-test.css", "classroom-test.js")


def bindings_for(raw):
    bindings = {}
    for pair in raw.split(","):
        scope, _, uid = pair.strip().partition("=")
        if (not re.fullmatch(r"klasse-[0-9]{2}", scope) or scope in bindings or uid in bindings.values()
                or not re.fullmatch("[a-f0-9-]{36}", uid) or str(UUID(uid)) != uid):
            raise ValueError("Materialzuordnung muss je Klasse eine eindeutige öffentliche UUID enthalten")
        bindings[scope] = uid
    return bindings


def domain_config(settings):
    host = os.environ.get("OM_MATERIAL_HOST", "").strip().lower()
    raw = os.environ.get("OM_MATERIAL_VIEWS", "").strip()
    if not host and not raw:
        return "", {}
    if (not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}", host)
            or host == urlsplit(settings.base_url).hostname):
        raise ValueError("Eigene Materialdomain ohne Schema oder Pfad erforderlich")
    return host, bindings_for(raw)


def register_domain(app):
    host, bindings = domain_config(app.state.settings)
    if not host:
        return {}

    portal = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    # Der separate Host bekommt ausschließlich seine eigene Origin für Schreibzugriffe.
    portal.state.settings = SimpleNamespace(base_urls=("https://" + host,))
    csrf_middleware(portal, ("/",))
    html_header_middleware(portal, ("/",))

    @portal.get("/")
    @portal.get("/index.html")
    async def index():
        return material_page("", [], learning=True, portal=True)

    @portal.get("/lernen")
    async def overview(request: Request):
        return await learn_material(app, request, None, bindings=bindings)

    @portal.post("/lernen/{operation}/{token}")
    async def action(request: Request, operation: str, token: str):
        return await learn_material(app, request, None, operation, token, bindings=bindings)

    @portal.get("/inhalt/{ticket}/{pfad:path}")
    async def page_content(request: Request, ticket: str, pfad: str):
        return await inhalt(app, request, "/inhalt/", ticket, pfad, portal.state.settings)

    @portal.get("/{asset}")
    async def asset_file(asset: str):
        if asset not in _ASSETS:
            return Response(status_code=404)
        return FileResponse(Path(__file__).parent / "static" / asset)

    app.router.routes.insert(0, Host(host, app=portal))
    return bindings
