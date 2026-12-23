"""Vertrauenswürdigen Lernstand-Build ausschließlich für Lehrkräfte ausliefern."""

import os
import re
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from .classroom_konten import _cr_require

# Kein generischer Dateiserver. Insbesondere keine Quelltexte, Vorlagen aus
# temp/, Source Maps oder frei benannten PDFs aus dem Projektverzeichnis.
_DATEI = re.compile(
    r"catalog\.json|favicon\.svg|beispielbrief\.pdf|foerdermaterial-komplett\.zip"
    r"|assets/[A-Za-z0-9_-]+\.(?:js|css|ttf|woff2?)"
    r"|materials/material-[a-f0-9]{24}\.pdf"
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


def build_verzeichnis() -> Path | None:
    root = Path(os.environ.get("OM_LERNSTAND_DIR", ""))
    if not root.is_absolute():
        return None
    for name in ("index.html", "catalog.json"):
        path = root / name
        if path.is_symlink() or not path.is_file():
            return None
    return root


def build_datei(root: Path, url: str) -> Path | None:
    if not _DATEI.fullmatch(url):
        return None
    path = root / url
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    return path


def register_lernstand(app) -> None:
    @app.get("/classroom/lernstand/{datei:path}")
    async def lernstand(request: Request, datei: str):
        root = build_verzeichnis()
        if app.state.settings.product != "classroom" or root is None:
            return Response(status_code=404, headers=_HEADERS)
        denied = _cr_require(request, app)
        if denied is not None:
            return denied

        if not datei:
            # Die Vite-App rendert nur innerhalb von #app. Ihre relativen
            # URLs bleiben durch den abschließenden Schrägstrich erhalten.
            page = (root / "index.html").read_text(encoding="utf-8")
            back = ('<nav aria-label="Classroom"><a href="/classroom">← Zurück zu Classroom</a> · '
                    '<a href="/classroom/gruppen" target="_blank" rel="noopener">'
                    'Ergebnisse in Lerngruppe eintragen ↗</a></nav>')
            return HTMLResponse(page.replace("<body>", "<body>" + back, 1), headers=_HEADERS)

        path = build_datei(root, datei)
        if path is None:
            return Response(status_code=404, headers=_HEADERS)
        return FileResponse(path, headers=_HEADERS)
