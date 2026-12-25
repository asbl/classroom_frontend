import hashlib
import json
import os
import re
import zipfile

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.catalog import Catalog
from classroom_core.catalog.release import ReleaseStore
from classroom_core.config import Settings
from classroom_frontend.admin import create_owner
from classroom_frontend.main import create_app

ADMIN_PASSWORT = "Testpasswort-123"
SECRET_KEYS = ("CODE_PEPPER", "TEACHER_PASSWORD_HASH", "PUBLISH_KEY")


@pytest.fixture
def classroom(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("OM_", "LTI_")) or key in SECRET_KEYS or key.endswith("_FILE"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OM_PRODUCT", "classroom")
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OM_BASE_URL", "https://classroom.example.org")
    monkeypatch.setenv("CODE_PEPPER", "test-pepper")
    monkeypatch.setenv("TEACHER_PASSWORD_HASH", "test-hash")
    monkeypatch.setenv("PUBLISH_KEY", "test-key")
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    create_owner(Settings.from_env(), "admin", ADMIN_PASSWORT)
    return tmp_path


def _item(material_id, title, *, kind="worksheet", visibility="public", category="material"):
    return {
        "material_id": material_id,
        "category": category,
        "kind": kind,
        "title": title,
        "visibility": visibility,
        "versions": [{"version": "v1"}],
        "props": {"antwort": "GEHEIM_ANTWORT"},
    }


def _catalog(scope, title, *, kind="lesson"):
    if kind == "course":
        collections = [{
            "collection_id": "course-1",
            "kind": "course",
            "title": title,
            "sections": [{
                "slug": "kapitel-1",
                "title": "Erstes Kapitel",
                "entries": [{
                    "placement_id": "course-1:kapitel-1:a1",
                    "material_id": "h5p:a1",
                    "attrs": {"titel": "Objekte", "url": "GEHEIM.h5p"},
                }],
            }],
        }]
        items = {"h5p:a1": _item("h5p:a1", "Objekte", kind="h5p", category="activity")}
    else:
        collections = [
            {
                "collection_id": "lesson-1",
                "kind": "lesson",
                "title": title,
                "sections": [
                    {
                        "slug": "material",
                        "title": "Material",
                        "entries": [
                            {"placement_id": "p-public", "material_id": "doc:public",
                             "attrs": {"titel": "Öffentliche Übung", "url": "GEHEIM.pdf"}},
                            {"placement_id": "p-teacher", "material_id": "doc:teacher"},
                            {"placement_id": "p-solution", "material_id": "doc:solution"},
                        ],
                    },
                    {
                        "slug": "hidden",
                        "title": "HIDDEN_TITEL",
                        "hidden": True,
                        "entries": [{"placement_id": "p-hidden", "material_id": "doc:public"}],
                    },
                ],
            },
            {
                "collection_id": "lesson-intern",
                "kind": "lesson",
                "title": "INTERN_STUNDE",
                "sections": [{"slug": "material", "entries": [
                    {"placement_id": "p-intern", "material_id": "doc:teacher"},
                ]}],
            },
        ]
        items = {
            "doc:public": _item("doc:public", "Arbeitsblatt"),
            "doc:teacher": _item("doc:teacher", "INTERN_TITEL", visibility="teacher"),
            "doc:solution": _item("doc:solution", "LOESUNG_TITEL", kind="loesung"),
        }
    return Catalog.model_validate({"schema": "classroom.catalog/1", "scope": scope,
                                   "collections": collections, "items": items})


def _publish(tmp_path, settings, catalog, files=None):
    store = ReleaseStore(settings.release_root)
    state = store.state(catalog.scope)
    expected = state["current"] or "-"
    digest = hashlib.sha256(catalog.model_dump_json().encode()).hexdigest()[:12]
    archive = tmp_path / f"{catalog.scope}-{digest}.zip"
    raw = {
        "schema": "classroom.release/1",
        "scope": catalog.scope,
        "catalog": json.loads(catalog.model_dump_json(by_alias=True)),
        "artifacts": {path: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                      for path, data in (files or {}).items()},
    }
    with zipfile.ZipFile(archive, "w") as output:
        for path, data in (files or {}).items():
            output.writestr("files/" + path, data)
        output.writestr("release.json", json.dumps(raw))
    return store.publish(catalog.scope, archive, expected=expected)["release_id"]


def _login(client, username="admin"):
    response = client.post("/classroom/login", data={"username": username, "password": ADMIN_PASSWORT},
                           follow_redirects=False)
    assert response.status_code == 303, response.text


def _create(client, kind, scope, name="Meine View"):
    basis = "/classroom/ansichten" if kind == "material" else "/classroom/kurse"
    response = client.post(basis, data={"name": name, "scope": scope}, follow_redirects=False)
    assert response.status_code == 303, response.text
    return int(response.headers["location"].rsplit("/", 1)[1])


def _revision(client, detail):
    page = client.get(detail)
    assert page.status_code == 200
    return re.search(r"name='revision' value='(\d+)'", page.text)[1]


def _submit(client, path, data=None, **options):
    revision = _revision(client, path.rsplit("/", 1)[0])
    return client.post(path, data={"revision": revision, **(data or {})}, **options)


def _publish_view(client, kind, view_id):
    basis = "/classroom/ansichten" if kind == "material" else "/classroom/kurse"
    detail = f"{basis}/{view_id}"
    assert _submit(client, detail + "/veroeffentlichen", follow_redirects=False).status_code == 303
    link = re.search(r"href='(/classroom/(?:ansicht|kurs)/[a-f0-9-]{36})'", client.get(detail).text)
    assert link
    return link[1]


def test_material_view_anlegen_navigation_und_public_filter(classroom):
    settings = Settings.from_env()
    _publish(classroom, settings, _catalog("klasse-05", "Version zwei"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        assert client.get("/classroom/ansichten", follow_redirects=False).status_code == 303
        _login(client)
        katalog = client.get("/classroom").text
        assert "Meine Ansichten" in katalog and "/classroom/ansichten" in katalog
        assert "Meine Kurse" in katalog and "/classroom/kurse" in katalog

        response = client.post("/classroom/ansichten", data={"name": "CSRF", "scope": "klasse-05"},
                               headers={"Origin": "https://evil.example"})
        assert response.status_code == 403
        view_id = _create(client, "material", "klasse-05", "Meine Klasse")
        link = _publish_view(client, "material", view_id)
        assert client.post("/classroom/ansichten", data={"name": "Duplikat", "scope": "klasse-05"}
                           ).status_code == 400
        assert client.post("/classroom/kurse", data={"name": "Falscher Typ", "scope": "klasse-05"}
                           ).status_code == 400

        overview = client.get("/classroom/ansichten").text
        assert "Rechte für Klasse 5" in overview
        assert "Release-Scope" not in overview and "Noch keine Views" not in overview
        detail = client.get(f"/classroom/ansichten/{view_id}")
        assert detail.status_code == 200
        assert "Meine Klasse" in detail.text and "Gliederungsvorschau" in detail.text
        assert "Öffentliche Übung" in detail.text and "Version zwei" in detail.text
        assert "Veröffentlichungslink" in detail.text and "Versionsverlauf" in detail.text
        assert "Ansicht verwalten" in detail.text and "Release-Versionen" not in detail.text
        for marker in ("INTERN", "LOESUNG", "HIDDEN", "GEHEIM"):
            assert marker not in detail.text

        client.cookies.clear()
        public = client.get(link)
        assert public.status_code == 200
        assert public.headers["content-security-policy"].startswith("default-src 'self'")
        assert "Meine Klasse" in public.text and "Öffentliche Übung" in public.text
        assert "Version zwei" in public.text
        for marker in ("INTERN", "LOESUNG", "HIDDEN", "GEHEIM", "doc:", "p-public"):
            assert marker not in public.text


def test_release_auswahl_rollback_umbenennen_und_eigentuemer(classroom):
    settings = Settings.from_env()
    erste = _publish(classroom, settings, _catalog("klasse-05", "Version eins"))
    zweite = _publish(classroom, settings, _catalog("klasse-05", "Version zwei"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        view_id = _create(client, "material", "klasse-05")
        link = _publish_view(client, "material", view_id)
        basis = f"/classroom/ansichten/{view_id}"

        assert _submit(client, f"{basis}/release", data={"release_id": erste}, follow_redirects=False
                           ).status_code == 303
        assert ReleaseStore(settings.release_root).state("klasse-05")["current"] == zweite
        client.cookies.clear()
        assert "Version eins" in client.get(link).text
        _login(client)
        assert _submit(client, f"{basis}/release", data={"release_id": zweite}, follow_redirects=False
                           ).status_code == 303
        assert _submit(client, f"{basis}/rollback", follow_redirects=False).status_code == 303
        client.cookies.clear()
        assert "Version eins" in client.get(link).text

        _login(client)
        assert _submit(client, f"{basis}/umbenennen", data={"name": "Umbenannt"}, follow_redirects=False
                           ).status_code == 303
        client.cookies.clear()
        assert "Umbenannt" in client.get(link).text

        db = client.app.state.db
        passwort_hash = db.execute("SELECT passwort_hash FROM classroom_lehrer WHERE id=1").fetchone()[0]
        db.execute("INSERT INTO classroom_lehrer(id, username, passwort_hash, created, rolle)"
                   " VALUES (2, 'zwei', ?, '2026-01-01', 'lehrer')", (passwort_hash,))
        db.commit()
        _login(client, "zwei")
        assert client.get(basis).status_code == 404
        assert client.post(f"{basis}/release", data={"release_id": zweite}).status_code == 404
        assert client.post(f"{basis}/loeschen").status_code == 404
        create = {"scope": "klasse-05", "name": "Zweite Sicht"}
        assert client.post("/classroom/ansichten", data=create).status_code == 403
        rights = {"username": "zwei", "scope": "klasse-05", "permission": "publish"}
        assert client.post("/classroom/ansichten/rechte", data=rights).status_code == 403
        with TestClient(create_app(), base_url="https://classroom.example.org") as admin:
            _login(admin)
            for right in ("read", "manage", "publish"):
                rights["permission"] = right
                assert admin.post("/classroom/ansichten/rechte", data=rights, follow_redirects=False).status_code == 303
                assert client.get("/classroom/ansichten/vorschau/klasse-05").status_code == 200
                if right == "read":
                    assert client.post("/classroom/ansichten", data=create).status_code == 403
                if right == "manage":
                    temp = _create(client, "material", "klasse-05")
                    assert _submit(client, f"/classroom/ansichten/{temp}/veroeffentlichen").status_code == 403
                    assert _submit(client, f"/classroom/ansichten/{temp}/loeschen", follow_redirects=False).status_code == 303
        other_id = _create(client, "material", "klasse-05", "Zweite Sicht")
        other_link = _publish_view(client, "material", other_id)
        assert other_id != view_id and client.get(basis).status_code == 404
        assert client.get(basis + "/bearbeiten").status_code == 404
        assert client.post(basis + "/probe").status_code == 404
        assert client.post(basis + "/bearbeiten").status_code == 404
        client.cookies.clear()
        other_public = client.get(other_link).text
        assert "Zweite Sicht" in other_public and "Version zwei" in other_public
        _login(client, "zwei")
        detail = f"/classroom/ansichten/{other_id}"
        assert client.get(detail + "/bearbeiten").status_code == 200
        form = dict(revision=_revision(client, detail), release=zweite, subject="", topic="",
                    subtopic="", category="", year="", order="newest", manual="yes")
        with TestClient(create_app(), base_url="https://classroom.example.org") as admin:
            _login(admin)
            rights["permission"] = "read"
            assert admin.post("/classroom/ansichten/rechte", data=rights, follow_redirects=False).status_code == 303
        assert client.get(detail).status_code == 200
        assert client.get(detail + "/bearbeiten").status_code == 403
        assert client.post(detail + "/probe", data=form).status_code == 404
        assert client.post(detail + "/bearbeiten", data=form).status_code == 404
        client.cookies.clear()
        _login(client)
        rights["permission"] = "none"
        assert client.post("/classroom/ansichten/rechte", data=rights, follow_redirects=False).status_code == 303
        assert client.get(other_link).status_code == 404
        assert ReleaseStore(settings.release_root).state("klasse-05")["current"] == zweite


def test_kurs_view_und_loeschen_ohne_release_verlust(classroom):
    settings = Settings.from_env()
    release_id = _publish(classroom, settings, _catalog("kurs-oop", "OOP Kurs", kind="course"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        assert client.post("/classroom/ansichten", data={"name": "Falsch", "scope": "kurs-oop"}
                           ).status_code == 400
        view_id = _create(client, "course", "kurs-oop", "Mein Kurs")
        link = _publish_view(client, "course", view_id)
        detail = client.get(f"/classroom/kurse/{view_id}")
        assert detail.status_code == 200 and "Erstes Kapitel" in detail.text
        client.cookies.clear()
        public = client.get(link)
        assert public.status_code == 200
        assert "Mein Kurs" in public.text and "OOP Kurs" in public.text and "Objekte" in public.text
        assert "GEHEIM" not in public.text and "h5p:" not in public.text

        _login(client)
        assert _submit(client, f"/classroom/kurse/{view_id}/loeschen", follow_redirects=False).status_code == 303
        client.cookies.clear()
        assert client.get(link).status_code == 404
        store = ReleaseStore(settings.release_root)
        assert store.state("kurs-oop")["current"] == release_id
        assert store.read_release("kurs-oop") is not None


def test_release_auswahl_prueft_katalogtyp(classroom):
    settings = Settings.from_env()
    material_release = _publish(classroom, settings, _catalog("klasse-05", "Materialversion"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        view_id = _create(client, "material", "klasse-05")
        link = _publish_view(client, "material", view_id)
        course_release = _publish(classroom, settings, _catalog("klasse-05", "Kursversion", kind="course"))
        response = _submit(client, f"/classroom/ansichten/{view_id}/release",
                               data={"release_id": course_release})
        assert response.status_code == 400 and "Ein Material-Scope" in response.text
        assert client.app.state.db.execute("SELECT release_id FROM classroom_views WHERE id=?",
                                           (view_id,)).fetchone()[0] == material_release
        client.cookies.clear()
        public = client.get(link)
        assert public.status_code == 200 and "Materialversion" in public.text
        assert "Kursversion" not in public.text
        latest = _publish(classroom, settings, _catalog("klasse-05", "Weitere Version"))
        _login(client)
        basis = f"/classroom/ansichten/{view_id}"
        assert _submit(client, basis + "/release", data={"release_id": latest}).status_code == 200
        assert course_release not in client.get(basis).text
        assert _submit(client, basis + "/rollback").status_code == 200
        assert "Materialversion" in client.get(link).text


def test_view_routen_nur_fuer_classroom(classroom, monkeypatch):
    settings = Settings.from_env()
    _publish(classroom, settings, _catalog("klasse-05", "Version"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        view_id = _create(client, "material", "klasse-05")
        link = _publish_view(client, "material", view_id)
        monkeypatch.setenv("OM_PRODUCT", "material")
        client.app.state.settings = Settings.from_env()
        assert "Meine Ansichten" not in client.get("/classroom").text
        assert "Meine Kurse" not in client.get("/classroom").text
        assert client.get("/classroom/ansichten").status_code == 404
        assert client.get(link).status_code == 404
        assert client.post("/classroom/ansichten", data={"name": "X", "scope": "klasse-05"}).status_code == 404


def test_entwurf_und_ungueltige_altlinks(classroom, monkeypatch):
    _publish(classroom, Settings.from_env(), _catalog("klasse-05", "Einheit"))
    def forbidden(*args):
        pytest.fail("Vorschau darf keine Artefakte einlesen")
    monkeypatch.setattr(ReleaseStore, "_verify_artifacts", forbidden)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", "klasse-05")
        detail = f"/classroom/ansichten/{ident}"
        assert "Entwurf" in client.get(detail).text
        assert client.get(f"/classroom/ansicht/{ident}").status_code == 404
        old = _publish_view(client, "material", ident)
        assert client.get(old).status_code == 200
        assert _submit(client, detail + "/zurueckziehen").status_code == 200
        assert client.get(old).status_code == 404
        second = _publish_view(client, "material", ident)
        assert old == second
        assert client.get(old).status_code == 200
        _submit(client, detail + "/loeschen")
        new = _create(client, "material", "klasse-05")
        assert _publish_view(client, "material", new) not in (old, second)
        assert client.get(second).status_code == 404


def test_material_zeitstrahl_entwurf_und_veroeffentlichung(classroom):
    from classroom_core.catalog import from_manifest_v1

    catalog = from_manifest_v1({"schema": 1, "stunden": [
        {"id": "alt", "datum": "2026-03-04", "titel": "Frühere Stunde",
         "material": [{"name": "alt", "titel": "Einstieg"}]},
        {"id": "neu", "datum": "2026-03-09", "titel": "Neue Stunde", "thema": "Brüche",
         "material": [
             {"name": "a", "titel": "Blatt <eins>", "kind": "worksheet"},
             {"name": "b", "titel": "Vertiefung", "rolle": "foerder"},
             {"name": "c", "titel": "Folien", "kind": "presentation"},
             {"name": "d", "titel": "GEHEIM", "kind": "loesung"}],
         "uebungen": [{"set": "intern", "titel": "Brüche ordnen", "gruppe": "GEHEIM"},
                      {"set": "a1", "titel": "Nr. 2 ★: Teile", "gruppe": "Blatt <eins>"},
                      {"set": "a2", "titel": "Nr. 2 ★★: Teile", "gruppe": "Blatt <eins>"}]},
    ]}, "klasse-05")
    _publish(classroom, Settings.from_env(), catalog)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", "klasse-05", "Klasse 5 & 6")
        detail = f"/classroom/ansichten/{ident}"
        preview = detail + "/vorschau"
        plan = client.get(detail).text
        assert f'data-src="{preview}"' in plan
        assert plan.count('<details class="zeile" open>') == 1
        assert plan.count('<details class="zeile">') == 1
        assert "GEHEIM" not in plan
        assert 'name="pos"' not in plan
        draft = client.get(preview)
        assert draft.status_code == 200 and draft.headers["cache-control"] == "no-store"
        assert client.get("/classroom-zeitstrahl.css").status_code == 200
        link = _publish_view(client, "material", ident)
        client.cookies.clear()
        assert client.get(preview, follow_redirects=False).status_code == 303
        page = client.get(link).text
        assert page == draft.text
        assert 'class="stundenwahl"' not in page
        for marker in ('class="nr-zeile"', 'class="stufe', 'class="datum"', 'class="spalten"',
                       "Blatt &lt;eins&gt;", "Fördermaterial", "Weitere Übungen", "Nr. 2 ★★: Teile"):
            assert plan.count(marker) == page.count(marker) > 0
        assert page.index("Neue Stunde") < page.index("Frühere Stunde")
        assert page.count('<details class="zeile">') == 2
        for label in ("Klasse 5 &amp; 6", "<b>09</b><span>Mär</span>", "Blätter", "Blatt &lt;eins&gt;",
                      "Fördermaterial", "Vertiefung", "Folien", "Online üben", "Brüche ordnen", "3 Übungen",
                      '<details class="nr-zeile">', 'Nr. 2 ★★: Teile', 'Weitere Übungen'):
            assert label in page
        assert page.count('class="stufenzahl stufe-1"') == 2
        assert page.count('class="stufenzahl stufe-2"') == 1
        for marker in ("GEHEIM", "intern", "<script", "<img", "/classroom/login", "classroom-katalog.css"):
            assert marker not in page


def test_geloeschte_ansicht_behaelt_keine_gueltigen_formulare(classroom):
    _publish(classroom, Settings.from_env(), _catalog("klasse-05", "Stunde"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        old = _create(client, "material", "klasse-05")
        detail = f"/classroom/ansichten/{old}"
        form = dict(re.findall(r"name='(revision)' value='(\d+)'", client.get(detail).text))
        assert client.post(detail + "/loeschen", data=form, follow_redirects=False).status_code == 303
        new = _create(client, "material", "klasse-05")
        assert client.post(detail + "/loeschen", data=form).status_code == 404
        assert new != old
        assert client.get(f"/classroom/ansichten/{new}").status_code == 200


def test_veraltete_formulare_werden_abgewiesen(classroom):
    first = _publish(classroom, Settings.from_env(), _catalog("klasse-05", "Erste"))
    _publish(classroom, Settings.from_env(), _catalog("klasse-05", "Zweite"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", "klasse-05")
        detail = f"/classroom/ansichten/{ident}"
        stale = _revision(client, detail)
        assert _submit(client, detail + "/umbenennen", {"name": "Neu"}).status_code == 200
        assert client.post(detail + "/loeschen").status_code == 409
        for action in ("umbenennen", "release", "rollback", "loeschen", "veroeffentlichen"):
            result = client.post(detail + "/" + action,
                                 data={"revision": stale, "release_id": first, "name": "Alt"})
            assert result.status_code == 409
        assert "Zweite" in client.get(detail).text
        before = _revision(client, detail)
        link = _publish_view(client, "material", ident)
        assert client.post(detail + "/zurueckziehen", data={"revision": before}).status_code == 409
        assert "Neu" in client.get(link).text


def test_release_katalog_auftrag_und_moodle(classroom, monkeypatch):
    from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release
    from classroom_core.classroom_basis import get_auftrag
    from classroom_frontend.classroom_api import lti_auftrag_aus_custom

    root = classroom / "webroot"
    monkeypatch.setenv("OM_WEBROOT", str(root))
    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05, klasse-12")
    settings = Settings.from_env()

    def manifest(scope, name):
        return {"schema": 1, "klasse": scope, "stunden": [{
            "datum": "2026-12-01", "id": "stunde-1", "thema": "Zahlen",
            "uebungen": [{"set": name, "titel_alt": name, "url": f"/{scope}/apps/test.html?modus={name}"}],
        }]}

    for klasse in ("klasse-05", "klasse-10", "klasse-12"):
        (root / klasse).mkdir(parents=True)
        (root / klasse / "manifest.json").write_text(json.dumps(manifest(klasse, "Alt" + klasse)))
    scope = "klasse-05"
    catalog = normalize_paths_for_release(from_manifest_v1(manifest(scope, "Releasekarte"), scope))
    files = {"klasse-05/apps/test.html": b"test"}
    _publish(classroom, settings, catalog, files)
    app = create_app()
    with TestClient(app, base_url="https://classroom.example.org") as client:
        page = client.get("/classroom").text
        assert "Releasekarte" in page and "Altklasse-10" in page
        assert "Altklasse-05" not in page and "Altklasse-12" not in page
        _login(client)
        pos = "klasse-05|stunde-1|Releasekarte"
        assert pos in client.get("/classroom").text
        path = "/classroom/auftraege"
        assert client.post(path, data={"titel": "Alt", "pos": "klasse-05|stunde-1|Altklasse-05"}).status_code == 400
        response = client.post(path, data={"titel": "Neu", "pos": pos})
        assert response.status_code == 200
        aid = int(re.search(r"/classroom/auftraege/(\d+)", response.text)[1])
        db = app.state.db
        gespeichert = get_auftrag(db, aid)["positionen"]
        assert gespeichert[0]["url"] == "/klasse-05/apps/test.html?modus=Releasekarte"
        moodle = lti_auftrag_aus_custom(db, settings, {"classroom_pos": json.dumps([pos])},
                                        {"iss": "https://moodle.example.org", "deployment": "d", "context": "c"})
        assert moodle["positionen"] == gespeichert
        raw = json.loads(catalog.model_dump_json(by_alias=True))
        raw["collections"][0]["sections"][0]["hidden"] = True
        _publish(classroom, settings, Catalog.model_validate(raw), files)
        assert "Releasekarte" not in client.get("/classroom").text
        assert client.post(path, data={"titel": "Gesperrt", "pos": pos}).status_code == 400
        assert get_auftrag(db, aid)["positionen"] == gespeichert


def test_vorschaubilder_nur_angemeldet_und_im_gewaehlten_release(classroom):
    from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release

    settings = Settings.from_env()
    scope = "klasse-05"
    jpeg = b"\xff\xd8\xfftest\xff\xd9"
    material = [{"name": name, "titel": name, "kind": kind, "thumb": name + ".jpg"}
                for name, kind in (("Blatt", "worksheet"), ("Folie", "presentation"), ("Intern", "loesung"))]
    manifest = {"schema": 1, "stunden": [{"datum": "2026-03-01", "material": material,
                "uebungen": [{"gruppe": "Blatt", "titel": "Nr. 1", "set": "eins"}]}]}
    catalog = normalize_paths_for_release(from_manifest_v1(manifest, scope))
    files = {f"{scope}/{item['thumb']}": jpeg for item in material}
    first = _publish(classroom, settings, catalog, files)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        detail = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        page = client.get(detail + "/vorschau").text
        urls = re.findall(r'<img [^>]*src="([^"]+)"', page)
        assert len(urls) == 4 and len(set(urls)) == 2
        plan = client.get(detail).text
        assert re.findall(r'<img [^>]*src="([^"]+)"', plan) == urls
        assert "Intern" not in plan and ".jpg" not in plan
        assert 'class="thumb quer klein"' in page and ".jpg" not in page
        assert "Intern" not in page and "<img" not in client.get(link).text
        url = urls[0]
        image = client.get(url)
        assert image.content == jpeg and image.headers["content-type"] == "image/jpeg"
        assert "no-store" in image.headers["cache-control"]
        secret = hashlib.sha256(f"{first}/{scope}/Intern.jpg".encode()).hexdigest()
        assert client.get(url.rsplit("/", 1)[0] + "/" + secret).status_code == 404
        assert client.get(url.replace(f"/{ident}/", "/99999/")).status_code == 404
        active = client.get("/classroom/ansichten/vorschau/klasse-05").text
        active_url = re.search(r'<img [^>]*src="([^"]+)"', active)[1]
        assert client.get(active_url).content == jpeg
        db = client.app.state.db
        db.execute("""INSERT INTO classroom_lehrer(username, passwort_hash, created, rolle)
                      SELECT 'leser', passwort_hash, '2026-01-01', 'lehrer'
                      FROM classroom_lehrer WHERE username='admin'""")
        db.commit()
        rights = {"username": "leser", "scope": scope, "permission": "read"}
        with TestClient(create_app(), base_url="https://classroom.example.org") as other:
            _login(other, "leser")
            assert other.get(active_url).status_code == 404
            assert client.post("/classroom/ansichten/rechte", data=rights, follow_redirects=False).status_code == 303
            assert other.get(active_url).content == jpeg
            assert other.get(url).status_code == 404
            rights["permission"] = "none"
            assert client.post("/classroom/ansichten/rechte", data=rights, follow_redirects=False).status_code == 303
            assert other.get(active_url).status_code == 404
        _publish(classroom, settings, _catalog(scope, "Neuer Stand"))
        assert client.get(active_url).status_code == 404
        assert client.get(url).content == jpeg
        path = settings.release_root / scope / "releases" / first / "files" / scope / "Blatt.jpg"
        path.write_bytes(jpeg.replace(b"test", b"fail"))
        assert client.get(url).status_code == 404
        path.unlink()
        path.symlink_to(path.with_name("Folie.jpg"))
        assert client.get(url).status_code == 404
        client.cookies.clear()
        assert client.get(urls[1], follow_redirects=False).status_code == 404
        assert "/bild/" not in client.get(link).text


def test_editor_vorschau_filter_und_automatische_aktualisierung(classroom):
    from classroom_core.catalog import from_manifest_v1

    settings = Settings.from_env()
    scope = "klasse-05"

    def stand(title):
        manifest = {"schema": 1, "stunden": [
            {"id": "eins", "datum": "2025-11-01", "titel": title, "material": [
                {"name": "blatt", "titel": "Blatt A", "kind": "worksheet"},
                {"name": "privat", "titel": "Geheim", "kind": "loesung"}],
             "uebungen": [{"set": "u1", "titel": "Teilen", "gruppe": "Blatt A",
                           "subject": "mathematik", "topic_id": "zahlen", "subtopic": "teilen"}]},
            {"id": "zwei", "datum": "2026-11-01", "titel": "Rechner",
             "material": [{"name": "cpu", "titel": "Prozessor", "subject": "informatik"}]},
        ]}
        return _publish(classroom, settings, from_manifest_v1(manifest, scope))

    first = stand("Grundlagen")
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        path = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        editor = path + "/bearbeiten"
        page = client.get(editor)
        assert page.status_code == 200 and "Geheim" not in page.text
        assert "2025/26" in page.text and "2026/27" in page.text
        assert "Technische Details" in page.text and "Materialvorschau" in page.text
        assert "Inhalte bearbeiten" in client.get(path).text
        assert "Neue Materialien automatisch übernehmen" in client.get(path).text
        keys = re.findall(r"name='(item-[a-f0-9]{64})'", page.text)
        assert len(keys) == 3
        cpu, sheet, exercise = keys
        form = dict(revision=_revision(client, path), release=first, subject="mathematik", topic="zahlen",
                    subtopic="teilen", category="", year="2025", order="oldest")
        assert client.post(editor, data={**form, "subject": "fremd"}).status_code == 400
        assert client.post(editor, data={**form, "item-invalid": "include"}).status_code == 400
        preview = client.post(path + "/probe", data=form)
        assert preview.status_code == 200 and "Blatt A" in preview.text and "Teilen" in preview.text
        assert "Rechner" not in preview.text and "Rechner" in client.get(link).text
        manual = client.post(path + "/probe", data={**form, "manual": "yes", cpu: "include"})
        assert "Rechner" in manual.text and "Teilen" not in manual.text
        form.update({sheet: "exclude", cpu: "include", exercise: "auto"})
        assert client.post(editor, data=form, follow_redirects=False).status_code == 303
        assert client.post(editor, data=form).status_code == 409
        public = client.get(link).text
        assert public.index("Grundlagen") < public.index("Rechner")
        assert "Teilen" in public and "Blatt A" not in public and "Geheim" not in public
        assert not any(key[5:] in public for key in keys)
        assert _submit(client, path + "/folgen").status_code == 200
        form["revision"] = _revision(client, path)
        stand("Neue Fassung")
        assert client.post(editor, data=form).status_code == 409
        assert "Neue Fassung" in client.get(link).text and "Blatt A" not in client.get(link).text
        assert _submit(client, path + "/release", {"release_id": first}).status_code == 200
        assert "Grundlagen" in client.get(link).text
        client.cookies.clear()
        assert client.get(editor, follow_redirects=False).status_code == 303
        assert client.post(path + "/probe", data=form, follow_redirects=False).status_code in (303, 401)


def test_editor_keine_geheimen_eintraege(classroom):
    settings = Settings.from_env()
    _publish(classroom, settings, _catalog("klasse-05", "Stunde"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", "klasse-05")
        page = client.get(f"/classroom/ansichten/{ident}/bearbeiten").text
        assert "Öffentliche Übung" in page
        assert not any(marker in page for marker in ("HIDDEN", "INTERN", "LOESUNG", "GEHEIM", "p-public"))


def test_editor_automatik_bei_wechsel_auf_kurs_beenden(classroom):
    settings = Settings.from_env()
    scope = "klasse-05"
    first = _publish(classroom, settings, _catalog(scope, "Grundlagen"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        path = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        assert _submit(client, path + "/folgen").status_code == 200
        _publish(classroom, settings, _catalog(scope, "Kurs", kind="course"))
        assert client.get(link).status_code == 404
        assert "Automatische Aktualisierung beenden" in client.get(path).text
        assert _submit(client, path + "/release", {"release_id": first}).status_code == 200
        assert "Grundlagen" in client.get(link).text


def test_lerngruppen_schreibweisen_und_geschuetztes_vorschaubild(classroom):
    from classroom_core.catalog.manifest_v1 import from_manifest_v1, normalize_paths_for_release
    from classroom_core.codes import create_code
    from classroom_core.view_learning import group_matches

    assert group_matches("05C", "5c")
    assert group_matches("10C", "10c")
    assert group_matches("Q1", "q1-info")
    assert group_matches("", "beliebig")
    assert not group_matches("Q1-Info", "Q1")
    assert not group_matches("5A", "5B")

    settings = Settings.from_env()
    scope = "klasse-05"
    pdf = b"%PDF-1.6 Test"
    jpeg = b"\xff\xd8\xfftest\xff\xd9"
    lesson = {"id": "eins", "titel": "Stunde", "lerngruppe": "05C", "material": [
        {"name": "blatt", "titel": "Blatt", "pdf": "blatt.pdf", "thumb": "blatt.jpg",
         "kind": "worksheet"}],
        "uebungen": [{"titel": "Üben", "set": "teilen", "url": "/klasse-05/apps/test.html?modus=test"}]}
    files = {scope + "/blatt.pdf": pdf, scope + "/blatt.jpg": jpeg,
             scope + "/apps/test.html": b"<!doctype html><title>Test</title>"}
    catalog = normalize_paths_for_release(from_manifest_v1({"schema": 1, "stunden": [lesson]}, scope))
    release = _publish(classroom, settings, catalog, files)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        path = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        base = link + "/lernen"
        db = client.app.state.db

        def access(group):
            code = create_code(db, klasse=scope, lerngruppe=group, kind="klasse",
                               pepper=settings.code_pepper, expires="2099-12-31")
            return {"X-Code": code}

        auth, other = access("5c"), access("5B")
        form = dict(release=release, subject="", topic="", subtopic="", category="", year="",
                    order="newest", learning="yes")
        assert _submit(client, path + "/bearbeiten", form).status_code == 200
        data = client.get(base, headers=auth).json()
        assert data["html"].count("data-pdf") == 1
        assert data["html"].count("data-app") == 1
        bild = re.search('data-bild="([a-f0-9]+)"', data["html"])[1]
        pdf_token = re.search('data-pdf="([a-f0-9]+)"', data["html"])[1]
        app_token = re.search('data-app="([a-f0-9]+)"', data["html"])[1]
        assert client.post(base + "/bild/" + bild, headers=auth).content == jpeg
        assert client.post(base + "/pdf/" + pdf_token, headers=auth).content == pdf
        assert client.post(base + "/app/" + app_token, data={"code": auth["X-Code"]}).status_code == 200

        other_data = client.get(base, headers=other).json()
        assert "data-bild" not in other_data["html"] and "data-pdf" not in other_data["html"]
        assert client.post(base + "/bild/" + bild, headers=other).status_code == 404
        assert client.post(base + "/pdf/" + pdf_token, headers=other).status_code == 404


def test_lernzugang_nur_fuer_freigegebene_einsaetze(classroom, monkeypatch):
    from classroom_core.catalog.manifest_v1 import from_manifest_v1, normalize_paths_for_release
    from classroom_core.codes import create_code, verify_code

    monkeypatch.setenv("TEACHER_API_TOKEN", "stats")
    settings = Settings.from_env()
    scope = "klasse-05"
    files = {scope + "/" + name + ".pdf": b"%PDF-1.6 " + name.encode()
             for name in ("blatt", "loesung", "gesperrt")}
    files[scope + "/apps/test.html"] = b"<!doctype html><title>Test</title>"
    lesson = {"id": "eins", "titel": "Stunde", "lerngruppe": "5A", "material": [
        {"name": "blatt", "titel": "Blatt", "pdf": "blatt.pdf", "kind": "worksheet"},
        {"name": "loesung", "titel": "Geheim", "pdf": "loesung.pdf", "kind": "loesung"},
        {"name": "gesperrt", "titel": "Gesperrt", "pdf": "gesperrt.pdf", "lizenz_gesperrt": True}],
        "uebungen": [{"titel": "Üben", "set": "teilen", "url": "/klasse-05/apps/test.html?modus=test"}]}
    catalog = normalize_paths_for_release(from_manifest_v1({"schema": 1, "stunden": [lesson]}, scope))
    release = _publish(classroom, settings, catalog, files)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        path = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        base = link + "/lernen"
        assert client.get(base).status_code == 404
        db = client.app.state.db

        def access(group="5A", klasse=scope, kind="einzeln"):
            code = create_code(db, klasse=klasse, lerngruppe=group, kind=kind,
                               pepper=settings.code_pepper, expires="2099-12-31")
            return {"X-Code": code}

        auth, other, shared = access(), access("5B"), access(kind="klasse")
        form = dict(release=release, subject="", topic="", subtopic="", category="", year="",
                    order="newest", learning="yes")
        assert _submit(client, path + "/bearbeiten", form).status_code == 200
        assert client.get(base).status_code == 403
        assert client.get(base, headers=access(klasse="klasse-06")).status_code == 403
        assert "data-pdf" not in client.get(link).text
        data = client.get(base, headers=auth).json()
        assert "Geheim" not in data["html"] and data["html"].count("data-pdf") == 1
        assert db.execute("SELECT type FROM events WHERE type='session'").fetchall() == [("session",)]
        pdf = re.search('data-pdf="([a-f0-9]+)"', data["html"])[1]
        app = next(iter(data["exercises"]))
        download = base + "/pdf/" + pdf
        result = base + "/stand/" + app
        launch = base + "/app/" + app
        assert client.post(download, headers=auth).content == files[scope + "/blatt.pdf"]
        assert client.post(download, headers=other).status_code == 404
        assert client.post(download, headers={**auth, "Origin": "https://fremd.example"}).status_code == 403
        assert client.post(base + "/pdf/" + app, headers=auth).status_code == 404
        assert client.post(launch, data={"code": other["X-Code"]}).status_code == 404
        response = client.post(launch, data={"code": auth["X-Code"]})
        assert "sandbox allow-scripts" in response.headers["content-security-policy"]
        assert auth["X-Code"] not in response.text
        score = {"stars": 3, "correct": 5, "total": 5}
        assert client.post(result, headers=auth, json={**score, "correct": 6}).status_code == 400
        shared_score = {**score, "correct": 4, "withHelp": 1, "durationMs": 6000,
                        "eventId": "shared-round"}
        assert client.post(result, headers=shared, json=shared_score).status_code == 200
        assert client.post(result, headers=shared, json=shared_score).status_code == 200
        assert db.execute("SELECT COUNT(*) FROM user_storage").fetchone()[0] == 0
        assert client.post(result, headers=auth, json=score).status_code == 200
        rounds = db.execute(
            "SELECT set_id,stunde,version,data FROM events WHERE type='round' ORDER BY id").fetchall()
        assert len(rounds) == 2
        assert {(row[0], row[1]) for row in rounds} == {("teilen", "eins")}
        assert all(row[2] for row in rounds)
        assert json.loads(rounds[0][3]) == {
            "ansicht": 1, "stars": 3, "correct": 4, "total": 5, "withHelp": 1, "durationMs": 6000,
        }
        response = client.get("/api/classroom/statistik", headers={"Authorization": "Bearer stats"})
        assert response.status_code == 200
        body = response.json()
        assert body["nutzung"]["code_art"] == "pseudonyme"
        material = body["material"]
        assert material["nutzung"]["code_art"] == "zugangscodes"
        assert material["nutzung"]["logins"] == 1
        assert material["nutzung"]["runden"] == 2
        assert material["nutzung"]["aufgaben"] == 0
        round_group, = [group for group in material["pro_set"] if group["event_art"] == "round"]
        assert (round_group["n"], round_group["ok0"], round_group["okHint"], round_group["wrong"]) == (
            10, 9, 1, 0)
        assert (round_group["runden"], round_group["codes"], round_group["ms"], round_group["zeit_n"]) == (
            2, 2, 6000, 5)
        assert client.post(result, headers=auth, json={**score, "stars": 1}).json()["stars"] == 3
        assert client.get("/api/userstorage", headers=auth).json()["items"]["done"]["om:eins:teilen"]["stars"] == 3
        uid = verify_code(db, shared["X-Code"], settings.code_pepper)["id"]
        with db:
            db.execute("UPDATE codes SET revoked=1 WHERE id=?", (uid,))
        assert client.post(download, headers=shared).status_code == 403
        assert _submit(client, path + "/bearbeiten", {**form, "manual": "yes"}).status_code == 200
        assert client.post(download, headers=auth).status_code == 404
        assert client.post(result, headers=auth, json=score).status_code == 404
        assert client.post(launch, data={"code": auth["X-Code"]}).status_code == 404
        assert _submit(client, path + "/bearbeiten", form).status_code == 200
        assert client.post(download, headers=auth).status_code == 200
        artifact = settings.release_root / scope / "releases" / release / "files" / scope / "blatt.pdf"
        artifact.write_bytes(files[scope + "/blatt.pdf"].replace(b"blatt", b"fremd"))
        assert client.post(download, headers=auth).status_code == 404
        assert _submit(client, path + "/zurueckziehen").status_code == 200
        assert client.get(base, headers=auth).status_code == 404
        assert client.post(launch, data={"code": auth["X-Code"]}).status_code == 404


def test_materialdomain_mit_import_und_rueckweg(classroom, monkeypatch):
    from contextlib import closing
    from dataclasses import replace
    import shutil

    from classroom_core.codes import create_code
    from classroom_core.db import connect
    from classroom_core.material_import import stage
    from classroom_frontend.material_check import inspect_copy
    from classroom_core.userstorage import save_view_result

    target = Settings.from_env()
    scope = "klasse-05"
    source = replace(target, data_dir=classroom / "legacy", product="legacy", code_pepper="old")
    with closing(connect(source.database)) as db:
        code = create_code(db, klasse=scope, lerngruppe="05C", pepper=source.code_pepper,
                           expires="2099-12-31", seal_key=source.seal_key)
        save_view_result(db, 1, "om:eins:test", {"stars": 2, "correct": 5, "total": 6})
    _publish(classroom, target, _catalog(scope, "Gebundene Stunde"))
    host = "https://material.example.org"
    root = "https://classroom.example.org"
    with TestClient(create_app(), base_url=root) as client:
        _login(client)
        ident = _create(client, "material", scope)
        detail = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        version = ReleaseStore(target.release_root).state(scope)["current"]
        form = dict(release=version, subject="", topic="", subtopic="", category="", year="",
                    order="newest", learning="yes")
        assert _submit(client, detail + "/bearbeiten", form).status_code == 200
    output = classroom / "probe"
    assert stage(source, target, output)["verified"] == 1
    shutil.copytree(target.release_root, output / "releases")
    monkeypatch.setenv("OM_DATA_DIR", str(output))
    monkeypatch.setenv("OM_MATERIAL_HOST", "material.example.org")
    monkeypatch.setenv("OM_MATERIAL_VIEWS", scope + "=" + link.split("/")[-1])
    web = classroom / "web"
    (web / scope).mkdir(parents=True)
    (web / scope / "alt.pdf").write_bytes(b"private")
    monkeypatch.setenv("OM_WEBROOT", str(web))
    headers = {"X-Code": code}
    with closing(connect(output / "classroom.sqlite3")) as db, db:
        db.execute("""INSERT INTO classroom_auftraege(lehrer_id,code_hash,titel,positionen,expires,created)
                      VALUES (1,'digest','test',?,'2099-01-01','2026')""",
                   (json.dumps([{"url": "/klasse-05/apps/test.html?set=1"}]),))
    report = inspect_copy(Settings.from_env())
    assert report["groups_without_material"] == report["static_positions"] == 1
    with TestClient(create_app(), base_url=root) as client:
        assert "Gib deinen Code ein" in client.get(host + "/").text
        assert client.get(host + "/index.html").status_code == 200
        assert client.get(host + "/classroom-lernen.js").status_code == 200
        for path in ("/klasse-05/alt.pdf", "/klasse-05/manifest.json", "/klasse-katalog/apps/x.html",
                     "/api/userstorage", "/docs", "/openapi.json", "/lehrkraft/", "/classroom/login", link):
            assert client.get(host + path, headers=headers, follow_redirects=False).status_code == 404, path
        assert client.get("/klasse-05/alt.pdf").status_code == 404
        assert client.get(host + "/lernen").status_code == 403
        assert "Gebundene Stunde" in client.get(host + "/lernen", headers=headers).json()["html"]
        assert client.post(host + "/lernen/pdf/token", headers={**headers, "Origin": root}).status_code == 403
        assert client.get("/api/userstorage", headers=headers).json()["items"]["done"]["om:eins:test"]["stars"] == 2
        _login(client)
        assert _submit(client, detail + "/zurueckziehen").status_code == 200
        assert client.get(host + "/lernen", headers=headers).status_code == 404
        assert _publish_view(client, "material", ident) == link
        assert client.get(host + "/lernen", headers=headers).status_code == 200
        assert "Gebundene Stunde" in client.get(host + "/lernen", headers=headers).json()["html"]
    monkeypatch.setenv("OM_DATA_DIR", str(target.data_dir))
    monkeypatch.delenv("OM_MATERIAL_HOST")
    monkeypatch.delenv("OM_MATERIAL_VIEWS")
    with TestClient(create_app(), base_url=root) as client:
        assert client.get("/api/userstorage", headers=headers).status_code == 401
        assert client.get(link).status_code == 200
        assert client.get("/klasse-05/alt.pdf").content == b"private"


@pytest.mark.parametrize("binding", ["", "klasse-05=abc", "klasse-05=aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa," * 2])
def test_materialdomain_ungueltige_bindung(classroom, monkeypatch, binding):
    monkeypatch.setenv("OM_MATERIAL_HOST", "material.example.org")
    monkeypatch.setenv("OM_MATERIAL_VIEWS", binding)
    with pytest.raises(ValueError):
        create_app()


def test_lernansicht_materialfunktionen_und_schreibzugriffe(classroom):
    from classroom_core import klasse as regeln
    from classroom_core.catalog.manifest_v1 import from_manifest_v1, normalize_paths_for_release
    from classroom_core.codes import create_code

    settings = Settings.from_env()
    scope = "klasse-05"
    unit = "unterricht/mathematik/klasse-05/grundrechenarten/klausur-2-25-26"
    manifest = {"schema": 1, "stunden": [
        {"id": "neu", "datum": "2026-12-10", "titel": "Neue Stunde", "lerngruppe": "05C",
         "material": [{"name": "neu.qmd", "titel": "Neues Blatt", "pdf": "neu.pdf"}]},
        {"id": "klausur", "datum": "2026-12-09", "einheit": unit,
         "titel": "Vorbereitung Klassenarbeit", "lerngruppe": "05C", "material": [
             {"name": "selbstdiagnose.qmd", "titel": "Selbsteinschätzung", "pdf": "sd.pdf", "thumb": "sd.jpg",
              "kind": "worksheet", "diagnose": [{"nr": "1", "text": "Teilen", "tipp": "Erst zerlegen."},
                           {"nr": "2", "text": "Malnehmen"}]},
             {"name": "selbstdiagnose_loesungen.qmd", "titel": "Lösung SD", "pdf": "sd-loesung.pdf",
              "kind": "loesung", "zu": "selbstdiagnose.qmd"},
             {"name": "blatt.qmd", "titel": "Übungsblatt", "pdf": "blatt.pdf", "kind": "worksheet"},
             {"name": "blatt_loesung.qmd", "titel": "Lösung Blatt", "pdf": "blatt-loesung.pdf",
              "kind": "loesung", "zu": "blatt.qmd"}],
         "uebungen": [{"set": "teilen", "titel": "Nr. 1 ★ Teilen", "gruppe": "Übungsblatt",
                       "url": "/klasse-05/apps/test.html?profil=F&beispiel=1&modus=test"}]},
    ]}
    files = {f"{scope}/{name}.pdf": b"%PDF-1.6 " + name.encode()
             for name in ("neu", "sd", "sd-loesung", "blatt", "blatt-loesung")}
    files[scope + "/apps/test.html"] = b"<!doctype html><title>Test</title>"
    files[scope + "/sd.jpg"] = b"\xff\xd8\xfftest\xff\xd9"
    catalog = normalize_paths_for_release(from_manifest_v1(manifest, scope))
    release = _publish(classroom, settings, catalog, files)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        ident = _create(client, "material", scope)
        path = f"/classroom/ansichten/{ident}"
        link = _publish_view(client, "material", ident)
        base = link + "/lernen"
        db = client.app.state.db
        regeln.hervorhebung_speichern(db, scope, {f"2026-12-09|{unit}": ("klausur", "")})

        def access(group="5c", kind="einzeln"):
            code = create_code(db, klasse=scope, lerngruppe=group, kind=kind,
                               pepper=settings.code_pepper, expires="2099-12-31")
            return {"X-Code": code}

        auth, shared, other = access(), access(kind="klasse"), access("5B")
        form = dict(release=release, subject="", topic="", subtopic="", category="", year="",
                    order="newest", learning="yes")
        assert _submit(client, path + "/bearbeiten", form).status_code == 200
        data = client.get(base, headers=auth).json()
        html = data["html"]
        assert html.index("Vorbereitung Klassenarbeit") < html.index("Neue Stunde")
        assert "Klausurvorbereitung" in html and 'id="leicht"' in html
        assert re.search(r'<div class="hervor-kopf">.*data-bild.*</div><div class="zeile-inhalt">', html, re.S)
        assert "profil=F" in html and "beispiel=1" in html
        assert html.count("data-diagnose-form") == 1
        assert html.count('data-diag="') == 4
        assert html.count("data-fb-auf") == 3
        assert html.count('class="link loesung"') == 2
        assert "selbstdiagnose.qmd" not in html
        assert "selbstdiagnose.qmd" not in client.get(link).text
        assert "selbstdiagnose.qmd" not in client.get(path + "/bearbeiten").text

        solution_tokens = re.findall(r'class="link loesung" data-pdf="([a-f0-9]+)"', html)
        assert len(solution_tokens) == 2
        downloaded = {}
        for token in solution_tokens:
            response = client.post(base + "/pdf/" + token, headers=auth)
            assert response.status_code == 200
            downloaded[token] = response.content
            assert client.post(base + "/pdf/" + token, headers=other).status_code == 404
        locked_token = next(token for token, content in downloaded.items()
                            if content == files[scope + "/blatt-loesung.pdf"])
        free_token = next(token for token in solution_tokens if token != locked_token)

        feedback_token = next(token for token, key in data["feedback"].items()
                              if key.endswith("|selbstdiagnose.qmd"))
        assert client.post(base + "/feedback/" + feedback_token, headers=auth,
                           json={"wert": "vielleicht"}).status_code == 400
        assert client.post(base + "/feedback/" + feedback_token, headers=auth, json={
            "wert": "hilfreich", "text": "  Gut  ", "material": "falsch", "stunde": "neu",
            "geraet": "abcdefgh12345678"}).status_code == 200
        stunde, raw = db.execute("SELECT stunde, data FROM events WHERE type='feedback'").fetchone()
        event = json.loads(raw)
        assert stunde == "klausur"
        assert event == {"material": "selbstdiagnose.qmd", "titel": "Selbsteinschätzung",
                         "wert": "hilfreich", "text": "Gut"}
        assert client.post(base + "/feedback/" + feedback_token, headers=other,
                           json={"wert": "hilfreich"}).status_code == 404

        app_token = next(iter(data["exercises"]))
        round_url, question_url = base + "/stand/" + app_token, base + "/feedback/" + app_token
        result = {"stars": 1, "correct": 2, "total": 5}
        for errors in ([], {"klein": 1}, {"SONST": 0}, {"SONST": True}, {"SONST": 51}):
            assert client.post(round_url, headers=auth, json={**result, "errors": errors}).status_code == 400
        assert "errors" not in client.post(round_url, headers=auth, json={**result, "errors": {"SONST": 3}}).json()
        stored = json.loads(db.execute("SELECT data FROM events WHERE type='round'").fetchone()[0])
        assert stored["errors"] == {"SONST": 3} and stored["ansicht"] == 1
        assert "errors" not in db.execute("SELECT value FROM user_storage WHERE key='done'").fetchone()[0]
        assert client.post(question_url, headers=auth, json={"wert": "hilfreich", "grund": "unklar"}).status_code == 400
        assert client.post(question_url, headers=other, json={"wert": "hilfreich"}).status_code == 404
        assert client.post(question_url, headers=auth, json={
            "wert": "nicht-hilfreich", "grund": "unklar", "set": "falsch"}).status_code == 200
        stunde, set_id, raw = db.execute("SELECT stunde, set_id, data FROM events WHERE type='feedback'"
                                         " ORDER BY id DESC").fetchone()
        assert (stunde, set_id) == ("klausur", "teilen")
        assert json.loads(raw) == {"material": "teilen", "titel": "Nr. 1 ★ Teilen", "wert": "nicht-hilfreich",
                                   "grund": "unklar"}
        db.execute("DELETE FROM user_storage")
        assert data["verbessert"] == []

        diagnose_token, meta = next(iter(data["diagnoses"].items()))
        assert meta["key"] == "klasse-05|klausur|selbstdiagnose.qmd"
        assert client.post(base + "/diagnose/" + diagnose_token, headers=auth,
                           json={"werte": {"3": "ok"}, "vorher": {}}).status_code == 400
        response = client.post(base + "/diagnose/" + diagnose_token, headers=auth,
                               json={"werte": {"1": "ok", "2": "ueben"}, "vorher": {}})
        assert response.status_code == 200 and response.json()["value"] == {"1": "ok", "2": "ueben"}
        saved = json.loads(db.execute("SELECT value FROM user_storage WHERE key='diagnose'").fetchone()[0])
        assert saved[meta["key"]] == {"1": "ok", "2": "ueben"} and saved["_bogenweise"] is True
        assert client.post(base + "/diagnose/" + diagnose_token, headers=auth,
                           json={"werte": {"1": "ok"}, "vorher": {}}).status_code == 409
        reloaded = client.get(base, headers=auth).json()
        assert reloaded["diagnoses"][diagnose_token]["value"] == {"1": "ok", "2": "ueben"}

        shared_data = client.get(base, headers=shared).json()
        shared_token = next(iter(shared_data["diagnoses"]))
        assert client.post(base + "/diagnose/" + shared_token, headers=shared,
                           json={"werte": {"1": "ueben"}, "geraet": "abcdefgh12345678"}).status_code == 200
        stunde, raw = db.execute("SELECT stunde, data FROM events WHERE type='diagnose'").fetchone()
        assert stunde == "klausur"
        assert json.loads(raw) == {"bogen": "selbstdiagnose.qmd", "werte": {"1": "ueben"},
                                   "geraet": "abcdefgh12345678"}
        assert db.execute("SELECT COUNT(*) FROM user_storage").fetchone()[0] == 1

        regeln.freigabe_speichern(db, scope, {"2026-12-09|blatt_loesung.qmd": "gesperrt"})
        locked = client.get(base, headers=auth).json()["html"]
        assert "Lösung kommt später" in locked and locked_token not in locked
        assert client.post(base + "/pdf/" + locked_token, headers=auth).status_code == 404
        assert client.post(base + "/pdf/" + free_token, headers=auth).status_code == 200

        assert _submit(client, path + "/bearbeiten", {**form, "manual": "yes"}).status_code == 200
        for operation, token in (("pdf", free_token), ("feedback", feedback_token),
                                 ("diagnose", diagnose_token)):
            payload = {"werte": {}, "vorher": {"1": "ok", "2": "ueben"}} if operation == "diagnose" else {
                "wert": "hilfreich"} if operation == "feedback" else None
            assert client.post(f"{base}/{operation}/{token}", headers=auth, json=payload).status_code == 404


def test_unterricht_material_kurs_und_auftrag(classroom, monkeypatch):
    from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release
    from classroom_core.classroom_basis import get_auftrag

    monkeypatch.setenv("OM_CATALOG_RELEASE_CLASSES", "klasse-05")
    monkeypatch.setenv("OM_KURSRAUM_URL", "https://kurs.example.org")
    settings = Settings.from_env()
    manifest = {"schema": 1, "klasse": "klasse-05", "stunden": [{
        "id": "stunde-1", "titel": "Brüche", "datum": "2026-12-01",
        "uebungen": [{"set": "teilen", "titel": "Teilen", "url": "/klasse-05/apps/test.html?modus=teilen"}]
    }]}
    catalog = normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05"))
    files = {"klasse-05/apps/test.html": b"test"}
    alt = _publish(classroom, settings, catalog, files)
    mid = next(iter(catalog.items))
    course = _catalog("kurs-zahlen", "Zahlen", kind="course").model_dump(mode="json", by_alias=True)
    course["items"][mid] = {**_item(mid, "Teilen", kind="exercise", category="activity"), "player": "lernapp"}
    course["collections"][0]["sections"][0]["entries"].append(
        {"placement_id": "ex", "material_id": mid})
    _publish(classroom, settings, Catalog.model_validate(course))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        material = f"/classroom/ansichten/{_create(client, 'material', 'klasse-05', 'Mein Zeitstrahl')}"
        kurs = f"/classroom/kurse/{_create(client, 'course', 'kurs-zahlen', 'Zahlenkurs')}"
        overview = client.get("/classroom").text
        assert "Mein Zeitstrahl" in overview and "Zahlenkurs" in overview
        wert = "klasse-05|stunde-1|teilen"
        for path in (material, kurs):
            page = client.get(path).text
            assert f'value="{wert}"' in page
            assert 'class="stundenwahl"' in page and 'data-kopieren' not in page
            preview = client.get(path + "/vorschau").text
            assert wert not in preview and "stundenwahl" not in preview and "Teilen" in preview
        page = client.get(kurs).text
        assert 'https://kurs.example.org/course/course-1' in page
        assert page.count('name="pos"') == 1 and 'GEHEIM' not in page
        def auswahl(path):
            page = client.get(path).text
            return {**dict(re.findall(r'<input type="hidden" name="(planung|stand|fassung)" value="([^"]+)"', page)),
                    "titel": "Üben", "gruppe": "5b", "pos": wert}

        form = auswahl(material)
        assert form["fassung"] == alt
        assert client.post("/classroom/auftraege", data={**form, "pos": "klasse-05|unsichtbar|teilen"}).status_code == 409
        response = client.post("/classroom/auftraege", data=form)
        assert response.status_code == 200
        assert client.post("/classroom/auftraege", data=auswahl(kurs)).status_code == 200
        aid = int(re.search(r"/classroom/auftraege/(\d+)", response.text)[1])
        assert get_auftrag(client.app.state.db, aid)["positionen"][0]["set"] == "teilen"
        assert material + "#uebung-" in client.get(f"/classroom/auftraege/{aid}").text
        for path in (material, kurs):
            assert f'/classroom/auftraege/{aid}#auswertung' in client.get(path).text
        public = _publish_view(client, "material", int(material.split("/")[-1]))
        assert 'data-kopieren' in client.get(material).text
        assert client.post("/classroom/auftraege", data=form).status_code == 409
        form = auswahl(material)
        assert "stundenwahl" not in client.get(public).text
        manifest["stunden"][0]["titel"] = "Rechnen"
        neu = _publish(classroom, settings, normalize_paths_for_release(from_manifest_v1(manifest, "klasse-05")), files)
        assert neu != alt
        assert client.post("/classroom/auftraege", data=form).status_code == 409
        diff = client.get(material + "?vergleich=" + neu).text
        assert 'Neu (1)' in diff and 'Entfallen (1)' in diff and 'Rechnen' in diff
        assert 'name="pos"' not in diff
        assert 'Rechnen' not in client.get(public).text


def test_planung_mehrdeutige_app_und_stufen(classroom, monkeypatch):
    from classroom_core.catalog import from_manifest_v1, normalize_paths_for_release
    from classroom_frontend.unterricht import stufe

    assert stufe("Nr. 4 ★★ Teilen") == 2
    assert stufe("Brüche · Stufe 3") == 3
    assert stufe("Nr. 4 Teilen") == 0
    scope = "klasse-05"
    root = classroom / "webroot"
    (root / scope).mkdir(parents=True)
    monkeypatch.setenv("OM_WEBROOT", str(root))
    settings = Settings.from_env()
    raw = {"schema": 1, "klasse": scope, "stunden": [{
        "id": "stunde-1", "titel": "Brüche", "datum": "2026-12-01",
        "material": [{"name": "intro", "kind": "presentation", "titel": "Einführung", "url": "folien/start.html"}],
        "uebungen": [{"set": k, "titel": f"Stufe {i}", "url": f"/klasse-05/apps/test.html?modus={k}"}
                     for i, k in enumerate(("teilen", "mal"), 1)]
    }]}
    (root / scope / "manifest.json").write_text(json.dumps(raw))
    catalog = normalize_paths_for_release(from_manifest_v1(raw, scope))
    # Alle Dateien, auf die der Katalog verweist, gehören ins Release (auch Folienseiten).
    files = {datei.href: b"test" for item in catalog.items.values() for v in item.versions for datei in v.files}
    _publish(classroom, settings, catalog, {**files, scope + "/apps/test.html": b"test"})
    mid = next(iter(catalog.items))
    course = _catalog("kurs-mathe", "Mathe", kind="course").model_dump(mode="json", by_alias=True)
    course["items"][mid] = {**_item(mid, "Teilen", kind="exercise", category="activity"), "player": "lernapp"}
    course["collections"][0]["sections"][0]["entries"].append({"placement_id": "ex", "material_id": mid})
    _publish(classroom, settings, Catalog.model_validate(course))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        material = f"/classroom/ansichten/{_create(client, 'material', scope)}"
        kurs = f"/classroom/kurse/{_create(client, 'course', 'kurs-mathe')}"
        page = client.get(material).text
        assert 'class="stufenwahl"' in page and page.count('name="pos"') == 2
        assert 'href="/klasse-05/folien/start.html"' in page and "Präsentieren" in page
        assert "folien/start.html" not in client.get(material + "/vorschau").text
        chapter = client.get(kurs).text
        assert 'name="pos"' not in chapter and "Begleitauftrag" in chapter


def test_planung_oeffnet_nur_sichtbare_pdfs(classroom):
    settings = Settings.from_env()
    katalog = _catalog("klasse-05", "Brüche").model_dump(mode="json", by_alias=True)
    files = {}
    for material_id, inhalt in (("doc:public", b"%PDF-blatt"), ("doc:teacher", b"%PDF-intern"),
                                ("doc:solution", b"%PDF-loesung")):
        href = material_id.split(":")[1] + ".pdf"
        files[href] = inhalt
        katalog["items"][material_id]["versions"][0]["files"] = [{"role": "pdf", "href": href}]
    release = _publish(classroom, settings, Catalog.model_validate(katalog), files)
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        view_id = _create(client, "material", "klasse-05")
        detail = f"/classroom/ansichten/{view_id}"
        links = set(re.findall(rf'href="({detail}/pdf/[a-f0-9]{{64}})"', client.get(detail).text))
        assert len(links) == 1
        link = links.pop()
        response = client.get(link)
        assert response.content == b"%PDF-blatt"
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["cache-control"] == "private, no-store"
        for href in ("teacher.pdf", "solution.pdf"):
            token = hashlib.sha256(f"{release}/{href}".encode()).hexdigest()
            assert client.get(f"{detail}/pdf/{token}").status_code == 404
        client.cookies.clear()
        assert client.get(link).status_code == 404


def test_rechte_seite_je_sammlung(classroom):
    settings = Settings.from_env()
    _publish(classroom, settings, _catalog("klasse-05", "Version eins"))
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        _create(client, "material", "klasse-05")
        db = client.app.state.db
        for ident, name, aktiv in ((2, "zwei", 1), (3, "drei", 1), (4, "weg", 0)):
            db.execute("INSERT INTO classroom_lehrer(id, username, passwort_hash, created, rolle, aktiv)"
                       " SELECT ?, ?, passwort_hash, created, 'lehrer', ? FROM classroom_lehrer WHERE id=1",
                       (ident, name, aktiv))
        for ident, recht in ((2, "publish"), (3, "read"), (4, "publish")):
            db.execute("INSERT INTO classroom_view_access(lehrer_id, kind, scope, permission)"
                       " VALUES (?, 'material', 'klasse-05', ?)", (ident, recht))
        db.commit()
        seite = "/classroom/ansichten/rechte/klasse-05"
        uebersicht = client.get("/classroom/ansichten").text
        assert f'href="{seite}"' in uebersicht and "Freigaben verwalten" not in uebersicht
        assert client.get("/classroom/ansichten/rechte?scope=klasse-09").status_code == 200
        assert client.get("/classroom/ansichten/rechte?scope=x").status_code == 404

        def anlegen(vorgang, **daten):
            return client.post(seite + "/codes", follow_redirects=False,
                               data={"vorgang": vorgang, "kind": "klasse", "lerngruppe": "5c", **daten})

        def anzahl():
            return db.execute("SELECT count(*) FROM codes WHERE revoked=0").fetchone()[0]

        erste = anlegen("a" * 20)
        assert erste.status_code == 303 and anlegen("a" * 20).status_code == 303 and anzahl() == 1
        assert "Neue Codes für 5c" in client.get(erste.headers["location"]).text
        admin_code = db.execute("SELECT max(id) FROM codes").fetchone()[0]
        assert anlegen("b" * 20, expires="2000-01-01").status_code == 400
        assert anlegen("c" * 20, kind="einzeln", count="x").status_code == 400

        _login(client, "zwei")
        assert "Neue Codes" not in client.get(erste.headers["location"]).text.split("<h3>")[0]
        assert anlegen("d" * 20).status_code == 303
        eigener = db.execute("SELECT max(id) FROM codes").fetchone()[0]
        db.execute("INSERT INTO events(code_id, ts, received, type, data) VALUES (?, 1, 1, 'session', '{}')", (eigener,))
        db.commit()
        assert client.post(f"{seite}/codes/{admin_code}/entfernen").status_code == 403

        _login(client, "drei")
        gelesen = client.get(seite).text
        assert "5c" in gelesen and "Codes erzeugen" not in gelesen and "Entfernen</summary>" not in gelesen
        assert anlegen("e" * 20).status_code == 404
        assert client.post(f"{seite}/codes/{eigener}/entfernen").status_code == 403
        assert anzahl() == 2

        _login(client, "zwei")
        fremd = f"/classroom/ansichten/rechte/klasse-06/codes/{eigener}/entfernen"
        assert client.post(fremd).status_code == 404
        assert client.post(f"{seite}/codes/{eigener}/entfernen", follow_redirects=False).status_code == 303
        assert anzahl() == 1
        assert not db.execute("SELECT count(*) FROM events WHERE code_id=?", (eigener,)).fetchone()[0]

        _login(client)
        assert "weg · Schreiben · deaktiviert" in client.get(seite).text
        assert client.post("/classroom/ansichten/rechte", follow_redirects=False, data={
            "username": "weg", "scope": "klasse-05", "permission": "none"}).status_code == 303
        assert not db.execute("SELECT 1 FROM classroom_view_access WHERE lehrer_id=4").fetchone()
        assert client.post(f"{seite}/codes/{admin_code}/entfernen", follow_redirects=False).status_code == 303
        db.execute("DELETE FROM codes")
        db.commit()
        assert not db.execute("SELECT count(*) FROM classroom_code_autoren").fetchone()[0]
