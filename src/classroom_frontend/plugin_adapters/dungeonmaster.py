"""HTML-Darstellung der Dungeonmaster-Pluginübersicht."""

import html

from classroom_core.plugin_adapters.dungeonmaster import KartenZaehlung, Kartenstand


def kennzahlen(status):
    """Validierte Karten-Zählung als (Werte, Anteile) oder None ohne Zählung."""
    roh = getattr(status, "cards", None)
    if roh is None and getattr(status, "model_extra", None):
        roh = status.model_extra.get("cards")
    if roh is None:
        return None
    if hasattr(roh, "model_dump"):
        roh = roh.model_dump()
    try:
        z = KartenZaehlung.model_validate(roh)
    except ValueError:
        raise ValueError("Ungültige Dungeonmaster-Karten-Zählung.") from None
    gesamt = max(z.total, z.started, z.finished, 1)
    werte = (("Karten", z.total), ("gestartet", z.started), ("fertig", z.finished))
    return werte, (z.finished / gesamt, max(z.started - z.finished, 0) / gesamt)


def karten_tabelle(karten: list[Kartenstand]) -> str:
    """Rendert ausschließlich die vom Adapter validierten Kartenfelder."""
    if not karten:
        return "<p>Noch keine Karten vorhanden.</p>"
    offen = sum(k.stand == "noch nicht gestartet" for k in karten)
    fertig = sum(k.fertig for k in karten)
    aktiv = len(karten) - offen - fertig
    zeilen = []
    for nummer, karte in enumerate(karten, 1):
        hp = "–" if karte.stand == "noch nicht gestartet" else f"{karte.hp} / {karte.hp_max}"
        zeilen.append(f"<tr><th scope='row'>{nummer}</th><td>{html.escape(karte.gruppe)}</td>"
                      f"<td>{html.escape(karte.stand)}</td><td>{hp}</td></tr>")
    return (f"<p><strong>{len(karten)} Karten</strong> · {offen} noch nicht gestartet · "
            f"{aktiv} im Spiel · {fertig} fertig</p>"
            "<table class='liste'><caption>Karten in Druckreihenfolge</caption>"
            "<thead><tr><th scope='col'>Karte</th><th scope='col'>Gruppe</th>"
            "<th scope='col'>Fortschritt</th><th scope='col'>Trefferpunkte</th></tr></thead>"
            "<tbody>" + "".join(zeilen) + "</tbody></table>")
