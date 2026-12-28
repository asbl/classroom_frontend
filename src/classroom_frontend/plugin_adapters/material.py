"""Plugin-Adapter für das Material-Plugin (`classroom.plugin/1`, ID `material`).

Prüft die plugin-eigenen Status- und Übersichtsfelder der Materialwerkstatt und
rendert die Materialübersicht als Tabelle. Quellen, Autorenangaben und Lösungen
werden weder erwartet noch angezeigt.
"""

from __future__ import annotations

import html
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from classroom_core.plugins import Status as CoreStatus

ARTEN = {"worksheet": "Arbeitsblatt", "presentation": "Folien", "qmd": "Dokument"}
LAUNCH_UEBER_KARTEN = True


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class MaterialZaehlung(Payload):
    klassen: int = Field(ge=0)
    stunden: int = Field(ge=0)
    eintraege: int = Field(ge=0)


def validate_status(roh: dict) -> CoreStatus:
    """Validiert den Status inklusive der Material-Zählung, ohne Zusatzfelder zu verlieren."""
    status = CoreStatus.model_validate(roh)
    material = roh.get("material")
    if material is not None:
        try:
            MaterialZaehlung.model_validate(material)
        except ValueError:
            raise ValueError("Ungültige Material-Zählung.") from None
    return status


class Materialkarte(Payload):
    """Nur die öffentlichen Felder eines Materialeintrags; Unbekanntes wird verworfen."""

    model_config = ConfigDict(extra="ignore", frozen=True, strict=True, allow_inf_nan=False)

    klasse: str = Field(pattern=r"^klasse-[0-9]{2}$")
    titel: str = Field(min_length=1, max_length=300)
    kind: Literal["worksheet", "presentation", "qmd"]
    url: str = Field(min_length=1, max_length=1000)
    thumb: str | None = Field(default=None, max_length=1000)

    @field_validator("titel")
    @classmethod
    def _titel(cls, wert: str) -> str:
        wert = wert.strip()
        if not wert:
            raise ValueError("Titel fehlt.")
        return wert

    @field_validator("url", "thumb")
    @classmethod
    def _adresse(cls, wert: str | None) -> str | None:
        if wert is None:
            return None
        if any(zeichen.isspace() or ord(zeichen) < 32 or ord(zeichen) == 127 for zeichen in wert):
            raise ValueError("Ungültige Adresse.")
        try:
            teil = urlsplit(wert)
        except ValueError:
            raise ValueError("Ungültige Adresse.") from None
        if (teil.scheme not in ("http", "https") or not teil.hostname
                or teil.username or teil.password or teil.fragment):
            raise ValueError("Absolute http(s)-Adresse erwartet.")
        return wert


class Materialuebersicht(Payload):
    protocol: Literal["classroom.plugin/1"]
    cards: list[Materialkarte] = Field(max_length=1000)


def validate_overview(roh: dict) -> Materialuebersicht:
    """Validiert und reduziert die Materialübersicht auf die öffentlichen Felder."""
    try:
        return Materialuebersicht.model_validate(roh)
    except ValueError:
        raise ValueError("Ungültige Materialübersicht.") from None


def _klasse_label(klasse: str) -> str:
    return "Klasse " + klasse.removeprefix("klasse-")


def _startbar(karte: Materialkarte) -> bool:
    """Nur Folien mit eigenem Online-Betrachter lassen sich präsentieren.

    Reine PDF-Folien (Link endet auf .pdf) haben kein Deck; die Launch-API lehnt
    sie ab, geöffnet werden sie über „Öffnen“.
    """
    return karte.kind == "presentation" and not urlsplit(karte.url).path.lower().endswith(".pdf")


def karten_tabelle(karten: list[Materialkarte]) -> str:
    """Rendert ausschließlich die vom Adapter validierten Materialfelder."""
    if not karten:
        return "<p>Noch keine Materialien vorhanden.</p>"
    anzahl = "1 Material" if len(karten) == 1 else f"{len(karten)} Materialien"
    klassen = len({karte.klasse for karte in karten})
    klassen_text = "1 Klasse" if klassen == 1 else f"{klassen} Klassen"
    zeilen = []
    for karte in karten:
        art = ARTEN.get(karte.kind, karte.kind)
        vorschau = ""
        if karte.thumb:
            vorschau = (" <a href='%s' rel='noopener noreferrer'>Vorschau</a>"
                        % html.escape(karte.thumb, quote=True))
        starten = ""
        if _startbar(karte):
            starten = (
                " <form method='post' class='inline' action='/classroom/plugins/material/start'>"
                "<input type='hidden' name='url' value='%s'>"
                "<button type='submit'>Präsentieren</button></form>"
                % html.escape(karte.url, quote=True))
        zeilen.append(
            "<tr><th scope='row'>%s</th><td>%s</td><td>%s</td>"
            "<td><a href='%s' rel='noopener noreferrer'>Öffnen</a>%s%s</td></tr>"
            % (html.escape(_klasse_label(karte.klasse)), html.escape(karte.titel),
               html.escape(art), html.escape(karte.url, quote=True), vorschau, starten))
    return (f"<p><strong>{anzahl}</strong> · {klassen_text}</p>"
            "<table class='liste'><caption>Veröffentlichte Materialien</caption>"
            "<thead><tr><th scope='col'>Klasse</th><th scope='col'>Titel</th>"
            "<th scope='col'>Art</th><th scope='col'>Datei</th></tr></thead>"
            "<tbody>" + "".join(zeilen) + "</tbody></table>")
