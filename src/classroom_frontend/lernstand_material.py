"""Katalog und Gesamtarchiv des Fördermaterials direkt aus dem Materialordner.

Regeln wie in der Browser-App (``lernstand-app/src/domain.ts``): ``<bereich>/<stufe>/<blatt>.pdf``,
Lösungen nur im Gesamtarchiv. Die Kennung hängt am Inhalt, damit alte Fassungen nicht im Cache bleiben.
"""

import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from pypdf import PdfReader

# Bereich -> Stufe im Katalog -> Ordnername
BEREICHE = {
    "subtraktion": {"Lücken": "Stufe1", "ok": "Stufe2"},
    "multiplikation": {"Lücken": "Stufe1", "ok": "Stufe2"},
    "division": {"Lücken": "Stufe1", "ok": "Stufe2"},
    "operationsverstaendnis": {s: s for s in ("Stufe 1a", "Stufe 1b", "Stufe 2", "Stufe 3")},
    "zahlenverstaendnis": {s: s for s in ("Stufe 1", "Stufe 2a", "Stufe 2b", "Stufe 3")},
}
# Grenzen der Browser-App
MAX_BYTES, MAX_BLAETTER, MAX_SEITEN = 80 * 1024 * 1024, 150, 100
_LOESUNG = re.compile(r"-l(?:oe|ö)sung\.pdf$", re.IGNORECASE)


class Material(NamedTuple):
    katalog: dict
    dateien: dict  # Kennung -> Pfad
    archiv: bytes


_stand: dict[Path, tuple[tuple, Material]] = {}


def _dateien(root: Path) -> list[Path]:
    """PDFs unter root, ohne symbolische Verknüpfungen."""
    gefunden = []
    for ordner, unterordner, namen in root.walk():
        unterordner[:] = [n for n in unterordner if not (ordner / n).is_symlink()]
        gefunden += [ordner / n for n in namen
                     if n.lower().endswith(".pdf") and not (ordner / n).is_symlink()]
    return sorted(gefunden)


def _natuerlich(text: str) -> list:
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", text)]


def _bauen(root: Path, pfade: list[Path]) -> Material:
    materialien, dateien, hinweise, neueste, summe = [], {}, [], 0.0, 0
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for pfad in pfade:
            rel = pfad.relative_to(root).as_posix()
            daten = pfad.read_bytes()
            archiv.writestr(f"foerdermaterial/{rel}", daten)
            name = unicodedata.normalize("NFC", rel)
            if _LOESUNG.search(name):
                continue
            teile = name.split("/")
            stufe = next((s for s, o in BEREICHE.get(teile[0], {}).items()
                          if len(teile) == 3 and o == teile[1]), None)
            if stufe is None:
                hinweise.append(f"Nicht zugeordnet (Ordnernamen prüfen): {name}")
                continue
            summe += len(daten)
            try:
                seiten = len(PdfReader(io.BytesIO(daten)).pages)
                if not 1 <= seiten <= MAX_SEITEN or summe > MAX_BYTES or len(materialien) >= MAX_BLAETTER:
                    raise ValueError
            except Exception:  # pypdf meldet beschädigte Dateien mit verschiedenen Ausnahmen
                hinweise.append(f"PDF nicht lesbar oder Materialgrenze überschritten: {name}")
                continue
            ident = "material-" + hashlib.sha256(rel.encode() + daten).hexdigest()[:24]
            dateien[ident] = pfad
            neueste = max(neueste, pfad.stat().st_mtime)
            materialien.append({"area": teile[0], "level": stufe, "name": teile[2], "id": ident,
                                "pages": seiten, "url": f"materials/{ident}.pdf"})
    reihenfolge = list(BEREICHE)
    materialien.sort(key=lambda m: (reihenfolge.index(m["area"]), _natuerlich(m["name"]), m["id"]))
    vorhanden = {(m["area"], m["level"]) for m in materialien}
    hinweise += [f"Material fehlt: {bereich} / {stufe}" for bereich, stufen in BEREICHE.items()
                 for stufe in stufen if (bereich, stufe) not in vorhanden]
    stand = (datetime.fromtimestamp(neueste, timezone.utc).isoformat(timespec="seconds")
             if neueste else None)
    return Material({"materialUpdatedAt": stand, "materials": materialien, "issues": hinweise},
                    dateien, puffer.getvalue())


def laden(root: Path | None) -> Material:
    """Aktueller Stand; neu gelesen wird nur, wenn sich Dateien geändert haben."""
    if root is None or not root.is_dir():
        return Material({"materialUpdatedAt": None, "materials": [], "issues": []}, {}, b"")
    pfade = _dateien(root)
    merkmal = tuple((str(p), s.st_mtime_ns, s.st_size) for p in pfade for s in (p.stat(),))
    alt = _stand.get(root)
    if not alt or alt[0] != merkmal:
        _stand[root] = (merkmal, _bauen(root, pfade))
    return _stand[root][1]
