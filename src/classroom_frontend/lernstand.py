"""Förderhefte-App an Lehrkräfte und berechtigte Bereichskonten ausliefern."""

import asyncio
import os
import re
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from . import bereichskonten, lernstand_material

# Kein generischer Dateiserver. Insbesondere keine Quelltexte, Vorlagen aus
# Source Maps oder frei benannte Dateien aus dem Build-Verzeichnis.
_DATEI = re.compile(
    r"favicon\.svg|beispielbrief\.pdf|assets/[A-Za-z0-9_-]+\.(?:js|css|ttf|woff2?)"
)
_HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; worker-src 'self' blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


_BLATT = re.compile(r"materials/(material-[a-f0-9]{24})\.pdf")


def build_verzeichnis() -> Path | None:
    """Gebaute App, im Image unter /app/lernstand."""
    root = Path(os.environ.get("OM_LERNSTAND_APP", "/app/lernstand"))
    if not root.is_absolute():
        return None
    index = root / "index.html"
    return None if index.is_symlink() or not index.is_file() else root


def material():
    root = Path(os.environ.get("OM_LERNSTAND_MATERIAL", ""))
    return lernstand_material.laden(root if root.is_absolute() else None)


def build_datei(root: Path, url: str) -> Path | None:
    if not _DATEI.fullmatch(url):
        return None
    path = root / url
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    return path


async def _materialdatei(datei: str):
    """Katalog, Arbeitsblatt oder Gesamtarchiv; None für alles andere."""
    blatt = _BLATT.fullmatch(datei)
    if datei not in ("catalog.json", "foerdermaterial-komplett.zip") and not blatt:
        return None
    stand = await asyncio.to_thread(material)
    if datei == "catalog.json":
        return JSONResponse(stand.katalog, headers=_HEADERS)
    if blatt:
        path = stand.dateien.get(blatt[1])
        return FileResponse(path, headers=_HEADERS) if path else Response(status_code=404, headers=_HEADERS)
    if not stand.archiv:
        return Response(status_code=404, headers=_HEADERS)
    return Response(stand.archiv, media_type="application/zip", headers=_HEADERS)


def register_lernstand(app) -> None:
    @app.get("/classroom/lernstand/{datei:path}")
    async def lernstand(request: Request, datei: str):
        root = build_verzeichnis()
        if app.state.settings.product != "classroom" or root is None:
            return Response(status_code=404, headers=_HEADERS)
        denied = bereichskonten.verlangen(request, app, "lernstand")
        if denied is not None:
            return denied

        if not datei:
            # Die Vite-App rendert nur innerhalb von #app. Ihre relativen
            # URLs bleiben durch den abschließenden Schrägstrich erhalten.
            page = (root / "index.html").read_text(encoding="utf-8")
            if bereichskonten.konto(request, app, "lernstand"):
                back = ('<nav aria-label="Konto"><form method="post" action="/classroom/logout">'
                        '<button type="submit">Abmelden</button></form></nav>')
            else:
                back = ('<nav aria-label="Classroom"><a href="/classroom">← Zurück zu Classroom</a> · '
                        '<a href="/classroom/gruppen" target="_blank" rel="noopener">'
                        'Ergebnisse in Lerngruppe eintragen ↗</a></nav>')
            # Die Seite darf nur das Abmeldeformular an die eigene Herkunft senden.
            headers = _HEADERS | {"Content-Security-Policy": _HEADERS["Content-Security-Policy"].replace(
                "form-action 'none'", "form-action 'self'"), "Referrer-Policy": "same-origin"}
            return HTMLResponse(page.replace("<body>", "<body>" + back, 1), headers=headers)

        if (antwort := await _materialdatei(datei)) is not None:
            return antwort
        path = build_datei(root, datei)
        if path is None:
            return Response(status_code=404, headers=_HEADERS)
        return FileResponse(path, headers=_HEADERS)
