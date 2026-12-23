"""Lernstand 5: Erhebungen, Fördergruppen, Förderberichte und der eingebundene Lernstand-Build.

Tabellen und Löschfristen bleiben im Core: Schülerdaten müssen auch dann fristgerecht
verschwinden, wenn dieses Plugin abgeschaltet ist.
"""
from .. import erhebungen
from ..lernstand import build_verzeichnis, register_lernstand


def register(app, host) -> None:
    host.menue["lernstand"] = lambda: "/classroom/lernstand/" if build_verzeichnis() else ""
    host.gruppenlinks.append(("erhebungen", "Lernstand 5 Mathematik"))
    register_lernstand(app)
    erhebungen.registrieren(app)
