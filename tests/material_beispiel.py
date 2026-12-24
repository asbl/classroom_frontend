"""Erfundene Arbeitsblätter für Tests."""

from pypdf import PdfWriter


def blatt(pfad, breite=200):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    writer.add_blank_page(width=breite, height=300)
    with pfad.open("wb") as ziel:
        writer.write(ziel)
