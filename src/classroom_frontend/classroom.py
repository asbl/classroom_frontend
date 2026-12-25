"""Classroom-Engine (Phase 7): Aufträge der Lehrkraft, Beitritt per Code oder LTI.

Angelehnt an GeoGebra Classroom / bettermarks: Die Lehrkraft legt einen Auftrag an
(Titel + Liste von Materialpositionen aus den veröffentlichten Klassen-Manifesten) und
teilt den Beitrittscode (6 Zeichen) oder die Moodle-LTI-Aktivität. Schüler:innen treten
per Code mit frei gewähltem oder per Gruppencode zugewiesenem Kürzel bei oder landen per LTI-Launch im
Auftrag (Pseudonym = bestehendes LTI-HMAC-Pseudonym).

Datenminimierung (Kernanforderung):
- kein Klartext-Code in der DB (nur SHA-256(code + pepper)), Beitrittscode nur 6 Zeichen;
- keine Namen, E-Mails oder Moodle-`sub` — nur Pseudonyme (Code-Modus: selbst gewählt,
  UI weist ausdrücklich darauf hin; LTI: HMAC mit Schuljahres-Salz wie codes.lti_pseudonym);
- Fortschritt wird als Aggregat je (Pseudonym, Position) gespeichert — Status plus
  Zähler, keine Rohantworten aus den Übungen.
- explizit angeforderte Abgaben, Dateien und Rückmeldungen gehören zum Gruppenauftrag
  und werden zusammen mit ihm oder dem Mitglied gelöscht.
- `expires` beendet den Zugang (Default 30 Tage, max. Schuljahresende); gelöscht wird nach `cleanup.loeschdatum`;
  cleanup_expired löscht ihn samt Pseudonymen und Fortschritt, die Lehrkraft kann jederzeit
  manuell löschen.

Der Beitritts-Token ist ein HMAC-signiertes Ticket. Bei Gruppenaufträgen wird die
Sitzungskennung zusätzlich serverseitig geprüft. `cr.<b64url(payload)>.<b64url(hmac)>`.
"""

from __future__ import annotations

from fastapi import Request
from classroom_core.classroom_basis import (
    ClassroomError,
    create_auftrag,
    delete_auftrag,
    generate_join_code,
    hash_join_code,
)
from .classroom_katalog import (
    _katalog_thema,
    katalog_page,
    position_url,
    positionen_aus_text,
)
from .classroom_api import (
    api_auftrag,
    api_beitreten,
    api_fortschritt_get,
    api_fortschritt_put,
)
from .plugin_adapters.lti.classroom import lti_auftrag_id, lti_join
from .classroom_konten import (
    cr_2fa,
    cr_2fa_page,
    cr_einladen,
    cr_einladung_page,
    cr_einladung_post,
    cr_einrichten,
    cr_einrichten_page,
    cr_konto,
    cr_konto_page,
    cr_lehrer_loeschen,
    cr_lehrer_page,
    cr_login,
    cr_login_page,
    cr_logout,
)
from .classroom_auftraege import (
    auftraege_page,
    auftrag_create,
    auftrag_delete,
    auftrag_detail,
    auftrag_export_csv,
    auftrag_player_api,
    auftrag_matrix_json,
    auftrag_rotate,
)
from .classroom_plugins import plugins_page, installieren_post, entfernen_post, aktualisieren_post, start_post, karten_page
from .plugin_adapters.lti.deeplink import deep_link_page  # Core-LTI-Adapter ruft classroom.deep_link_page
from .classroom_zugang import zugang_lehrkraft
from .classroom_ansichten import register_ansichten
from .katalog_material import register_katalog_dateien
from .release_seiten import register_seiten
from .materialkopien import register_kopien
from . import bereichskonten, erweiterungen, kompetenztests


def register_classroom(app) -> None:
    """Routen in main.create_app registrieren (settings stehen erst zur Request-Zeit).
    Schüler-API unter /api/classroom/..., der Lehrkraft-Bereich unabhängig davon unter
    /classroom/... mit eigenem Login (kein Eintrag mehr im material-Dashboard-NAV)."""

    # Zugriffsstufe Lehrkraft (nginx auth_request und Einstiegsseite), siehe classroom_zugang.py
    @app.api_route("/api/zugang/lehrkraft", methods=["GET", "HEAD"])
    async def _zugang_lehrkraft(request: Request):
        return zugang_lehrkraft(request, app)

    @app.post("/api/classroom/beitreten")
    async def _beitreten(request: Request):
        return await api_beitreten(request, app)

    @app.get("/api/classroom/auftrag")
    async def _auftrag(request: Request):
        return await api_auftrag(request, app.state.settings, app.state.db)

    @app.get("/api/classroom/fortschritt")
    async def _fortschritt_get(request: Request):
        return await api_fortschritt_get(request, app.state.settings, app.state.db)

    @app.put("/api/classroom/fortschritt")
    async def _fortschritt_put(request: Request):
        return await api_fortschritt_put(request, app.state.settings, app.state.db)

    # Öffentliche Card-Katalog (auch ausgeloggt) + eigener Lehrkraft-Login.
    # Katalog und Aufträge sind zusammengeführt: /classroom zeigt standardmäßig den Katalog,
    # eingeloggt oben die eigenen Aufträge und [+ Neuer Auftrag für meine Klasse] (?neu=1).
    @app.get("/classroom")
    async def _katalog(request: Request):
        return katalog_page(request, app)

    # Plugin-Marketplace (classroom.plugin/1): installierte entfernte Plugin-Instanzen
    # mit Live-Status; Installation und Entfernung nur für Admins.
    @app.get("/classroom/plugins")
    async def _plugins_get(request: Request):
        return await plugins_page(request, app)

    @app.post("/classroom/plugins/installieren")
    async def _plugins_installieren(request: Request):
        return await installieren_post(request, app)

    @app.post("/classroom/plugins/entfernen")
    async def _plugins_entfernen(request: Request):
        return await entfernen_post(request, app)

    @app.post("/classroom/plugins/aktualisieren")
    async def _plugins_aktualisieren(request: Request):
        return await aktualisieren_post(request, app)

    @app.get("/classroom/plugins/{plugin_id}/overview")
    async def _plugins_karten(request: Request, plugin_id: str):
        return await karten_page(request, app, plugin_id)

    @app.post("/classroom/plugins/{plugin_id}/start")
    async def _plugins_start(request: Request, plugin_id: str):
        return await start_post(request, app, plugin_id)

    @app.get("/classroom/login")
    async def _login_get(request: Request):
        return cr_login_page(request, app)

    @app.post("/classroom/login")
    async def _login_post(request: Request):
        return await cr_login(request, app)

    @app.get("/classroom/konto")
    async def _konto_get(request: Request):
        return cr_konto_page(request, app)

    @app.post("/classroom/konto")
    async def _konto_post(request: Request):
        return await cr_konto(request, app)

    @app.get("/classroom/lehrer")
    async def _lehrer(request: Request):
        return cr_lehrer_page(request, app)

    @app.post("/classroom/lehrer/einladen")
    async def _einladen(request: Request):
        return await cr_einladen(request, app)

    @app.post("/classroom/lehrer/{lehrer_id}/loeschen")
    async def _lehrer_loeschen(request: Request, lehrer_id: int):
        return await cr_lehrer_loeschen(request, app, lehrer_id)

    @app.get("/classroom/einladung/{token}")
    async def _einladung_get(request: Request, token: str):
        return cr_einladung_page(request, app, token)

    @app.post("/classroom/einladung/{token}")
    async def _einladung_post(request: Request, token: str):
        return await cr_einladung_post(request, app, token)

    @app.get("/classroom/2fa")
    async def _2fa_get(request: Request):
        return cr_2fa_page(request, app)

    @app.post("/classroom/2fa")
    async def _2fa_post(request: Request):
        return await cr_2fa(request, app)

    @app.get("/classroom/2fa/einrichten")
    async def _einrichten_get(request: Request):
        return cr_einrichten_page(request, app)

    @app.post("/classroom/2fa/einrichten")
    async def _einrichten_post(request: Request):
        return await cr_einrichten(request, app)

    @app.post("/classroom/logout")
    async def _logout(request: Request):
        return cr_logout(request, app)

    # GET /classroom/auftraege leitet auf die zusammengeführte Ansicht /classroom#auftraege um;
    # POST /classroom/auftraege legt weiterhin einen Auftrag an.
    @app.get("/classroom/auftraege")
    async def _auftraege(request: Request):
        return await auftraege_page(request, app)

    @app.post("/classroom/auftraege")
    async def _auftrag_create(request: Request):
        return await auftrag_create(request, app)

    @app.get("/classroom/auftraege/{auftrag_id}")
    async def _detail(request: Request, auftrag_id: int):
        return auftrag_detail(request, app, auftrag_id)

    @app.get("/classroom/auftraege/{auftrag_id}/matrix.json")
    async def _matrix_json(request: Request, auftrag_id: int):
        return auftrag_matrix_json(request, app, auftrag_id)

    @app.get("/classroom/auftraege/{auftrag_id}/export.csv")
    async def _export(request: Request, auftrag_id: int):
        return auftrag_export_csv(request, app, auftrag_id)

    @app.get("/classroom/api/player/{auftrag_id}")
    async def _player_api(request: Request, auftrag_id: int):
        return auftrag_player_api(request, app, auftrag_id)

    @app.post("/classroom/auftraege/{auftrag_id}/loeschen")
    async def _delete(request: Request, auftrag_id: int):
        return await auftrag_delete(request, app, auftrag_id)

    @app.post("/classroom/auftraege/{auftrag_id}/code-neu")
    async def _rotate(request: Request, auftrag_id: int):
        return await auftrag_rotate(request, app, auftrag_id)

    kompetenztests.registrieren(app)
    bereichskonten.registrieren(app)
    register_ansichten(app, "material")
    register_seiten(app)
    register_katalog_dateien(app)
    register_kopien(app)
    from .arbeitsblattkopien import register_blaetter
    register_blaetter(app)
    from .lerngruppen import registrieren
    registrieren(app)
    from . import diagnose_seiten
    diagnose_seiten.registrieren(app)
    from . import rueckmeldungen
    rueckmeldungen.registrieren(app)
    erweiterungen.laden(app)
