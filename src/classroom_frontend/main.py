"""Standalone Classroom ASGI application."""

import os
import re
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from classroom_core import security, teacher
from classroom_core.config import Settings
from classroom_core.lti import register_lti
from classroom_core.routes import register_learning_routes
from classroom_core.runtime import learning_lifespan
from .lerngruppen import alle_freigeben
from . import classroom
from .katalog_material import app_route
from .material_domain import register_domain
from .schuelerportal import fehlerseite

PACKAGE = Path(__file__).parent


class _ClassStaticFiles(StaticFiles):
    """Sperrt Quellen und das private Testverzeichnis auch bei normalisierten Pfadvarianten."""

    def lookup_path(self, path: str):
        full_path, stat_result = super().lookup_path(path)
        if full_path:
            try:
                private = (Path(self.directory) / "tests").resolve()
                ziel = Path(full_path).resolve()
                if (ziel.is_relative_to(private) or ziel.suffix.lower() == ".qmd"
                        or ziel.name.lower().endswith(".render.zip")):
                    return "", None
            except (OSError, RuntimeError):
                return "", None
        return full_path, stat_result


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
        alle_freigeben(app.state.db)
        for starten in app.state.erweiterung.start:
            starten(app.state.db)
        async with AsyncExitStack() as dienste:
            for dienst in app.state.erweiterung.lebensdauer:
                await dienste.enter_async_context(dienst(app))
            yield


def create_app():
    settings = settings_from_env()
    app = FastAPI(title='Classroom', lifespan=lifespan)
    app.state.settings = settings
    app.add_exception_handler(HTTPException, fehlerseite)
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
        return teacher.api_statistik(request, app, fuer_classroom=True)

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
        app_route(app, folder.name)      # vor dem Verzeichnis, damit Lernapps immer in der Sandbox laufen
        app.mount('/' + folder.name, _ClassStaticFiles(directory=folder))
    app.mount('/', StaticFiles(directory=PACKAGE / 'static'))
    return app
