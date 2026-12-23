"""Kursplanung: Kursansichten aus dem Katalog, Kursdashboard und Abgleich mit dem Kursraum.

Das externe Plugin ``kurse`` (h5p-courses) spielt H5P-Aufgaben im Classroom ab. Seine Kurse
erscheinen über ``host.kursquellen`` auf derselben Seite „Meine Kurse“.
"""
from .. import kursdashboard, kursuebersicht
from ..classroom_ansichten import register_ansichten
from ..h5p_sync import synchronisation


def register(app, host) -> None:
    host.menue["course"] = kursuebersicht.BASIS
    host.ansichtsarten["course"] = (kursuebersicht.seite, kursdashboard.detail_html)
    host.lebensdauer.append(synchronisation)
    register_ansichten(app, "course")
