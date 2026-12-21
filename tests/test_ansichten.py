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

        detail = client.get(f"/classroom/ansichten/{view_id}")
        assert detail.status_code == 200
        assert "Meine Klasse" in detail.text and "Gliederungsvorschau" in detail.text
        assert "Öffentliche Übung" in detail.text and "Version zwei" in detail.text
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
        client.cookies.clear()
        other_public = client.get(other_link).text
        assert "Zweite Sicht" in other_public and "Version zwei" in other_public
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
        assert old != second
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
        assert preview in client.get(detail).text
        draft = client.get(preview)
        assert draft.status_code == 200 and draft.headers["cache-control"] == "no-store"
        assert client.get("/classroom-zeitstrahl.css").status_code == 200
        link = _publish_view(client, "material", ident)
        client.cookies.clear()
        assert client.get(preview, follow_redirects=False).status_code == 303
        page = client.get(link).text
        assert page == draft.text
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
