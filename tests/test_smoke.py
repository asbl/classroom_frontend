"""Smoke-Tests für eine frisch installierte Kopie der Anwendung.

Ablauf wie in der README: Secrets in die Umgebung, Classroom-Instanz
provisionieren, erstes Admin-Konto lokal anlegen, App starten.
"""

import os

import pytest
from fastapi.testclient import TestClient

from classroom_core import instances
from classroom_core.config import Settings

from classroom_frontend.admin import create_owner
from classroom_frontend.main import create_app

SECRET_KEYS = ("CODE_PEPPER", "TEACHER_PASSWORD_HASH", "PUBLISH_KEY")
ADMIN_PASSWORT = "Testpasswort-123"


@pytest.fixture
def classroom(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("OM_", "LTI_")) or key in SECRET_KEYS or key.endswith("_FILE"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("OM_PRODUCT", "classroom")
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CODE_PEPPER", "test-pepper")
    monkeypatch.setenv("TEACHER_PASSWORD_HASH", "test-hash")
    monkeypatch.setenv("PUBLISH_KEY", "test-key")
    settings = Settings.from_env()
    instances.provision(settings, tmp_path / "initial", split=False)
    monkeypatch.setenv("OM_DATA_DIR", str(tmp_path / "initial" / "classroom"))
    return tmp_path


def test_erstes_admin_konto(classroom):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with pytest.raises(RuntimeError, match="Bereits eingerichtet"):
        create_owner(settings, "zweites", ADMIN_PASSWORT)


def test_runden_und_feedback(classroom, monkeypatch):
    from classroom_core.classroom_basis import create_auftrag, delete_auftrag
    monkeypatch.setenv('TEACHER_API_TOKEN', 'statistik-test')
    settings = Settings.from_env()
    create_owner(settings, 'admin', ADMIN_PASSWORT)
    with TestClient(create_app(), base_url='https://testserver') as client:
        db = client.app.state.db
        auftrag, code = create_auftrag(db, settings, lehrer_id=1, titel='Privat', modus='code',
            positionen=[{'klasse': 'klasse-05', 'stunde': 'std-1', 'set': 's1', 'url': 'a.html',
                         'titel': 'Lokaler Titel'}], expires='2099-12-31')
        ticket = client.post('/api/classroom/beitreten', json={'code': code, 'pseudonym': 'Testfuchs'}).json()['token']
        auth = {'Authorization': 'Bearer ' + ticket}
        def melden(**daten):
            return client.put('/api/classroom/fortschritt', headers=auth,
                              json={'pos': 0, 'status': 'erledigt', **daten}).status_code
        for runde in ['eins', 'eins', 'zwei', 'drei']:
            assert melden(runde=runde, zaehler={'bearbeitet': 3, 'geloest': 2, 'selbst': 1, 'falsch': 1},
                          ms=3000, fehler={'TEST': 1}) == 200
        assert melden(feedback={'wert': 'hilfreich'}) == 200
        assert melden(feedback={'wert': 'nicht-hilfreich', 'text': '<b>Privat</b>'}) == 200
        assert melden(feedback={'wert': 'hilfreich', 'text': 'x' * 281}) == 400
        assert melden(status='in_arbeit') == 200
        url = '/lehrkraft/api/statistik'
        assert client.get(url, headers=auth).status_code == 401
        antwort = client.get(url, headers={'Authorization': 'Bearer statistik-test'})
        assert antwort.status_code == 200
        assert all(wort not in antwort.text for wort in ['Privat', 'Lokaler Titel', 'Testfuchs', 'kommentar'])
        gruppe, = antwort.json()['pro_set']
        assert (gruppe['n'], gruppe['ok0'], gruppe['okHint'], gruppe['wrong']) == (9, 3, 3, 3)
        assert gruppe['median_ms'] == 1000 and gruppe['erledigt'] == 0
        assert sum(sum(tag.values()) for tag in gruppe['pro_tag'].values()) == 9
        assert gruppe['feedback'] == {'gesamt': 1, 'hilfreich': 0, 'nicht_hilfreich': 1, 'negativquote': None}
        client.post('/classroom/login', data={'username': 'admin', 'password': ADMIN_PASSWORT})
        seite = client.get(f"/classroom/auftraege/{auftrag['id']}")
        assert '&lt;b&gt;Privat&lt;/b&gt;' in seite.text
        assert '3/9 · 33% → 33%' in seite.text
        delete_auftrag(db, auftrag['id'])
        for tabelle in ('classroom_runden', 'classroom_feedback'):
            assert not db.execute(f'SELECT 1 FROM {tabelle}').fetchone()


def test_app_startet(classroom):
    settings = Settings.from_env()
    create_owner(settings, "admin", ADMIN_PASSWORT)
    with TestClient(create_app()) as client:
        assert client.get("/api/health").json() == {"status": "ok", "product": "classroom"}
        response = client.get("/", follow_redirects=False)
        assert response.status_code in (302, 303, 307)
        assert response.headers["location"] == "/classroom.html"
        assert client.get("/classroom.html").status_code == 200
        assert client.get("/klasse-katalog/katalog.json").status_code == 200
        assert client.get("/classroom").status_code == 200
        assert client.get("/classroom/login").status_code == 200
        assert client.post("/classroom/login", data={"username": "admin", "password": "falsch"}
                           ).status_code == 401
        response = client.post("/classroom/login", follow_redirects=False,
                               data={"username": "admin", "password": ADMIN_PASSWORT})
        assert response.status_code == 303
        assert response.headers["location"] == "/classroom"
