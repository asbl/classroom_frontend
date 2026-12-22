"""Zugriffsstufe „Lehrkraft“ für geschützte Dateien (z. B. qmd-Quellen, Folien mit Lösungen).

Lehrkräfte sind ausschließlich angemeldete, aktive Classroom-Konten (auch Lehrkräfte anderer
Schulen mit eigenem Konto); Schüler-Codes, LTI-Lernende und das Material-Passwort zählen nicht.
Eine Stelle für zwei Verbraucher:

* nginx `auth_request /api/zugang/lehrkraft` vor `<klasse>/lehrkraft/` (nur der Statuscode zählt),
* die Einstiegsseite (zeitstrahl.js) blendet Lehrkraft-Links nur bei 200 ein (reiner Komfort).

Vertrag: online-material/docs/material-artefakte.md, Abschnitt „Zugriffsstufen“.
"""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from .classroom_konten import _cr_user, _lehrer

HEADERS = {"Cache-Control": "no-store", "Vary": "Cookie"}


def lehrkraft(request: Request, app) -> dict | None:
    """Angemeldetes, aktives Classroom-Konto oder None."""
    account = _lehrer(app.state.db, _cr_user(request, app) or "")
    if not account or not account["aktiv"]:
        return None
    return {"name": account["username"], "rolle": account["rolle"]}


def zugang_lehrkraft(request: Request, app) -> JSONResponse:
    """GET/HEAD /api/zugang/lehrkraft — 200 mit Kontoname, sonst 401 (ohne Weiterleitung)."""
    konto = lehrkraft(request, app)
    if konto is None:
        return JSONResponse({"lehrkraft": False}, status_code=401, headers=HEADERS)
    return JSONResponse({"lehrkraft": True, "name": konto["name"]}, headers=HEADERS)
