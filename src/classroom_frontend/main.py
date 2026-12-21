"""Standalone Classroom ASGI application."""

import os
import re
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, JSONResponse
from classroom_core.lernstatistik import classroom_export
from classroom_core.teacher_auth import _token_ok
from fastapi.staticfiles import StaticFiles

from classroom_core import security
from classroom_core.config import Settings
from classroom_core.lti import register_lti
from classroom_core.plugin_adapters.statistics import statistics_response
from classroom_core.routes import register_learning_routes
from classroom_core.runtime import learning_lifespan
from . import classroom
from .material_domain import register_domain

PACKAGE = Path(__file__).parent


def settings_from_env():
    settings = Settings.from_env()
    if settings.product != 'classroom':
        raise RuntimeError('OM_PRODUCT=classroom erforderlich')
    if not os.environ.get('OM_WEBROOT'):
        settings = replace(settings, webroot=str(PACKAGE / 'demo'))
    return settings


@asynccontextmanager
async def lifespan(app):
    async with learning_lifespan(app):
        if not app.state.db.execute("SELECT 1 FROM classroom_lehrer WHERE aktiv=1 AND rolle='admin'").fetchone():
            raise RuntimeError('Zuerst lokal ein Administratorkonto einrichten')
        yield


def create_app():
    settings = settings_from_env()
    app = FastAPI(title='Classroom', lifespan=lifespan)
    app.state.settings = settings
    register_learning_routes(app)
    register_lti(app, classroom)
    classroom.register_classroom(app)
    # Cookie-Bereich /classroom: Origin-Check (CSRF) für Schreibzugriffe + Security-Header auf HTML
    security.csrf_middleware(app, ("/classroom",))
    security.html_header_middleware(app, ("/classroom",))

    @app.get('/')
    async def index():
        return RedirectResponse('/classroom.html')

    @app.get('/api/health')
    async def health():
        return {'status': 'ok', 'product': settings.product}

    @app.get('/lehrkraft/api/statistik')
    @app.get('/api/classroom/statistik')
    async def statistik(request: Request):
        if not _token_ok(request, settings):
            return JSONResponse({'detail': 'nicht angemeldet'}, status_code=401)
        return statistics_response({'instance': {'product': settings.product, 'base_url': settings.base_url},
                                    'exported': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                    **classroom_export(app.state.db)})

    material_classes = register_domain(app)
    root = Path(settings.webroot).resolve(strict=True)
    database_dir = settings.data_dir.resolve()
    for folder in root.iterdir():
        if folder.name in material_classes:
            continue
        if not re.fullmatch(r'klasse-(?:katalog|\d{2})', folder.name) or not folder.is_dir():
            continue
        if folder.is_symlink() or database_dir.is_relative_to(folder) or folder.is_relative_to(database_dir):
            raise RuntimeError('Inhaltsverzeichnis muss von Datenbank getrennt sein')
        app.mount('/' + folder.name, StaticFiles(directory=folder))
    app.mount('/', StaticFiles(directory=PACKAGE / 'static'))
    return app
