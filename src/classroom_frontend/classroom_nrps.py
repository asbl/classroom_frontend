"""Kompatibilitätsalias für den ausgelagerten NRPS-Adapter."""

import sys

from .plugin_adapters.lti import nrps as _adapter

sys.modules[__name__] = _adapter
