"""Erzeugt das eigenständig auslieferbare CSS aus dem Original von online-material."""

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = Path(__file__).parent / "static/classroom-zeitstrahl.css"
SOURCE = ROOT.parent / "online-material/webroot/zeitstrahl.css"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--source", type=Path, default=SOURCE)
    args = parser.parse_args()
    css = ("/* Generiert mit src/classroom_frontend/zeitstrahl_css.py aus online-material/webroot/zeitstrahl.css */\n"
           + args.source.read_text(encoding="utf-8").rstrip()
           + """

/* Freie Ansichtsnamen und lange Titel auch auf kleinen Bildschirmen umbrechen. */
body { overflow-wrap: anywhere; }
h1.status { font-weight: normal; }
.zeile-bilder { flex-wrap: wrap; max-width: 15rem; }
@media (max-width: 34rem) {
  .zeile-bilder { max-width: 100%; }
}
""")
    if args.check:
        if TARGET.read_text(encoding="utf-8") != css:
            parser.error("Zeitstrahl neu erzeugen mit python3 src/classroom_frontend/zeitstrahl_css.py")
    else:
        TARGET.write_text(css, encoding="utf-8")


if __name__ == "__main__":
    main()
