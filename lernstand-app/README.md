# Förderhefte und Elternbriefe (Lernstand 5 Mathematik)

Browser-App von Classroom unter `/classroom/lernstand/`. Excel-Auswertung, Materialauswahl,
PDF-Zusammenführung und ZIP laufen im Browser. Namen sind freiwillig und verlassen das Gerät nicht.

Ergebnisse kommen aus der Excel-Vorlage oder, für Lehrkräfte, aus einer Lerngruppe
(`/classroom/lernstand/?gruppe=<id>`).

```sh
npm ci --allow-remote=root   # xlsx kommt direkt vom Hersteller (Prüfsumme in der Lockdatei)
npm run build && npm test
```

Classroom liefert `dist/` aus `OM_LERNSTAND_APP` aus. Das Fördermaterial gehört nicht in dieses
Repository. Classroom liest es aus `OM_LERNSTAND_MATERIAL` und berechnet Katalog und
Gesamtdownload selbst. Aufbau des Ordners:

```
<fachbereich>/<stufe>/<blatt>.pdf          Arbeitsblatt für Schülerpakete
<fachbereich>/<stufe>/<blatt>-loesung.pdf  nur im Gesamtdownload
```

Fachbereiche `subtraktion`, `multiplikation`, `division` (Stufen `Stufe1`, `Stufe2`),
`operationsverstaendnis` (`Stufe 1a`, `Stufe 1b`, `Stufe 2`, `Stufe 3`) und
`zahlenverstaendnis` (`Stufe 1`, `Stufe 2a`, `Stufe 2b`, `Stufe 3`).
