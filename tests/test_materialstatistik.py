"""Materialcodes erscheinen als Lerngruppe mit Statistik; fremde Lehrkräfte sehen nichts."""
import json
from contextlib import closing

from fastapi.testclient import TestClient

from classroom_core import db as datenbank
from classroom_core.codes import create_code
from classroom_core.view_store import grant_access
from classroom_frontend import materialstatistik
from classroom_frontend.main import create_app
from support import _catalog, _create, _login, _publish


def _event(db, code_id, art, data, set_id=None):
    with db:
        db.execute("INSERT INTO events(code_id,ts,received,type,set_id,stunde,data) VALUES(?,1765000000,'x',?,?,'',?)",
                   (code_id, art, set_id, json.dumps(data)))


def test_codegruppe_als_lerngruppe(classroom):
    with TestClient(create_app(), base_url="https://classroom.example.org") as client:
        _login(client)
        db, settings = client.app.state.db, client.app.state.settings
        _publish(classroom, settings, _catalog("klasse-05", "Brüche"))
        _create(client, "material", "klasse-05")
        create_code(db, klasse="klasse-05", lerngruppe="5c", kind="klasse", pepper=settings.code_pepper,
                    expires="2999-07-31")
        create_code(db, klasse="klasse-05", lerngruppe="5d", pepper=settings.code_pepper, expires="2999-07-31")
        _event(db, 1, "session", {})
        _event(db, 1, "task", {"ok": 1, "err": ["TEILER"]}, "bis20")
        # Runde der statischen App: ihre Aufgaben kommen als eigene Events
        _event(db, 1, "round", {"correct": 1, "total": 1}, "bis20")
        _event(db, 1, "round", {"ansicht": 1, "correct": 2, "total": 4, "withHelp": 1}, "bis20")
        _event(db, 2, "task", {"ok": 0, "err": ["FREMD"]}, "bis20")

        overview = client.get("/classroom/gruppen").text
        assert "Aus Materialcodes" in overview and "Klassencode · 1 Anmeldungen" in overview
        assert not db.execute("SELECT 1 FROM classroom_gruppen").fetchall()
        page = client.post("/classroom/gruppen", data={"klasse": "klasse-05", "codegruppe": "5c"})
        assert page.url.path == "/classroom/gruppen/1"
        assert 'id="material"' in page.text and "5</strong> Aufgaben" in page.text
        assert "<strong>2</strong> Runden" in page.text
        assert "3 ohne Hilfe, 1 mit Hilfe, 1 falsch" in page.text
        assert "TEILER (1)" in page.text and "FREMD" not in page.text
        # zweiter Klick legt nichts doppelt an; die Karte ist verschwunden, 5d bleibt
        client.post("/classroom/gruppen", data={"klasse": "klasse-05", "codegruppe": "5c"})
        assert db.execute("SELECT count(*) FROM classroom_gruppen").fetchone()[0] == 1
        overview = client.get("/classroom/gruppen").text
        assert 'value="5c"' not in overview and 'value="5d"' in overview

        with db:
            db.execute("""INSERT INTO classroom_lehrer(username, passwort_hash, created, rolle)
                        SELECT 'andere',passwort_hash,created,'lehrer' FROM classroom_lehrer WHERE id=1""")
        grant_access(db, 1, "andere", "material", "klasse-05", "read")
        _login(client, "andere")
        assert "Aus Materialcodes" not in client.get("/classroom/gruppen").text
        assert client.post("/classroom/gruppen", data={"klasse": "klasse-05", "codegruppe": "5c"}).status_code == 409
        own = client.post("/classroom/gruppen", data={"name": "5c"})
        assert own.status_code == 200 and 'id="material"' not in own.text


def test_auswerten_buendelt_eventabfragen(tmp_path):
    class CountingConnection:
        def __init__(self, db):
            self.db = db
            self.queries = []

        def execute(self, sql, parameters=()):
            self.queries.append(sql)
            return self.db.execute(sql, parameters)

    with closing(datenbank.connect(tmp_path / "material.db")) as db:
        db.executescript("""
            INSERT INTO codes(id,hash,label,klasse,lerngruppe,expires,created) VALUES
              (1,'h1','A','klasse-05','5a','2099-01-01','2026'),
              (2,'h2','B','klasse-05','5a','2099-01-01','2026');
        """)
        _event(db, 1, "task", {"ok": 1}, "s1")
        _event(db, 2, "session", {})
        counting = CountingConnection(db)
        gesamt, _, personen, _ = materialstatistik._auswerten(
            counting, [(1, "A", "einzeln"), (2, "B", "einzeln")], {})
        assert len(counting.queries) == 1
        assert gesamt["aufgaben"] == 1 and gesamt["anmeldungen"] == 1
        assert personen[1]["aufgaben"] == 1 and personen[2]["anmeldungen"] == 1
