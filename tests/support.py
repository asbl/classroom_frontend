"""Gemeinsame Helper und Fixtures für die Frontend-Tests."""

from datetime import date
import hashlib
import json
import os
import re
import zipfile

from classroom_core import instances
from classroom_core.catalog import Catalog
from classroom_core.catalog.release import ReleaseStore
from classroom_core.config import Settings
from classroom_frontend.admin import create_owner

ADMIN_PASSWORT = "Testpasswort-123"
SECRET_KEYS = ("CODE_PEPPER", "TEACHER_PASSWORD_HASH", "PUBLISH_KEY")

B = "/classroom/gruppen/1"
P = "/classroom/mein"
HEUTE = date.today().isoformat()
FORM = {"titel": "Plus", "lerngruppe": "1", "pos": "app|addition.html|bis20|1",
        "faellig": HEUTE, "aufgabe": "Erkläre die Rechnung", "ziel": "1"}


def provision_classroom(tmp_path, monkeypatch, *, owner=True, base_url="https://classroom.example.org", webroot=False):
    for key in list(os.environ):
        if key.startswith(("OM_", "LTI_")) or key in SECRET_KEYS or key.endswith("_FILE"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OM_PRODUCT", "classroom")
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "data"))
    if base_url is not None:
        monkeypatch.setenv("OM_BASE_URL", base_url)
    monkeypatch.setenv("CODE_PEPPER", "test-pepper")
    monkeypatch.setenv("TEACHER_PASSWORD_HASH", "test-hash")
    monkeypatch.setenv("PUBLISH_KEY", "test-key")
    if webroot:
        root = tmp_path / "webroot"
        (root / "klasse-05" / "apps").mkdir(parents=True)
        (root / "klasse-05" / "apps" / "a1_test.html").write_bytes(b"<html>app</html>")
        monkeypatch.setenv("OM_WEBROOT", str(root))
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    if owner:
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
