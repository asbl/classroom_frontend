"""Plugin-Marketplace im Classroom (Protokoll classroom.plugin/1, siehe classroom_core.plugins).

- GET  /classroom/plugins            — installierte Plugins mit Live-Status (jede eingeloggte
                                       Lehrkraft); Admins sehen zusätzlich das optionale
                                       Plugin-Verzeichnis, den Installationsdialog und
                                       Entfernen-Knöpfe.
- POST /classroom/plugins/installieren — nur Admins: Manifest-URL + API-Token; der Server
                                       lädt und prüft das Manifest (Protokoll, gleiche
                                       Herkunft, SSRF-Schutz) und speichert die Instanz.
- POST /classroom/plugins/entfernen    — nur Admins.
- POST /classroom/plugins/aktualisieren — nur Admins: Manifest neu einlesen, Token bleibt.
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

FAEHIGKEITEN = {"status": "Status", "overview": "Kartenübersicht", "launch": "Start aus dem Classroom"}


def _admin(app, request) -> bool:
    account = _lehrer(app.state.db, _cr_user(request, app) or "")
    return bool(account and account["aktiv"] and account["rolle"] == "admin")


def _a(text: str) -> str:
    return html.escape(str(text), quote=True)


def _liste(paare) -> str:
    return "<dl class='pl-daten'>" + "".join(f"<dt>{_a(k)}</dt><dd>{v}</dd>" for k, v in paare) + "</dl>"


def _repository(url: str) -> str:
    if not url:
        return "<span class='kmeta'>nicht angegeben</span>"
    kurz = url.removeprefix("https://").removeprefix("github.com/")
    return f"<a href='{_a(url)}' rel='noopener noreferrer'>{_a(kurz)}</a>"


def _zusatzwerte(status) -> str:
    """Plugin-eigene Felder eines Dienstes ohne eigenen Adapter."""
    paare = []
    for schluessel, wert in (status.model_extra or {}).items():
        if isinstance(wert, (str, int, float, bool)):
            paare.append((schluessel, _a(wert)))
        elif isinstance(wert, dict):
            klein = ", ".join(f"{k}={v}" for k, v in wert.items() if isinstance(v, (str, int, float, bool)))
            if klein:
                paare.append((schluessel, _a(klein)))
        elif isinstance(wert, list):
            paare.append((schluessel, _a(", ".join(str(v) for v in wert[:8]))))
    return _liste(paare) if paare else ""


def _karten_adapter(plugin_id: str):
    fachadapter = core.adapter(plugin_id)
    return fachadapter if hasattr(fachadapter, "karten_tabelle") else None


def _kennzahlen(plugin_id: str, status) -> str:
    fachadapter = core.adapter(plugin_id)
    if not hasattr(fachadapter, "kennzahlen"):
        return _zusatzwerte(status)
    daten = fachadapter.kennzahlen(status)
    if not daten:
        return ""
    werte, anteile = daten
    zahlen = "".join(f"<div><b>{wert}</b> <span class='kmeta'>{_a(name)}</span></div>" for name, wert in werte)
    # SVG-Attribute statt style: Die CSP erlaubt keine Inline-Styles.
    fertig, laufend = (round(anteil * 100, 2) for anteil in anteile)
    return (f"<div class='pl-zahlen'>{zahlen}</div>"
            "<svg class='pl-balken' viewBox='0 0 100 1' preserveAspectRatio='none' aria-hidden='true'>"
            f"<rect class='fertig' width='{fertig}' height='1'/>"
            f"<rect class='laufend' x='{fertig}' width='{laufend}' height='1'/></svg>")


async def _status_fuer(app, eintrag: dict):
    """(Status, Kennzahlen-HTML, Fehlertext) einer verbundenen Instanz."""
    settings = app.state.settings
    try:
        token = await asyncio.to_thread(core.token_fuer, app.state.db, settings, eintrag["id"])
        status = await asyncio.to_thread(
            core.status_laden, eintrag["api_base"], token, plugin_id=eintrag["id"],
            allow_private=settings.plugin_allow_private)
        return status, _kennzahlen(eintrag["id"], status), ""
    except (PluginFehler, ValueError) as exc:
        return None, "", str(exc)


def _knopf_formular(aktion: str, plugin_id: str, text: str, klasse: str = "") -> str:
    return (f"<form method='post' action='/classroom/plugins/{aktion}' class='inline'>"
            f"<input type='hidden' name='plugin_id' value='{_a(plugin_id)}'>"
            f"<button type='submit'{klasse}>{text}</button></form>")


def _dienst(eintrag: dict, abruf, ist_admin: bool) -> str:
    status, kennzahlen, fehler = abruf
    pid = eintrag["id"]
    pille = ("<span class='pl-pille an'>erreichbar</span>" if status
             else "<span class='pl-pille stoerung'>nicht erreichbar</span>")
    meldung = f"<p class='fehler'>{_a(fehler)}</p>" if fehler else ""
    if ist_admin and status and status.version != eintrag["version"]:
        meldung += (f"<p class='pl-warnung'>Der Dienst meldet Version {_a(status.version)}, im Manifest "
                    f"stand beim Einlesen {_a(eintrag['version'])}.</p>")
    paare = [("Kennung", _a(pid)), ("Version", _a(status.version if status else eintrag["version"])),
             ("Adresse", _a(eintrag["join_url"])), ("Protokoll", core.PROTOCOL),
             ("Fähigkeiten", _a(", ".join(FAEHIGKEITEN.get(c, c) for c in sorted(eintrag["capabilities"])))),
             ("Repository", _repository(eintrag["repository"]))]
    verwalten = ""
    if ist_admin:
        verwalten = ("<p>" + _knopf_formular("aktualisieren", pid, "Manifest neu einlesen")
                     + _knopf_formular("entfernen", pid, "Dienst entfernen") + "</p>")
    aktionen = f"<a class='knopf' href='{_a(eintrag['join_url'])}' rel='noopener'>Öffnen</a>"
    if ("launch" in eintrag["capabilities"]
            and not getattr(core.adapter(pid), "LAUNCH_UEBER_KARTEN", False)):
        aktionen += (f"<form method='post' class='inline' action='/classroom/plugins/{quote(pid)}/start'>"
                     "<button type='submit'>Starten</button></form>")
    if "overview" in eintrag["capabilities"] and _karten_adapter(pid):
        aktionen += f"<a href='/classroom/plugins/{quote(pid)}/overview'>Kartenübersicht</a>"
    return (f"<article class='pl-karte'><header><h3>{_a(eintrag['name'])}</h3>{pille}</header>"
            f"{meldung}{kennzahlen}"
            f"<details><summary>Verbindung und Quelle</summary>{_liste(paare)}{verwalten}</details>"
            f"<div class='pl-aktionen'>{aktionen}</div></article>")


def _funktion(p, ist_admin: bool) -> str:
    pille = ("<span class='pl-pille'>nicht installiert</span>" if not p.installiert else
             "<span class='pl-pille an'>aktiv</span>" if p.aktiv else
             "<span class='pl-pille'>abgeschaltet</span>")
    paare = [("Zu finden unter", _a(p.ort))] if p.ort else []
    paare.append(("Repository", _repository(p.repository)))
    paket = f"Paket {p.herkunft} {p.version}".strip() if p.herkunft else ""
    if paket:
        paare.append(("Herkunft", _a(paket)))
    fuss = f"<a class='knopf' href='{_a(p.ziel)}'>Öffnen</a>" if p.aktiv and p.ziel else ""
    if ist_admin and p.installiert:
        schalter = (f"-{p.name}" if p.aktiv else p.name) if p.standard else "" if p.aktiv else p.name
        if schalter:
            fuss += (f"<span class='kmeta'>{'Ausschalten' if p.aktiv else 'Einschalten'}: "
                     f"<code>OM_PLUGINS={_a(schalter)}</code></span>")
    beschreibung = f"<p>{_a(p.beschreibung)}</p>" if p.beschreibung else ""
    return (f"<article class='pl-karte'><header><h3>{_a(p.titel)}</h3>{pille}</header>"
            f"{beschreibung}{_liste(paare)}<div class='pl-aktionen'>{fuss}</div></article>")


def _eingebaut(app, ist_admin: bool) -> str:
    """Plugins im selben Prozess; nicht aktive sieht nur die Administration."""
    karten = "".join(_funktion(p, ist_admin) for p in app.state.erweiterung.plugins if p.aktiv or ist_admin)
    if not karten:
        return ""
    hinweis = ("<p class='kmeta'>Die Auswahl steht in der Servereinstellung OM_PLUGINS und gilt ab dem "
               "nächsten Start. Gespeicherte Daten bleiben erhalten.</p>" if ist_admin else "")
    return f"<h2>Funktionen dieses Servers</h2><div class='pl-raster'>{karten}</div>{hinweis}"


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
    versteckt = (f"<input type='hidden' name='manifest_url' value='{_a(manifest_url)}'>"
                 if kompakt else
                 "<label><span>Manifest-URL</span>"
                 "<input name='manifest_url' type='url' required placeholder='https://plugin.example.org/.well-known/classroom-plugin.json'>"
                 "</label>")
    return (f"<form method='post' action='/classroom/plugins/installieren' class='pl-formular'>"
            f"{versteckt}"
            "<label><span>API-Token</span>"
            "<input name='token' type='password' required autocomplete='off' "
            "placeholder='Bearer-Token des Plugins'></label>"
            "<button type='submit'>Verbinden</button></form>")


async def plugins_page(request: Request, app, meldung: str = "", fehler: str = "") -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    meldung = meldung or str(request.query_params.get("meldung") or "")
    ist_admin = _admin(app, request)
    installiert = await asyncio.to_thread(core.laden, app.state.db)
    abrufe = await asyncio.gather(*(_status_fuer(app, e) for e in installiert))
    dienste = "".join(_dienst(e, abruf, ist_admin) for e, abruf in zip(installiert, abrufe))
    dienste = (f"<div class='pl-raster'>{dienste}</div>" if dienste
               else "<p>Noch keine Dienste verbunden.</p>")

    admin_teil = ""
    if ist_admin:
        verzeichnis, verzeichnis_fehler = await _verzeichnis(app)
        directory_html = ""
        if verzeichnis_fehler:
            directory_html = f"<p class='fehler'>{verzeichnis_fehler}</p>"
        elif verzeichnis:
            karten = "".join(
                f"<article class='pl-karte'><h3>{_a(e['name'])}</h3>"
                f"<p>{_a(e['description'])}</p>"
                f"{_install_form(e['manifest_url'], kompakt=True)}</article>"
                for e in verzeichnis)
            directory_html = f"<h2>Verzeichnis</h2><div class='pl-raster'>{karten}</div>"
        admin_teil = (f"{directory_html}"
                      "<h2>Dienst verbinden</h2>"
                      f"<details{'' if installiert and not fehler else ' open'}><summary>Per Manifest-URL</summary>"
                      "<p class='kmeta'>Die Manifest-URL zeigt auf das öffentliche Manifest des Plugins "
                      "(/.well-known/classroom-plugin.json). Das API-Token wird verschlüsselt gespeichert "
                      "und nie angezeigt.</p>"
                      + _install_form() + "</details>")

    meldungen = ""
    if meldung:
        meldungen += f"<div class='karte'><p class='hinweis'>{html.escape(meldung)}</p></div>"
    if fehler:
        meldungen += f"<div class='karte'><p class='fehler'>{html.escape(fehler)}</p></div>"

    inhalt = (f"<h1>Plugins</h1>{meldungen}"
              "<p>Zusatzfunktionen dieses Classrooms und verbundene Dienste.</p>"
              "<h2>Verbundene Dienste</h2>"
              "<p class='kmeta'>Eigenständig betriebene Dienste, über HTTPS angebunden.</p>"
              f"{dienste}{_eingebaut(app, ist_admin)}{admin_teil}")
    return HTMLResponse(_cr_page("Plugins", inhalt, request, app),
                        headers={"Cache-Control": "no-store"})


async def karten_page(request: Request, app, plugin_id: str) -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    eintrag = await asyncio.to_thread(core.eintrag, app.state.db, plugin_id)
    fachadapter = _karten_adapter(plugin_id)
    inhalt = "<p><a href='/classroom/plugins'>Zurück zu den Plugins</a></p>"
    status = 200
    if not eintrag or "overview" not in eintrag["capabilities"] or fachadapter is None:
        status = 404
        inhalt += "<h1>Keine Kartenübersicht verfügbar</h1>"
    else:
        inhalt += (f"<h1>Kartenübersicht für {html.escape(eintrag['name'])}</h1>"
                   f"<a href='/classroom/plugins/{quote(plugin_id)}/overview'>Aktualisieren</a>")
        settings = app.state.settings
        try:
            token = await asyncio.to_thread(core.token_fuer, app.state.db, settings, plugin_id)
            daten = await asyncio.to_thread(core.uebersicht_laden, eintrag["api_base"], token,
                                            plugin_id=plugin_id, allow_private=settings.plugin_allow_private)
            inhalt += fachadapter.karten_tabelle(daten.cards)
        except (PluginFehler, ValueError):
            status = 502
            inhalt += ("<p class='fehler'>Die Karten konnten nicht geladen werden. "
                       "Bitte erneut versuchen oder die Plugin-Verbindung prüfen lassen.</p>")
    return HTMLResponse(_cr_page("Kartenübersicht", inhalt, request, app),
                        status_code=status, headers={"Cache-Control": "no-store"})


async def _manifest_pruefen(app, manifest_url: str):
    """Lädt das Manifest und prüft Herkunft und URL-Policy (SSRF)."""
    privat = app.state.settings.plugin_allow_private
    manifest = await asyncio.to_thread(core.manifest_laden, manifest_url, allow_private=privat)
    if not core.gleiche_herkunft(manifest_url, manifest.api_base, manifest.join_url):
        raise ValueError("Manifest, api_base und join_url müssen dieselbe Herkunft haben.")
    await asyncio.to_thread(core.pruefe_url, manifest.api_base, allow_private=privat)
    await asyncio.to_thread(core.pruefe_url, manifest.join_url, allow_private=privat)
    return manifest


async def aktualisieren_post(request: Request, app) -> HTMLResponse:
    verweis = _cr_require(request, app)
    if verweis is not None:
        return verweis
    if not _admin(app, request):
        return HTMLResponse("<p>Nur Admins können Plugins aktualisieren.</p>", status_code=403)
    plugin_id = str((await request.form()).get("plugin_id") or "")
    eintrag = await asyncio.to_thread(core.eintrag, app.state.db, plugin_id)
    if not eintrag:
        return await plugins_page(request, app, fehler="Plugin nicht gefunden.")
    try:
        manifest = await _manifest_pruefen(app, eintrag["manifest_url"])
        if manifest.id != plugin_id:
            raise ValueError("Das Manifest nennt eine andere Kennung.")
        await asyncio.to_thread(core.manifest_aktualisieren, app.state.db, manifest)
    except (PluginFehler, ValueError) as exc:
        return await plugins_page(request, app, fehler=f"Einlesen fehlgeschlagen: {exc}")
    meldung = f"Manifest neu eingelesen (Version {manifest.version})."
    return RedirectResponse("/classroom/plugins?meldung=" + quote(meldung), status_code=303)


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
        manifest = await _manifest_pruefen(app, manifest_url)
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
    if optionen is None:
        form = await request.form()
        werte = {key: wert for key, wert in form.multi_items() if isinstance(wert, str)}
        optionen = werte or None
    settings = app.state.settings
    try:
        token = await asyncio.to_thread(core.token_fuer, app.state.db, settings, plugin_id)
        launch = await asyncio.to_thread(
            core.launch_anfordern, eintrag["api_base"], token, user, optionen=optionen,
            allow_private=settings.plugin_allow_private)
    except (PluginFehler, ValueError) as exc:
        return await plugins_page(request, app, fehler=f"Start fehlgeschlagen: {exc}")
    return RedirectResponse(launch.launch_url, status_code=303, headers={"Cache-Control": "no-store"})
