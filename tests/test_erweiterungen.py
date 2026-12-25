"""Schnittstelle installierter und externer Plugins sowie die Grenze zum Kern."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

import classroom_frontend
from classroom_frontend import erweiterungen
from classroom_frontend.main import create_app
from classroom_core.config import Settings
from fastapi.testclient import TestClient
from support import _catalog, _create, _login, _publish, _publish_view

PAKET = Path(classroom_frontend.__file__).parent
# Module, die allein den Plugins gehören. Der Kern kennt nur erweiterungspunkte.py.
PLUGIN_MODULE = {"plugins", "lernstand_material", "live_spiele", "classroom_spiele", "lernstand", "lernstand_ui", "erhebungen",
                 "foerderung", "foerderbericht", "foerderplaene", "foerdervergleich",
                 "kursuebersicht", "kursdashboard", "h5p_sync"}


def _importe(pfad):
    for knoten in ast.walk(ast.parse(pfad.read_text(encoding="utf-8"))):
        if isinstance(knoten, ast.ImportFrom) and (knoten.level or (knoten.module or "").startswith("classroom_frontend")):
            yield from (knoten.module or "").split(".")
            yield from (alias.name for alias in knoten.names)
        elif isinstance(knoten, ast.Import):
            yield from (teil for alias in knoten.names if alias.name.startswith("classroom_frontend")
                        for teil in alias.name.split("."))


def test_kern_importiert_keine_plugin_module():
    verstoesse = {}
    for pfad in PAKET.rglob("*.py"):
        if pfad.stem in PLUGIN_MODULE or pfad.parent.name == "plugins":
            continue
        if treffer := PLUGIN_MODULE & set(_importe(pfad)):
            verstoesse[str(pfad.relative_to(PAKET))] = sorted(treffer)
    assert not verstoesse


def _seiten(client, gid):
    return {pfad: client.get(pfad, follow_redirects=False) for pfad in (
        "/classroom", f"/classroom/gruppen/{gid}", "/classroom/plugins", "/classroom/ansichten")}


@pytest.mark.parametrize("name,pfad,spuren", [
    ("live-spiele", "/classroom/spiele", ("/classroom/spiele",)),
])
def test_plugin_laesst_sich_einzeln_abschalten(classroom, monkeypatch, name, pfad, spuren):  # noqa: F811
    _publish(classroom, Settings.from_env(), _catalog("kurs-test", "Kapitel", kind="course"))
    gid, vid = 1, None
    for schalter in ("", "-" + name):
        monkeypatch.setenv("OM_PLUGINS", schalter)
        with TestClient(create_app(), base_url="https://classroom.example.org") as client:
            _login(client)
            db = client.app.state.db
            if vid is None:
                assert client.post("/classroom/gruppen", data={"name": "5a"}).is_success
                vid = _create(client, "course", "kurs-test", "Testkurs")
                _publish_view(client, "course", vid)
                assert client.post(f"/classroom/gruppen/{gid}", data={"aktion": "verbinden", "id": vid}).is_success
            seiten = _seiten(client, gid)
            assert all(r.status_code == 200 for r in seiten.values()), {k: r.status_code for k, r in seiten.items()}
            html = "".join(r.text for r in seiten.values())
            ziel = client.get(pfad.format(gid=gid))
            aktiv = not schalter
            assert ziel.status_code == (200 if aktiv else 404)
            for spur in spuren:
                assert (spur in html) == aktiv, spur
            plugin_titel = erweiterungen.STANDARD[name][0]
            plugin_karte = next(
                karte for karte in seiten["/classroom/plugins"].text.split("<article class='pl-karte'>")
                if f"<h3>{plugin_titel}</h3>" in karte
            )
            assert ("abgeschaltet" in plugin_karte) != aktiv
            # Daten bleiben unabhängig vom Schalter erhalten.
            assert db.execute("SELECT 1 FROM classroom_views WHERE id=?", (vid,)).fetchone()
            assert client.post("/classroom/logout", follow_redirects=False).status_code == 303


def test_externes_plugin_ersetzt_menueziel(classroom, monkeypatch):  # noqa: F811
    def register(app, host):
        host.menue["course"] = "/classroom/fremd"

        @app.get("/classroom/fremd")
        async def fremd():
            return "fremd"

    paket = SimpleNamespace(name="fremdpaket", version="1.2")
    monkeypatch.setattr(erweiterungen, "entry_points", lambda group: [
        SimpleNamespace(name="fremd", load=lambda: register, dist=paket)])
    monkeypatch.setenv("OM_PLUGINS", "fremd,-kursplanung")
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        seite = client.get("/classroom/plugins").text
        assert "href='/classroom/fremd'" in seite and "Paket fremdpaket 1.2" in seite
        assert client.get("/classroom/fremd").json() == "fremd"


@pytest.mark.parametrize("wert,text", [("gibtsnicht", "Unbekannte"), ("-gibtsnicht", "Unbekannte"),
                                       ("live-spiele,-live-spiele", "an und aus")])
def test_falsche_angaben_verhindern_den_start(classroom, monkeypatch, wert, text):  # noqa: F811
    monkeypatch.setenv("OM_PLUGINS", wert)
    with pytest.raises(RuntimeError, match=text):
        create_app()


def test_eingebettetes_classroom_laedt_die_plugins():
    """online-material bindet Classroom im Altbetrieb nur über register_classroom ein."""
    from fastapi import FastAPI
    from classroom_frontend.classroom import register_classroom
    app = FastAPI()
    register_classroom(app)
    assert app.state.erweiterung.abmelden
    assert "/classroom/spiele" in {getattr(r, "path", "") for r in app.routes}


def test_host_und_plugin_fassade_sind_nutzbar(classroom):
    from classroom_frontend import plugin_api

    app = create_app()
    host = app.state.erweiterung
    assert host.navigation("course").startswith("<nav")
    assert plugin_api.positionswert({"klasse": "klasse-05", "stunde": "std", "set": "s1"}) == "klasse-05|std|s1"
    assert plugin_api.anker("position").startswith("uebung-")
