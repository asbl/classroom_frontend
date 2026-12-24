"""Optionaler Abnahmetest für eine lokale Kopie des fertigen Lernstand-Builds."""

import os
from pathlib import Path
import re
import shutil
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from classroom_frontend.lernstand_material import BEREICHE
from classroom_frontend.main import create_app
from material_beispiel import blatt
from test_ansichten import classroom, _login


BEISPIELE = {3: ("Testigel", 0, 1, 3, 14, 8), 5: ("Testfuchs", 4, 2, 0, 3, 10)}


def _ausfuellen(vorlage, ziel):
    """Zwei Zeilen in die heruntergeladene Vorlage einsetzen, Zeile 4 bleibt frei."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(vorlage) as quelle, ZipFile(ziel, "w") as ausgabe:
        for datei in quelle.infolist():
            daten = quelle.read(datei)
            if datei.filename == "xl/worksheets/sheet1.xml":
                blatt = ET.fromstring(daten)
                for nummer, werte in BEISPIELE.items():
                    zeile = blatt.find(f".//{ns}row[@r='{nummer}']")
                    for spalte, wert in zip("ACEGJM", werte, strict=True):
                        zelle = ET.SubElement(zeile, ns + "c", r=f"{spalte}{nummer}",
                                              t="str" if spalte == "A" else "n")
                        ET.SubElement(zelle, ns + "v").text = str(wert)
                    zeile[:] = sorted(zeile, key=lambda z: z.get("r"))
                daten = ET.tostring(blatt, encoding="utf-8")
            ausgabe.writestr(datei, daten)


def _pruefe_pdfs(pfad):
    seiten = {}
    with ZipFile(pfad) as archiv:
        assert sorted(archiv.namelist()) == ["testfuchs.pdf", "testigel.pdf"]
        for name, *punkte in BEISPIELE.values():
            pdf = archiv.read(name.lower() + ".pdf")
            text = subprocess.run(["pdftotext", "-", "-"], input=pdf, capture_output=True,
                                  check=True, timeout=30).stdout.decode()
            assert {zeile[0] for zeile in BEISPIELE.values() if zeile[0] in text} == {name}
            brief = "\n".join(text.split("\f")[:2])
            assert sorted(map(int, re.findall(r"(\d+) / 4 Punkte", brief))) == sorted(punkte[:3])
            assert f"Operationsverständnis · {punkte[3]} / 14 Punkte" in brief
            assert f"Zahlverständnis · {punkte[4]} / 14 Punkte" in brief
            seiten[name] = text.count("\f")
    return seiten


def test_lernstand_build(classroom, monkeypatch):
    build = os.getenv("TEST_LERNSTAND_BUILD")
    if not build:
        pytest.skip("Kein optionaler Lernstand-Build angegeben")
    from playwright.sync_api import sync_playwright

    root = Path(build).resolve(strict=True)
    monkeypatch.setenv("OM_LERNSTAND_APP", str(root))
    material = classroom / "material"
    breite = 200
    for bereich, stufen in BEREICHE.items():
        for ordner in stufen.values():
            breite += 1
            blatt(material / bereich / ordner / "blatt.pdf", breite)
    monkeypatch.setenv("OM_LERNSTAND_MATERIAL", str(material))
    origin = "https://classroom.example.org"
    basis = "/classroom/lernstand/"
    daten = "/classroom/gruppen/1/erhebungen/daten.json"
    with TestClient(create_app(), base_url=origin, follow_redirects=False) as client, sync_playwright() as pw:
        assert client.get(basis + "foerdermaterial-komplett.zip").status_code == 303
        _login(client)
        komplett = client.get(basis + "foerdermaterial-komplett.zip")
        assert komplett.content.startswith(b"PK") and "no-store" in komplett.headers["cache-control"]
        katalog = client.get(basis + "catalog.json").json()["materials"]
        assert katalog
        for eintrag in katalog:
            assert client.get(basis + eintrag["url"]).content.startswith(b"%PDF-")
        client.post("/classroom/gruppen", data={"name": "5a"}, headers={"origin": origin})
        client.post("/classroom/gruppen/1", data={"aktion": "hinzufuegen", "kuerzel": "Igel"},
                    headers={"origin": origin})
        client.post("/classroom/gruppen/1/erhebungen", headers={"origin": origin}, data={
            "datum": "2025-01-01", **{f"p1_{i}": w for i, w in enumerate((1, 2, 3, 4, 5))}})
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        fehler = []
        page.on("pageerror", lambda exc: fehler.append(str(exc)))

        def dispatch(route):
            req = route.request
            if (req.method != "GET" or not req.url.startswith((origin + basis, origin + daten))
                    or ("?" in req.url and not req.url.endswith("?gruppe=1"))
                    or req.post_data_buffer is not None):
                fehler.append("Unerwartete Anfrage beim lokalen Export")
                return route.abort()
            response = client.get(req.url)
            if response.status_code != 200:
                fehler.append(response.status_code)
            route.fulfill(status=response.status_code, body=response.content, headers={
                k: v for k, v in response.headers.items() if k not in ("content-length", "content-encoding")})

        page.context.route("**/*", dispatch)
        page.goto(origin + basis)
        assert page.locator('nav[aria-label="Classroom"] a').first.get_attribute("href") == "/classroom"
        for aktion in ("template", "letters", "export"):
            with page.expect_download(timeout=60000) as download:
                page.locator("#" + aktion).click()
            ziel = classroom / ("vorlage.xlsx" if aktion == "template" else aktion + ".zip")
            download.value.save_as(ziel)
            if aktion == "template":
                _ausfuellen(ziel, classroom / "beispiel.xlsx")
                page.locator("#xlsx").set_input_files(classroom / "beispiel.xlsx")
            elif aktion == "letters":
                briefe = _pruefe_pdfs(ziel)
                assert all(n == 2 for n in briefe.values())
            else:
                hefte = _pruefe_pdfs(ziel)
                assert all(hefte[name] > n for name, n in briefe.items())
        page.locator("#reset").click()
        page.locator("#export").wait_for(state="detached")
        assert "Testigel" not in page.locator("body").inner_text()
        # Stand einer Lerngruppe; der freiwillige Name bleibt im Browser.
        page.goto(origin + basis + "?gruppe=1")
        page.get_by_label("Name für Igel").fill("Testdachs")
        page.get_by_label("Name für Igel").blur()
        with page.expect_download(timeout=60000) as download:
            page.locator("#export").click()
        ziel = classroom / "gruppe.zip"
        download.value.save_as(ziel)
        with ZipFile(ziel) as archiv:
            assert archiv.namelist() == ["testdachs.pdf"]
        assert not fehler

        # Bereichskonto: die Seite selbst muss das Abmelden zulassen (Richtlinien der App eingeschlossen).
        client.post("/classroom/lehrer/bereichskonten", headers={"origin": origin},
                    data={"username": "lernstand", "password": "gemeinsam-123", "recht": "lernstand"})
        client.cookies.clear()
        client.post("/classroom/login", headers={"origin": origin},
                    data={"username": "lernstand", "password": "gemeinsam-123"})
        abgemeldet = []

        def abmelden(route):
            abgemeldet.append(route.request.headers.get("origin"))
            route.fulfill(status=200, body="abgemeldet")

        page.context.route("**/classroom/logout", abmelden)
        page.goto(origin + basis)
        page.get_by_role("button", name="Abmelden").click()
        page.get_by_text("abgemeldet").wait_for()
        assert abgemeldet == [origin]
        browser.close()
