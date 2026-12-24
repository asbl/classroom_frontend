"""Schnittstelle der mitgelieferten und externen Plugins sowie die Grenze zum Kern."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

import classroom_frontend
from classroom_frontend import erweiterungen
from classroom_frontend.main import create_app
from classroom_core.config import Settings
from fastapi.testclient import TestClient
from test_ansichten import _catalog, _create, _login, _publish, _publish_view, classroom  # noqa: F401  Fixture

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
    ("lernstand", "/classroom/gruppen/{gid}/erhebungen", ("/erhebungen", "/classroom/lernstand/")),
    ("kursplanung", "/classroom/kurse", ("/classroom/kurse", "H5P-Lernstände")),
])
def test_plugin_laesst_sich_einzeln_abschalten(classroom, monkeypatch, name, pfad, spuren):  # noqa: F811
    build = classroom / "lernstand-build"
    build.mkdir()
    (build / "index.html").write_text("<body></body>")
    (build / "catalog.json").write_text("{}")
    monkeypatch.setenv("OM_LERNSTAND_APP", str(build))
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
            if name == "kursplanung":
                assert ("Testkurs" in html) == aktiv
            assert ("abgeschaltet" in seiten["/classroom/plugins"].text) != aktiv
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
                                       ("lernstand,-lernstand", "an und aus")])
def test_falsche_angaben_verhindern_den_start(classroom, monkeypatch, wert, text):  # noqa: F811
    monkeypatch.setenv("OM_PLUGINS", wert)
    with pytest.raises(RuntimeError, match=text):
        create_app()


def test_kurse_aus_beiden_quellen_auf_einer_seite(classroom, monkeypatch):  # noqa: F811
    _publish(classroom, Settings.from_env(), _catalog("kurs-oop", "Kapitel", kind="course"))

    def register(app, host):
        host.kursquellen.append(lambda owner: [
            host.Kurs("oop", "OOP <H5P>", "2 Kapitel", "Läuft für 5a", "/classroom/fremd/oop"),
            host.Kurs("sql", "SQL <Kurs>", "3 Kapitel", "Nicht gestartet", "/classroom/fremd/sql")])

    monkeypatch.setattr(erweiterungen, "entry_points", lambda group: [
        SimpleNamespace(name="fremd", load=lambda: register, dist=None)])
    monkeypatch.setenv("OM_PLUGINS", "fremd")
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        assert "OOP &lt;H5P&gt;" in client.get("/classroom/kurse").text  # noch ohne eigene Planung
        vid = _create(client, "course", "kurs-oop", "Meine OOP")
        seite = client.get("/classroom/kurse").text
        assert seite.count('class="kl-karte"') == 2 and "OOP &lt;H5P&gt;" not in seite
        assert "Meine OOP" in seite and 'href="/classroom/fremd/oop"' in seite and "Läuft für 5a" in seite
        assert "SQL &lt;Kurs&gt;" in seite and "Noch kein Kurs" not in seite
        dashboard = client.get(f"/classroom/kurse/{vid}").text
        assert 'href="/classroom/fremd/oop"' in dashboard and "fremd/sql" not in dashboard


def test_eingebettetes_classroom_laedt_die_plugins():
    """online-material bindet Classroom im Altbetrieb nur über register_classroom ein."""
    from fastapi import FastAPI
    from classroom_frontend.classroom import register_classroom
    app = FastAPI()
    register_classroom(app)
    assert app.state.erweiterung.abmelden
    assert "/classroom/spiele" in {getattr(r, "path", "") for r in app.routes}
