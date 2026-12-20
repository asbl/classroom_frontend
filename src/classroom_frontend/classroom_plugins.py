"""Plugin-Marketplace im Classroom (Protokoll classroom.plugin/1, siehe classroom_core.plugins).

- GET  /classroom/plugins            — installierte Plugins mit Live-Status (jede eingeloggte
                                       Lehrkraft); Admins sehen zusätzlich das optionale
                                       Plugin-Verzeichnis, den Installationsdialog und
                                       Entfernen-Knöpfe.
- POST /classroom/plugins/installieren — nur Admins: Manifest-URL + API-Token; der Server
                                       lädt und prüft das Manifest (Protokoll, gleiche
                                       Herkunft, SSRF-Schutz) und speichert die Instanz.
- POST /classroom/plugins/entfernen    — nur Admins.
- GET  /classroom/plugins/{id}/overview — Kartenfortschritt für angemeldete Lehrkräfte.

Das API-Token wird niemals in HTML ausgegeben; der Live-Status wird serverseitig mit
dem verschlüsselt gespeicherten Token beim entfernten Plugin abgefragt.
"""

from __future__ import annotations

import asyncio
import html
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from classroom_core import plugins as core
from classroom_core.plugins import PluginFehler

from .classroom_konten import _cr_page, _cr_require, _cr_user, _lehrer


def _admin(app, request) -> bool:
    account = _lehrer(app.state.db, _cr_user(request, app) or "")
    return bool(account and account["aktiv"] and account["rolle"] == "admin")


def _status_text(status) -> str:
    """Generische Status-Anzeige: Name/Version, Karten-Zählung falls vorhanden,
    dazu plugin-eigene Zusatzfelder (skalare Werte und flache Dicts/Listen)."""
    teile = [f"{html.escape(status.name)} {html.escape(status.version)}"]
    if status.cards:
        k = status.cards
        teile.append(f"Karten: {k.started} gestartet, {k.finished} fertig von {k.total}")
    for schluessel, wert in (status.model_extra or {}).items():
        if isinstance(wert, (str, int, float, bool)):
            teile.append(f"{html.escape(str(schluessel))}: {html.escape(str(wert))}")
        elif isinstance(wert, dict):
            klein = {k: v for k, v in wert.items() if isinstance(v, (str, int, float, bool))}
            if klein:
                teile.append(html.escape(", ".join(f"{k}={v}" for k, v in klein.items())))
        elif isinstance(wert, list):
            teile.append(html.escape(", ".join(str(v) for v in wert[:8])))
    return " · ".join(teile)


async def _status_fuer(app, eintrag: dict) -> tuple[str, str]:
    """(Text, CSS-Klasse) für den Live-Status einer installierten Instanz."""
    settings = app.state.settings
    try:
        token = await asyncio.to_thread(core.token_fuer, app.state.db, settings, eintrag["id"])
        status = await asyncio.to_thread(
            core.status_laden, eintrag["api_base"], token,
            allow_private=settings.plugin_allow_private)
        return (f"erreichbar · {_status_text(status)}", "hinweis")
    except (PluginFehler, ValueError) as exc:
        return (f"nicht erreichbar ({html.escape(str(exc))})", "fehler")


async def _verzeichnis(app) -> tuple[list[dict], str]:
    """Optionales Plugin-Verzeichnis (JSON-Feed aus OM_PLUGIN_DIRECTORY_URL)."""
    url = app.state.settings.plugin_directory_url
    if not url:
        return [], ""
    try:
        roh = await asyncio.to_thread(core.hole_json, url,
                                     allow_private=app.state.settings.plugin_allow_private)
        eintraege = roh.get("plugins")
        if not isinstance(eintraege, list):
            raise PluginFehler("Verzeichnis ohne plugins-Liste.")
        out = []
        for e in eintraege:
            if isinstance(e, dict) and isinstance(e.get("manifest_url"), str):
                out.append({"name": str(e.get("name") or e["manifest_url"]),
                            "description": str(e.get("description") or ""),
                            "manifest_url": e["manifest_url"]})
        return out, ""
    except (PluginFehler, ValueError) as exc:
        return [], f"Plugin-Verzeichnis nicht erreichbar: {html.escape(str(exc))}"


def _install_form(manifest_url: str = "", kompakt: bool = False) -> str:
    versteckt = (f"<input type='hidden' name='manifest_url' value='{html.escape(manifest_url, quote=True)}'>"
                 if kompakt else
                 "<label><span>Manifest-URL</span>"
                 "<input name='manifest_url' type='url' required placeholder='https://plugin.example.org/.well-known/classroom-plugin.json'>"
                 "</label>")
    return (f"<form method='post' action='/classroom/plugins/installieren' class='inline'>"
            f"{versteckt}"
            "<label><span>API-Token</span>"
            "<input name='token' type='password' required autocomplete='off' "
            "placeholder='Bearer-Token des Plugins'></label>"
            "<button type='submit'>Installieren</button></form>")


async def plugins_page(request: Request, app, meldung: str = "", fehler: str = "") -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    meldung = meldung or str(request.query_params.get("meldung") or "")
    ist_admin = _admin(app, request)
    installiert = await asyncio.to_thread(core.laden, app.state.db)

    zeilen = []
    if installiert:
        statusse = await asyncio.gather(*(_status_fuer(app, e) for e in installiert))
        for eintrag, (status_text, klasse) in zip(installiert, statusse):
            aktionen = ""
            if "overview" in eintrag["capabilities"]:
                aktionen += (f"<a href='/classroom/plugins/{quote(eintrag['id'])}/overview'>"
                             "Kartenübersicht</a> ")
            if "launch" in eintrag.get("capabilities", ()):
                # Jede eingeloggte Lehrkraft darf launch-fähige Plugins starten.
                aktionen += (f"<form method='post' class='inline' "
                             f"action='/classroom/plugins/{quote(eintrag['id'])}/start'>"
                             "<button type='submit'>Starten</button></form>")
            if ist_admin:
                aktionen += (f"<form method='post' action='/classroom/plugins/entfernen' class='inline'>"
                             f"<input type='hidden' name='plugin_id' value='{html.escape(eintrag['id'], quote=True)}'>"
                             "<button type='submit'>Entfernen</button></form>")
            zeilen.append(
                f"<tr><td><strong>{html.escape(eintrag['name'])}</strong><br>"
                f"<span class='kmeta'>{html.escape(eintrag['id'])} · Version {html.escape(eintrag['version'])}</span></td>"
                f"<td class='{klasse}'>{status_text}</td>"
                f"<td><a href='{html.escape(eintrag['join_url'], quote=True)}' rel='noopener'>Öffnen</a></td>"
                f"<td>{aktionen}</td></tr>")
    tabelle = ("<table><tr><th>Plugin</th><th>Status</th><th>Beitritt</th><th></th></tr>"
               + "".join(zeilen) + "</table>") if zeilen else "<p>Noch keine Plugins installiert.</p>"

    admin_teil = ""
    if ist_admin:
        verzeichnis, verzeichnis_fehler = await _verzeichnis(app)
        directory_html = ""
        if verzeichnis_fehler:
            directory_html = f"<p class='fehler'>{verzeichnis_fehler}</p>"
        elif verzeichnis:
            karten = "".join(
                f"<div class='karte'><h3>{html.escape(e['name'])}</h3>"
                f"<p>{html.escape(e['description'])}</p>"
                f"{_install_form(e['manifest_url'], kompakt=True)}</div>"
                for e in verzeichnis)
            directory_html = "<h2>Verzeichnis</h2>" + karten
        admin_teil = (f"{directory_html}"
                      "<h2>Plugin installieren</h2>"
                      "<p class='kmeta'>Die Manifest-URL zeigt auf das öffentliche Manifest des Plugins "
                      "(/.well-known/classroom-plugin.json). Das API-Token wird verschlüsselt gespeichert "
                      "und nie angezeigt.</p>"
                      + _install_form())

    meldungen = ""
    if meldung:
        meldungen += f"<div class='karte'><p class='hinweis'>{html.escape(meldung)}</p></div>"
    if fehler:
        meldungen += f"<div class='karte'><p class='fehler'>{html.escape(fehler)}</p></div>"

    inhalt = (f"<h1>Plugin-Marketplace</h1>{meldungen}"
              "<p>Plugins sind eigenständig betriebene Dienste (z. B. eine Dungeonmaster-Instanz) "
              "auf beliebigen Servern. Der Classroom ruft ihren Status über HTTPS ab; der Beitritt "
              "der Schüler:innen läuft über den Öffnen-Link direkt beim Plugin.</p>"
              f"<h2>Installierte Plugins</h2>{tabelle}{admin_teil}")
    return HTMLResponse(_cr_page("Plugins", inhalt, request, app),
                        headers={"Cache-Control": "no-store"})


def _karten_tabelle(karten: list[core.Kartenstand]) -> str:
    if not karten:
        return "<p>Noch keine Karten vorhanden.</p>"
    offen = sum(k.stand == "noch nicht gestartet" for k in karten)
    fertig = sum(k.fertig for k in karten)
    aktiv = len(karten) - offen - fertig
    zeilen = []
    for nummer, karte in enumerate(karten, 1):
        hp = "–" if karte.stand == "noch nicht gestartet" else f"{karte.hp} / {karte.hp_max}"
        zeilen.append(f"<tr><th scope='row'>{nummer}</th><td>{html.escape(karte.gruppe)}</td>"
                      f"<td>{html.escape(karte.stand)}</td><td>{hp}</td></tr>")
    return (f"<p><strong>{len(karten)} Karten</strong> · {offen} noch nicht gestartet · "
            f"{aktiv} im Spiel · {fertig} fertig</p>"
            "<table><caption>Karten in Druckreihenfolge</caption>"
            "<thead><tr><th scope='col'>Karte</th><th scope='col'>Gruppe</th>"
            "<th scope='col'>Fortschritt</th><th scope='col'>Trefferpunkte</th></tr></thead>"
            "<tbody>" + "".join(zeilen) + "</tbody></table>")


async def karten_page(request: Request, app, plugin_id: str) -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    eintrag = await asyncio.to_thread(core.eintrag, app.state.db, plugin_id)
    inhalt = "<p><a href='/classroom/plugins'>Zurück zum Marketplace</a></p>"
    status = 200
    if not eintrag or "overview" not in eintrag["capabilities"]:
        status = 404
        inhalt += "<h1>Keine Kartenübersicht verfügbar</h1>"
    else:
        inhalt += (f"<h1>Kartenübersicht für {html.escape(eintrag['name'])}</h1>"
                   f"<a href='/classroom/plugins/{quote(plugin_id)}/overview'>Aktualisieren</a>")
        settings = app.state.settings
        try:
            token = await asyncio.to_thread(core.token_fuer, app.state.db, settings, plugin_id)
            daten = await asyncio.to_thread(core.uebersicht_laden, eintrag["api_base"], token,
                                            allow_private=settings.plugin_allow_private)
            inhalt += _karten_tabelle(daten.cards)
        except (PluginFehler, ValueError):
            status = 502
            inhalt += ("<p class='fehler'>Die Karten konnten nicht geladen werden. "
                       "Bitte erneut versuchen oder die Plugin-Verbindung prüfen lassen.</p>")
    return HTMLResponse(_cr_page("Kartenübersicht", inhalt, request, app),
                        status_code=status, headers={"Cache-Control": "no-store"})


async def installieren_post(request: Request, app) -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    if not _admin(app, request):
        return HTMLResponse("<p>Nur Admins können Plugins installieren.</p>", status_code=403)
    form = await request.form()
    manifest_url = str(form.get("manifest_url") or "").strip()
    token = str(form.get("token") or "")
    settings = app.state.settings
    try:
        if not manifest_url or not token:
            raise ValueError("Manifest-URL und API-Token sind Pflicht.")
        if len(token) > 500:
            raise ValueError("API-Token ist zu lang.")
        manifest = await asyncio.to_thread(
            core.manifest_laden, manifest_url,
            allow_private=settings.plugin_allow_private)
        if not core.gleiche_herkunft(manifest_url, manifest.api_base, manifest.join_url):
            raise ValueError("Manifest, api_base und join_url müssen dieselbe Herkunft haben.")
        # api_base und join_url ebenfalls gegen die URL-Policy prüfen (SSRF).
        await asyncio.to_thread(core.pruefe_url, manifest.api_base,
                                allow_private=settings.plugin_allow_private)
        await asyncio.to_thread(core.pruefe_url, manifest.join_url,
                                allow_private=settings.plugin_allow_private)
        account = _lehrer(app.state.db, _cr_user(request, app) or "")
        await asyncio.to_thread(core.installieren, app.state.db, settings, manifest,
                                manifest_url, token, account["id"] if account else None)
    except (PluginFehler, ValueError) as exc:
        return await plugins_page(request, app, fehler=f"Installation fehlgeschlagen: {exc}")
    return RedirectResponse("/classroom/plugins?meldung=installiert", status_code=303)


async def entfernen_post(request: Request, app) -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    if not _admin(app, request):
        return HTMLResponse("<p>Nur Admins können Plugins entfernen.</p>", status_code=403)
    form = await request.form()
    plugin_id = str(form.get("plugin_id") or "")
    entfernt = await asyncio.to_thread(core.entfernen, app.state.db, plugin_id)
    meldung = "Plugin entfernt." if entfernt else "Plugin nicht gefunden."
    return RedirectResponse("/classroom/plugins?meldung=" + quote(meldung), status_code=303)


async def start_post(request: Request, app, plugin_id: str, *, optionen: dict | None = None):
    """POST /classroom/plugins/<id>/start: Launch anfordern und Lehrkraft umleiten.

    Jede eingeloggte Lehrkraft darf starten (wie beim bisherigen Spiele-Broker);
    der Launch-Link wurde im Core auf gleiche Herkunft und URL-Policy geprüft.
    """
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    user = _cr_user(request, app) or ""
    eintrag = await asyncio.to_thread(core.eintrag, app.state.db, plugin_id)
    if not eintrag:
        return await plugins_page(request, app, fehler="Plugin nicht installiert.")
    if "launch" not in eintrag["capabilities"]:
        return await plugins_page(request, app,
                                  fehler="Dieses Plugin unterstützt keinen Launch.")
    settings = app.state.settings
    try:
        token = await asyncio.to_thread(core.token_fuer, app.state.db, settings, plugin_id)
        launch = await asyncio.to_thread(
            core.launch_anfordern, eintrag["api_base"], token, user, optionen=optionen,
            allow_private=settings.plugin_allow_private)
    except (PluginFehler, ValueError) as exc:
        return await plugins_page(request, app, fehler=f"Start fehlgeschlagen: {exc}")
    return RedirectResponse(launch.launch_url, status_code=303, headers={"Cache-Control": "no-store"})
