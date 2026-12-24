"""Geschützte Dateiabgaben und Virenprüfung mit temporären Testdaten."""
import pytest

from classroom_frontend.dateiabgabe import LIMIT
from test_ansichten import classroom, _login  # noqa: F401  Fixture
from test_cockpit import B, FORM, P, gruppe


def test_upload(gruppe, scanner):
    c, codes = gruppe
    db = c.app.state.db
    assert c.post("/classroom/auftraege", data=FORM | {"datei":"ja"}).is_success
    assert c.post("/classroom/auftraege", data=FORM).is_success
    assert c.post("/classroom/auftraege", data=FORM | {"datei":"ja", "aufgabe":""}).status_code == 400
    url = P + "/abgabe/1"
    privat = P + "/datei/1"
    lehrer = B + "/datei/1/1"
    def senden(name, daten, route=url):
        return c.post(route, files={"datei": (name, daten, "application/octet-stream")})
    assert senden("x.txt", b"test").status_code == 401
    assert 'type="file"' in c.post(P + "/login", data={"code":codes[0]}).text
    assert senden("test.txt", b"abc", P + "/abgabe/2").status_code == 400
    for name, daten in [("../datei.txt", b"abc"), ("test.png", b"falsch"), ("abc.pdf", b"test"),
                        ("test.exe", b"test"), ("test.txt", b"\x00"), ("x.txt", b"")]:
        assert senden(name, daten).status_code == 400
    assert senden("gross.txt", b"x" * (LIMIT + 1)).status_code == 413
    assert senden("gross.txt", b"x" * (LIMIT + 70000)).status_code == 413
    assert c.post(url, files=[("datei", ("a.txt", b"1")), ("datei", ("b.txt", b"2"))]).status_code == 400
    assert not db.execute("SELECT * FROM classroom_abgaben").fetchall()
    assert scanner["daten"] == []
    daten = b"x" * LIMIT
    assert "Lösung.py" in senden("Lösung.py", daten).text
    assert scanner["daten"] == [daten]
    assert senden("x.txt", b"erneut").status_code == 409
    assert lehrer in c.get(B).text
    for route in [privat, lehrer]:
        res = c.get(route)
        assert res.content == daten
        assert res.headers["content-disposition"].startswith("attachment;")
        assert res.headers["content-disposition"].endswith(".py.txt")
        assert res.headers["x-content-type-options"] == "nosniff"
        assert "no-store" in res.headers["cache-control"]
    assert c.post(B + "/feedback", data=dict(auftrag=1, mitglied=1, version=1, text="Gut")).is_success
    assert "Gut" in c.get(P).text
    assert c.get(B + "/datei/1/2").status_code == 404
    c.post(P + "/login", data={"code":codes[1]})
    assert c.get(privat).status_code == 404 and senden("x.txt", b"a").status_code == 404
    c.post(P + "/logout")
    assert c.get(privat).status_code == 401
    with db:
        db.execute("""INSERT INTO classroom_lehrer(username,passwort_hash,created,rolle)
                      SELECT 'zweite',passwort_hash,created,rolle FROM classroom_lehrer WHERE id=1""")
    c.post("/classroom/logout")
    _login(c, "zweite")
    assert c.get(lehrer).status_code == 404
    with db:
        db.execute("DELETE FROM classroom_mitglieder WHERE id=1")
    assert not db.execute("SELECT * FROM classroom_dateien").fetchall()
    assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_datei_mit_text_und_portalwiderruf(gruppe, scanner):
    c, codes = gruppe
    assert c.post("/classroom/auftraege", data=FORM | {"datei":"ja"}).is_success
    assert "datei&quot;: true" in c.get("/classroom?kopie=1").text
    c.post(P + "/login", data={"code":codes[0]})
    daten = b"%PDF-1.4\n%%EOF"
    res = c.post(P + "/abgabe/1", data={"text": "Meine Antwort"}, files={"datei": ("antwort.pdf", daten)})
    assert "Meine Antwort" in res.text and "antwort.pdf" in res.text
    assert c.get(P + "/datei/1").content == daten
    import re
    stand = re.search(r'name="stand" value="([^"]+)"', c.get(B).text)[1]
    c.post(B, data=dict(aktion="zurueck", id=1, stand=stand))
    assert c.get(P + "/datei/1").status_code == 404
    assert c.get(B + "/datei/1/1").content == daten


@pytest.fixture
def scanner(gruppe, monkeypatch, tmp_path):
    """Echter lokaler Socket mit steuerbarer clamd-Protokollantwort."""
    import socketserver
    from threading import Thread

    test = {"antwort": b"stream: OK\0", "daten": []}

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            assert self.rfile.read(10) == b"zINSTREAM\0"
            daten = bytearray()
            while n := int.from_bytes(self.rfile.read(4), "big"):
                assert n <= 65536
                daten.extend(self.rfile.read(n))
            test["daten"].append(bytes(daten))
            if test["antwort"] is None:
                self.rfile.read(1)  # Timeout im Client schließt die Verbindung.
            else:
                self.wfile.write(test["antwort"])

    pfad = str(tmp_path / "clamd.sock")
    monkeypatch.setenv("OM_CLAMD_SOCKET", pfad)
    with socketserver.UnixStreamServer(pfad, Handler) as server:
        thread = Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield test
        finally:
            server.shutdown()
            thread.join()


def test_virenpruefung(gruppe, scanner, monkeypatch, caplog):
    from classroom_frontend import virenpruefung

    c, codes = gruppe
    db = c.app.state.db
    assert c.post("/classroom/auftraege", data=FORM | {"datei":"ja"}).is_success
    c.post(P + "/login", data={"code":codes[0]})

    def abgeben():
        return c.post(P + "/abgabe/1", data={"text":"privater Text"},
                      files={"datei": ("vertraulich.txt", b"privater Dateiinhalt")})

    for antwort, status in [(b"stream: Testsignatur FOUND\0", 422),
                            (b"stream: Limit ERROR\0", 503),
                            (b"stream: OK", 503), (b"???\0", 503), (b"x"*5000 + b"\0", 503),
                            (None, 503)]:
        scanner["antwort"] = antwort
        monkeypatch.setattr(virenpruefung, "TIMEOUT", .2 if antwort is None else 2)
        res = abgeben()
        assert res.status_code == status and "nicht gespeichert" in res.text
        assert "Testsignatur" not in res.text
        assert scanner["daten"][-1] == b"privater Dateiinhalt"
        assert not db.execute("SELECT * FROM classroom_abgaben").fetchall()
        assert not db.execute("SELECT * FROM classroom_dateien").fetchall()
    with monkeypatch.context() as mp:
        mp.setenv("OM_CLAMD_SOCKET", str(db.total_changes) + "-nicht-vorhanden.sock")
        assert abgeben().status_code == 503
        assert c.post("/classroom/auftraege", data=FORM | {"datei":"ja"}).is_success
        assert c.post(P + "/abgabe/2", data={"text":"Nur Text"}).is_success
        assert "Nur Text" in c.get(P).text
    for wert in ("Testsignatur", "privater Text", "privater Dateiinhalt", "vertraulich.txt"):
        assert wert not in caplog.text
    scanner["antwort"] = b"stream: OK\0"
    assert abgeben().is_success
    assert c.get(P + "/datei/1").content == b"privater Dateiinhalt"
