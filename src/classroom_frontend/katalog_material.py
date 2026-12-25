"""Arbeitsblätter, Folien und Vorschaubilder des Katalogs.

Klassen mit Release haben keine gültigen Dateien im Webroot. Bilder und Druckfassungen kommen
deshalb über `/classroom/katalog-datei/`, ihre Lernapps über die bisherige Adresse
`/klasse-…/apps/<name>.html` aus dem aktiven Release. Vorschaubilder und Lernapps sind öffentlich
wie der Katalog, Material nur für Lehrkräfte.
"""

import html
import mimetypes
import re
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from classroom_core.catalog import CatalogReader, webroot_reader
from classroom_core.catalog.release import ReleaseError, release_reader
from classroom_core.catalog.schema_v1 import KLASSE_RE
from classroom_core.view_releases import _selection, read_artifact

from .arbeitsblattkopien import kopierbar
from .classroom_konten import _cr_require
from .release_seiten import _fehlt, _material
from .unterricht import leselink

DATEI = "/classroom/katalog-datei/"
_BILDER = (".jpg", ".jpeg", ".png", ".webp")
_APP = re.compile(r"[a-z0-9_]+\.html")
# Lernapps laufen in einer Sandbox ohne eigene Herkunft: Fehler in einer App erreichen weder die Anmeldung der
# Lehrkraft noch das Ticket des Kindes. Ergebnisse gehen nur als Nachricht an den umgebenden Auftrag.
_APP_KOPF = {
    "Content-Security-Policy": ("sandbox allow-scripts allow-forms allow-modals allow-popups allow-downloads; "
                                "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; "
                                "img-src 'self' data: blob:; font-src data:; media-src blob: data:; "
                                "connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"),
    "Permissions-Policy": "camera=(), geolocation=(), microphone=*",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}
# Hängt sich an die Mathe- und Informatik-Engines. Es gehen nur Zählwerte und Fehlerkennungen hinaus, nie Antworten.
_APP_BRUECKE = b"""<script>
if (parent !== window) for (const engine of [window.LA, window.IA]) {
  if (!engine?.ext?.register) continue;
  parent.postMessage({type: 'classroom-bereit'}, location.origin);
  engine.ext.register({name: 'classroom', round({total, correct, withHelp}, context) {
    const eintraege = (context?.round?.entries ?? context?.shell?.round?.entries ?? []).slice(0, 1000).map(e => ({
      rep: Boolean(e.rep), ok: Boolean(e.ok), hint: Boolean(e.hint), ms: e.ms,
      err: (Array.isArray(e.err) ? e.err.slice(0, 10) : []).filter(c => /^[A-Z][A-Z0-9_]{0,39}$/.test(c))}));
    parent.postMessage({type: 'classroom-ergebnis', mathe: engine === window.LA, total, correct,
                        withHelp: withHelp ?? 0, eintraege},
                       location.origin);
  }});
}
</script>"""


def bildadresse(klasse: str, pfad: str) -> str:
    return f"{DATEI}{klasse}/{quote(pfad)}"


def _lokal(pfad) -> str:
    """Pfad innerhalb des Klassenpakets, sonst leer."""
    if not isinstance(pfad, str) or not pfad or "\\" in pfad or pfad.startswith("/"):
        return ""
    teile = urlsplit(pfad)
    if teile.scheme or teile.netloc or teile.query or ".." in pfad.split("/"):
        return ""
    return pfad


def _release(settings, klasse):
    stand = release_reader(settings.release_root).store.state(klasse)["current"]
    if not stand:
        return None
    _, directory, _, selected, _, _, envelope = _selection(settings.release_root, klasse, "material", stand, True)
    return directory, selected, envelope


def _eintraege(settings, klasse, reader):
    """(Stunde, Materialeintrag) aller für den Katalog freigegebenen Materialien einer Klasse."""
    manifest = reader.manifest_v1(klasse) or {}
    stunden = [(stunde, eintrag) for stunde in manifest.get("stunden") or []
               for eintrag in stunde.get("material") or []]
    if klasse in (getattr(settings, "catalog_release_classes", ()) or ()):
        # Sichtbarkeit und Lizenzsperren entscheidet der Release, wie bei den Seiten selbst.
        stand = _release(settings, klasse)
        frei = {e.get("name") for _, e in _material(stand[2].catalog)} if stand else set()
        stunden = [(s, e) for s, e in stunden if e.get("name") in frei]
    return [(s, e) for s, e in stunden if e.get("kind") != "loesung"
            and not e.get("lizenz_gesperrt") and e.get("online") is not False]


def _art(eintrag):
    return {"presentation": "Folien", "worksheet": "Arbeitsblatt"}.get(eintrag.get("kind"), "Dokument")


def _karte(klasse, eintrag, releases):
    titel = html.escape(eintrag.get("titel") or eintrag.get("name") or "Material")
    art = _art(eintrag)
    aktionen = []
    seite = leselink(klasse, eintrag, releases)
    if seite:
        aktionen.append((seite, "Präsentieren" if eintrag.get("kind") == "presentation" else "Lesen"))
    pdf = _lokal(eintrag.get("pdf"))
    if pdf:
        aktionen.append((bildadresse(klasse, pdf), "PDF"))
    if not aktionen:
        return ""
    bild = _lokal(eintrag.get("thumb"))
    bild = (f"<img src='{html.escape(bildadresse(klasse, bild))}' alt='' loading='lazy' decoding='async'>"
            if bild else "<span class='blattbild' aria-hidden='true'></span>")
    links = "".join(f"<a href='{html.escape(href)}' target='_blank' rel='noopener' "
                    f"aria-label='{titel}: {text}'>{text}</a>" for href, text in aktionen)
    if klasse in releases and kopierbar(eintrag):
        links += ("<form method='post' action='/classroom/blaetter'>"
                  f"<input type='hidden' name='klasse' value='{html.escape(klasse)}'>"
                  f"<input type='hidden' name='quelle' value='{html.escape(eintrag['quelle'])}'>"
                  f"<button type='submit' aria-label='{titel}: eigene Kopie bearbeiten'>Kopie bearbeiten</button></form>")
    return (f"<article class='materialkarte' data-art='{art}'><a class='blatt' tabindex='-1' aria-hidden='true' "
            f"href='{html.escape(aktionen[0][0])}' target='_blank' rel='noopener'>{bild}</a>"
            f"<span class='art'>{art}</span><h3>{titel}</h3><span class='kmeta'>Klasse {int(klasse[-2:])}</span>"
            f"<div class='aktionen'>{links}</div></article>")


def material_abschnitt(settings, filters, *, reader: CatalogReader | None = None) -> tuple[str, int]:
    """Abschnitt unter den Übungen und Anzahl seiner Karten."""
    if filters.get("sammlung"):      # Sammlungen kennzeichnen nur App-Karten
        return "", 0
    reader = reader or webroot_reader(settings.webroot)
    releases = getattr(settings, "catalog_release_classes", ()) or ()
    suche = filters.get("q", "").strip().casefold()
    karten = {}
    for klasse in reader.scopes():
        if not KLASSE_RE.fullmatch(klasse) or (filters.get("klasse") and filters["klasse"] != klasse):
            continue
        try:
            eintraege = _eintraege(settings, klasse, reader)
        except (OSError, ReleaseError):
            continue
        for stunde, eintrag in eintraege:
            if filters.get("thema") and filters["thema"] != stunde.get("thema"):
                continue
            if any(filters.get(key) and filters[key] != eintrag.get(key) for key in ("subject", "subtopic")):
                continue
            if suche and suche not in f"{eintrag.get('titel') or eintrag.get('name')} {_art(eintrag)}".casefold():
                continue
            karte = _karte(klasse, eintrag, releases)
            if karte:
                karten[klasse, eintrag.get("name"), eintrag.get("pdf"), eintrag.get("url")] = karte
    if not karten:
        return "", 0
    return ("<section class='materialblock' id='material'><h2>Arbeitsblätter und Folien</h2>"
            f"<div class='materialkarten'>{''.join(karten.values())}</div></section>"), len(karten)


def _datei(settings, klasse: str, pfad: str, oeffentlich: bool) -> bytes | None:
    reader = webroot_reader(settings.webroot)
    im_release = klasse in (getattr(settings, "catalog_release_classes", ()) or ())
    if not oeffentlich:
        if im_release:
            from classroom_core.catalog import classroom_reader
            reader = classroom_reader(settings)
        erlaubt = {e.get(feld) for _, e in _eintraege(settings, klasse, reader) for feld in ("pdf", "thumb")}
        if pfad not in erlaubt:
            return None
    if im_release:
        stand = _release(settings, klasse)
        href = f"{klasse}/{pfad}"
        if not stand or href not in stand[2].artifacts:
            return None
        return read_artifact(stand[0], stand[1], href, stand[2].artifacts[href])
    wurzel = (Path(settings.webroot) / klasse).resolve()
    datei = (wurzel / pfad).resolve()
    if not datei.is_relative_to(wurzel) or not datei.is_file():
        return None
    return datei.read_bytes()


def app_route(app, klasse: str) -> None:
    """Muss vor dem statischen Webroot registriert sein, damit der Release Vorrang hat."""
    @app.get(f"/{klasse}/apps/{{name}}.html")
    async def _lernapp(name: str):
        datei = name + ".html"
        if not _APP.fullmatch(datei):
            return _fehlt()
        try:
            data = await run_in_threadpool(_datei, app.state.settings, klasse, f"apps/{datei}", True)
        except (OSError, ValueError, ReleaseError):
            return _fehlt()
        if data is None:
            return _fehlt()
        return Response(data + _APP_BRUECKE, media_type="text/html; charset=utf-8", headers=_APP_KOPF)


def register_katalog_dateien(app) -> None:
    settings = getattr(app.state, "settings", None)      # eingebettet: erst später gesetzt
    if settings is not None and settings.product == "classroom":
        for klasse in getattr(settings, "catalog_release_classes", ()) or ():
            app_route(app, klasse)

    @app.get(DATEI + "{klasse}/{pfad:path}")
    async def _katalog_datei(request: Request, klasse: str, pfad: str):
        settings = app.state.settings
        if settings.product != "classroom" or not KLASSE_RE.fullmatch(klasse) or not _lokal(pfad):
            return _fehlt()
        endung = PurePosixPath(pfad).suffix.lower()
        oeffentlich = pfad.startswith("apps/vorschau/") and endung in _BILDER
        if not oeffentlich:
            if endung not in _BILDER + (".pdf",):
                return _fehlt()
            abgelehnt = _cr_require(request, app)
            if abgelehnt:
                return abgelehnt
        try:
            data = await run_in_threadpool(_datei, settings, klasse, pfad, oeffentlich)
        except (OSError, ValueError, ReleaseError):
            return _fehlt()
        if data is None:
            return _fehlt()
        return Response(data, media_type=mimetypes.guess_type(pfad)[0] or "application/octet-stream", headers={
            "Cache-Control": f"{'public' if oeffentlich else 'private'}, max-age=3600",
            "X-Content-Type-Options": "nosniff"})
