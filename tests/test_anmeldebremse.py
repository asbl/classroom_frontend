"""Bremse, zweiter Faktor, Rückkehrcode und Lernapps in der Sandbox (Audit 2026-12-25)."""

import re
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
from test_security import ADMIN_PASSWORT, classroom  # noqa: F401

from classroom_core import anmeldebremse, totp
from classroom_core.classroom_basis import create_auftrag
from classroom_frontend import classroom_konten
from classroom_frontend.main import create_app

SCHULE, FREMD, ZUHAUSE = "192.0.2.10", "198.51.100.7", "203.0.113.5"


def _start(monkeypatch):
    monkeypatch.setenv("OM_TRUST_PROXY", "1")
    jetzt = time.time()      # Wartezeiten sollen nicht vom Tempo des Testrechners abhängen
    monkeypatch.setattr(anmeldebremse, "time", SimpleNamespace(time=lambda: jetzt))
    return TestClient(create_app(), base_url="https://classroom.example.org")


def _login(client, ip, passwort="falsch", name="admin"):
    return client.post("/classroom/login", json={"username": name, "password": passwort},
                       headers={"X-Real-IP": ip}).status_code


def _auftrag(client):
    state = client.app.state
    return create_auftrag(state.db, state.settings, lehrer_id=1, titel="T", modus="code", positionen=[],
                          expires="2999-01-01")


def _beitritt(client, code, name, ip=SCHULE, **mehr):
    return client.post("/api/classroom/beitreten", json={"code": code, "pseudonym": name, **mehr},
                       headers={"X-Real-IP": ip})


def test_beitritt_setzt_login_bremse_nicht_zurueck(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        _, code = _auftrag(client)
        stand = []
        for i in range(20):
            stand.append(_login(client, FREMD))
            assert _beitritt(client, code, f"Kind {i}", FREMD).status_code == 200
        assert stand[:5] == [401] * 5 and set(stand[5:]) == {429}


def test_verteiltes_raten_sperrt_die_bekannte_adresse_nicht(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        assert _login(client, ZUHAUSE, ADMIN_PASSWORT) == 200
        stand = [_login(client, f"198.51.100.{i}") for i in range(1, 30)]
        assert stand[-1] == 429                                  # neue Adressen helfen beim Raten nicht
        assert _login(client, ZUHAUSE, ADMIN_PASSWORT) == 200    # die Lehrkraft kommt weiter hinein


def test_fehlversuche_in_der_schule_sperren_lehrkraft_und_klasse_nicht(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        _, code = _auftrag(client)
        assert _login(client, SCHULE, ADMIN_PASSWORT) == 200
        for i in range(30):                                      # Kinder raten an anderen Konten und Codes
            _login(client, SCHULE, name=f"konto{i}")
            assert _beitritt(client, "AAAAAA", "x").status_code == 404
        assert _login(client, SCHULE, ADMIN_PASSWORT) == 200
        assert _beitritt(client, code, "Tisch 1").status_code == 200


def test_bekannte_adresse_steht_nicht_im_klartext_und_ueberlebt_den_neustart(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        assert _login(client, ZUHAUSE, ADMIN_PASSWORT) == 200
        zeilen = client.app.state.db.execute("SELECT * FROM anmelde_herkunft").fetchall()
        assert zeilen and ZUHAUSE not in repr(zeilen)
    with _start(monkeypatch) as client:
        assert [_login(client, ZUHAUSE) for _ in range(8)] == [401] * 8       # großzügiger Zähler
        client.app.state.db.execute("UPDATE anmelde_herkunft SET zuletzt=zuletzt-31*86400")
        assert [_login(client, ZUHAUSE) for _ in range(6)][-1] == 429         # nach 30 Tagen wieder fremd


def test_gleichzeitige_anmeldungen_kommen_nicht_an_der_bremse_vorbei(classroom, monkeypatch):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor
    echt = classroom_konten._check_pass
    monkeypatch.setattr(classroom_konten, "_check_pass", lambda pw, h: time.sleep(0.3) or echt(pw, h))
    with _start(monkeypatch) as client, ThreadPoolExecutor(20) as pool:
        stand = list(pool.map(lambda _: _login(client, FREMD), range(20)))
        assert stand.count(401) == 5 and stand.count(429) == 15


def test_zweiter_faktor_zaehlt_ueber_neue_anmeldungen(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        geheim = totp.new_secret()
        with client.app.state.db as db:
            db.execute("INSERT INTO teacher_settings VALUES('classroom_totp:admin',?)", (geheim,))
        nahe = {totp.code_at(geheim, int(time.time()) // 30 + d) for d in range(-2, 4)}
        falsch = [c for c in (f"{n:06d}" for n in range(60)) if c not in nahe]
        stand = []
        for i in range(8):
            _login(client, FREMD, ADMIN_PASSWORT)
            for code in falsch[i * 5:i * 5 + 5]:
                stand.append(client.post("/classroom/2fa", data={"code": code}, headers={"X-Real-IP": FREMD}).status_code)
        assert stand[:6] == [401] * 6 and set(stand[6:]) == {429}
        richtig = totp.code_at(geheim, int(time.time()) // 30)
        antwort = client.post("/classroom/login", headers={"X-Real-IP": FREMD},
                              json={"username": "admin", "password": ADMIN_PASSWORT, "totp": richtig})
        assert antwort.status_code == 429


def test_unbekannter_name_rechnet_wie_ein_bekannter(classroom, monkeypatch):  # noqa: F811
    geprueft = []
    echt = classroom_konten._check_pass
    monkeypatch.setattr(classroom_konten, "_check_pass", lambda pw, h: geprueft.append(h) or echt(pw, h))
    with _start(monkeypatch) as client:
        for name in ("admin", "niemand"):
            assert _login(client, FREMD, name=name) == 401
    assert len(geprueft) == 2 and all(h.startswith("$2") for h in geprueft)


def test_vergebenes_kuerzel_braucht_den_rueckkehrcode(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        auftrag, code = _auftrag(client)
        erst = _beitritt(client, code, "Fuchs").json()
        geheim = erst["rueckkehrcode"]
        fremd = _beitritt(client, code, "Fuchs")
        assert fremd.status_code == 409 and fremd.json()["vergeben"] and "token" not in fremd.json()
        assert geheim not in fremd.text
        assert _beitritt(client, code, "Fuchs", rueckkehrcode=geheim.lower()).json()["token"]
        falsch = "0000" if geheim != "0000" else "1111"
        stand = [_beitritt(client, code, "Fuchs", rueckkehrcode=falsch).status_code for _ in range(8)]
        assert stand[:6] == [409] * 6 and stand[-1] == 429
        assert _beitritt(client, code, "Dachs").json()["rueckkehrcode"] != geheim
        # Die Lehrkraft kann ihn nachsehen, in der Live-Tabelle steht er nicht.
        _login(client, ZUHAUSE, ADMIN_PASSWORT)
        seite = client.get(f"/classroom/auftraege/{auftrag['id']}").text
        assert geheim in seite and geheim not in client.get(f"/classroom/auftraege/{auftrag['id']}/matrix.json").text


def test_lernapps_ohne_release_laufen_in_der_sandbox(classroom, monkeypatch):  # noqa: F811
    with _start(monkeypatch) as client:
        app = client.get("/klasse-katalog/apps/addition.html")
        assert app.status_code == 200 and re.match(r"sandbox (?!.*same-origin)", app.headers["content-security-policy"])
        assert client.get("/klasse-katalog/apps/addition.js").status_code == 200
