"""Vergleich je Förderauftrag und Mitglied der Zielgruppe."""

from dataclasses import dataclass
from datetime import date, timedelta
import json

from classroom_core.lernstand5 import VERLAUF_TAGE, Rundensumme, foerderdaten, rundenstand, schultag
from .foerderplaene import APP_BEREICHE


@dataclass
class Erhebung:
    datum: date
    version: int
    punkte: list[int]


@dataclass
class Vergleich:
    person: int
    alias: str
    gesamt: int
    erledigt: int
    vergabe: date
    basis: Erhebung | None
    nachtest: Erhebung | None
    uebungen: dict[int, list[bool]]
    basis_id: int | None
    kandidaten: dict[int, Erhebung]
    auswahl: int | None
    ergebnisse: dict[int, Rundensumme] | None
    vorgang: str | None = None
    aufbewahren_bis: date | None = None
    mit_tageswerten: bool = False
    ende: date | None = None

    @property
    def fruehestens(self):
        return max(self.vergabe, self.basis.datum) + timedelta(days=1) if self.basis else None


def _tests(db, gid, mid):
    tests = {}
    for person, ident, datum, version, *punkte in db.execute("""
        SELECT m.id,e.id,e.datum,e.version,e.subtraktion,e.multiplikation,e.division,e.operationen,e.zahlen
        FROM classroom_mitglieder m JOIN classroom_lernstand5 e ON e.mitglied=m.id
        WHERE m.gruppe=? AND (? IS NULL OR m.id=?) ORDER BY e.datum""", (gid, mid, mid)):
        tests.setdefault(person, {})[ident] = Erhebung(date.fromisoformat(datum), version, punkte)

    return tests


def _vergleich(person, alias, fertig, vergabe, verlauf, ident, uebungen, auswahl, tage):
    basis = verlauf.get(ident)
    kandidaten = {i: t for i, t in verlauf.items()
                  if basis and t.datum > max(basis.datum, vergabe) and t.version == basis.version}
    nachtest = next(iter(kandidaten.values()), None) if auswahl is None else kandidaten.get(auswahl)
    grenze = nachtest.datum.isoformat() if nachtest else None
    ergebnisse = None
    if tage is not None:
        ergebnisse = {}
        for index, tag, werte in tage:
            if not grenze or tag < grenze:
                ergebnisse[index] = ergebnisse.get(index, Rundensumme()).plus(Rundensumme(*werte))
    gruppen = {}
    for index, tag in uebungen:
        if index is not None:
            gruppen.setdefault(index, []).append(bool(tag and (not grenze or tag < grenze)))
    return Vergleich(person, alias, len(uebungen), fertig, vergabe, basis, nachtest, gruppen,
                     ident, kandidaten, auswahl, ergebnisse)


def foerderstand(db, gid, mid=None):
    rows = foerderdaten(db, date.today().isoformat(), gruppe=gid, mitglied=mid)
    if not rows:
        return {}
    tests = _tests(db, gid, mid)
    result = {}
    for row in rows:
        # Nur für Aufträge vor Migration 19 auf den heutigen Förderplan zurückgreifen.
        indices = (json.loads(row.bereiche) if row.bereiche else
                   [APP_BEREICHE.get(pos.get("set")) for pos in json.loads(row.positionen)])
        uebungen, tage = rundenstand(indices, json.loads(row.runden))
        vergleich = _vergleich(row.person, row.alias, row.erledigt, schultag(row.start),
                              tests.get(row.person, {}), row.test, uebungen, row.auswahl, tage)
        vergleich.vorgang = row.vorgang
        vergleich.ende = date.fromisoformat(row.ende)
        if row.aufbewahren and vergleich.basis:
            vergleich.mit_tageswerten = bool(row.mit_tageswerten)
            vergleich.aufbewahren_bis = vergleich.ende + timedelta(days=VERLAUF_TAGE)
        result.setdefault(row.auftrag, (row.titel, []))[1].append(vergleich)
    return result


def abgeschlossen(db, gid, mid=None):
    rows = db.execute("""SELECT h.id,h.erhebung,h.vergabe,h.ende,h.bis,h.erledigt,h.uebungen,m.id,m.kuerzel,t.werte,
        CASE WHEN n.id IS NOT NULL THEN COALESCE(n.nachtest,0) END
        FROM classroom_lernstand5_verlauf h JOIN classroom_lernstand5 e ON e.id=h.erhebung
        JOIN classroom_mitglieder m ON m.id=e.mitglied
        LEFT JOIN classroom_lernstand5_tageswerte t ON t.verlauf=h.id
        LEFT JOIN classroom_lernstand5_nachtest n ON n.verlauf=h.id AND n.mitglied=m.id
        WHERE m.gruppe=? AND (? IS NULL OR m.id=?) AND h.bis>=? ORDER BY h.ende DESC,h.id DESC""",
        (gid, mid, mid, date.today().isoformat())).fetchall()
    if not rows:
        return
    tests = _tests(db, gid, mid)
    for hid, ident, start, ende, bis, fertig, daten, person, alias, tage, auswahl in rows:
        v = _vergleich(person, alias, fertig, date.fromisoformat(start), tests.get(person, {}),
                       ident, json.loads(daten), auswahl, json.loads(tage) if tage else None)
        if v.basis:
            yield hid, date.fromisoformat(ende), date.fromisoformat(bis), v


def auftragsstand(aktiv, historie):
    """Pro Ausgangstest und Bereich die zugehörigen aktiven und gespeicherten Aufträge."""
    stand = {}
    for aid, (_, personen) in aktiv.items():
        for v in personen:
            if v.basis_id is not None:
                for index in v.uebungen:
                    stand.setdefault((v.basis_id, index), []).append(("aktiv", aid))
    for hid, _, _, v in historie:
        for index in v.uebungen:
            stand.setdefault((v.basis_id, index), []).append(("verlauf", hid))
    return stand


def abgedeckt(aktiv, historie):
    bereiche = {}
    for ident, index in auftragsstand(aktiv, historie):
        bereiche.setdefault(ident, set()).add(index)
    return bereiche


def nachtest_zuordnen(db, gid, mid, form):
    """Innerhalb der Schreibtransaktion Ziel und erlaubte Termine erneut bestimmen."""
    aktiv = "auftrag" in form
    feld = "auftrag" if aktiv else "historie"
    erwartet = {feld, "ausgangstest", "nachtest"}
    if aktiv:
        erwartet.add("vorgang")
    if mid is None or set(form) != erwartet:
        raise ValueError
    ident = int(form[feld])
    if aktiv:
        job = foerderstand(db, gid, mid).get(ident)
        # SQLite kann eine gelöschte Auftragsnummer erneut vergeben.
        if not job or job[1][0].vorgang != form["vorgang"]:
            raise ValueError
        v = job[1][0]
    else:
        v = next((v for hid, _, _, v in abgeschlossen(db, gid, mid) if hid == ident), None)
    if not v or not v.basis or str(v.basis_id) != form["ausgangstest"]:
        raise ValueError
    wahl = form["nachtest"]
    test = None
    if wahl not in ("auto", "offen"):
        test = int(wahl)
        if test not in v.kandidaten:
            raise ValueError
    auftrag, verlauf = (ident, None) if aktiv else (None, ident)
    db.execute("""DELETE FROM classroom_lernstand5_nachtest
                  WHERE mitglied=? AND (auftrag=? OR verlauf=?)""", (mid, auftrag, verlauf))
    if wahl != "auto":
        db.execute("""INSERT INTO classroom_lernstand5_nachtest(auftrag,mitglied,verlauf,basis,nachtest)
                      VALUES(?,?,?,?,?)""", (auftrag, mid, verlauf, v.basis_id, test))
    return f"{feld}-{ident}"
