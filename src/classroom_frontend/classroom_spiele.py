"""Kompatibilitätsalias für die ausgelagerte Live-Spiele-Integration.

Der Alias zeigt absichtlich auf dasselbe Modulobjekt wie der Adapter. Dadurch
bleiben bestehende Importe und Monkeypatches auf dem gemeinsamen Adapterzustand.
"""

import sys

from .plugin_adapters import live_spiele as _adapter

sys.modules[__name__] = _adapter
