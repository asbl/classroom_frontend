"""Gemeinsame Zuordnung für Vergabe und Auswertung."""

# Reihenfolge wie BEREICHE. Die Teststufe ist unabhängig von der Stufe der Lernapp.
# Pro Stufe zuerst der Einstieg, dann eine Alternative oder Vertiefung.
PLAENE = (
    ("subtraktion", {
        "Lücken": ("Ergänzen und entbündeln", "b4_aufgabenfamilien|ergaenzen|3", "b6_schriftlich_subtrahieren|material|2"),
        "ok": ("Rechenwege vergleichen und prüfen", "b3_rechenstrich|geschickt|8", "b6_schriftlich_subtrahieren|probe|3"),
    }),
    ("multiplikation", {
        "Lücken": ("Produkte zerlegen", "c8_punktefeld|zerlegen|1", "c5_malkreuz|malkreuz|2"),
        "ok": ("Geschickt multiplizieren", "c8_punktefeld|waehlen|3", "c6_schriftlich_multiplizieren|selbst|2"),
    }),
    ("division", {
        "Lücken": ("Verteilen und Gruppen bilden", "c4_teilen|verteilen|1", "c4_teilen|aufteilen|2"),
        "ok": ("Division mit der Umkehraufgabe prüfen", "c4_teilen|denmal|5", "c7_schriftlich_dividieren|selbst|3"),
    }),
    ("operationsverstaendnis", {
        "1a": ("Rechenarten in Bildern erkennen", "e6_sachaufgaben|zuordnen|2", "e6_sachaufgaben|skizze|2"),
        "1b": ("Informationen auswählen und ordnen", "e6_sachaufgaben|wichtig|3", "e6_sachaufgaben|fra|4"),
        "2": ("Rechenschritte verbinden", "e6_sachaufgaben|zwei|3", "e6_sachaufgaben|skizze|5"),
        "3": ("Rückwärts denken und Strategien wählen", "e6_sachaufgaben|rueckwaerts|6", "e6_sachaufgaben|fermi|5"),
    }),
    ("zahlenverstaendnis", {
        "1": ("Stellenwerte und Zahlenstrahl verbinden", "a8_stellenwert|material|3", "a5_zahlenstrahl|ablesen|5"),
        "2a": ("Große Zahlen darstellen und schätzen", "a8_stellenwert|material|6", "a12_runden|galerie|4"),
        "2b": ("Ziffern verändern und runden", "a8_stellenwert|verschieben|6", "a12_runden|detektiv|3"),
        "3": ("Teiler und Primzahlen untersuchen", "c14_teilbarkeit|teilerzahl|2", "c14_teilbarkeit|prim|2"),
    }),
)


def _bereiche():
    zuordnung = {}
    for index, (_, stufen) in enumerate(PLAENE):
        for _, *refs in stufen.values():
            for ref in refs:
                app, modus, level = ref.split("|")
                key = f"app|{app}.html|{modus}|{level}"
                zuordnung.setdefault(key, set()).add(index)
    return {key: i for key, indices in zuordnung.items() if len(indices) == 1 for i in indices}


APP_BEREICHE = _bereiche()
