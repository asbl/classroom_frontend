"""Kompatibilitätsalias für den ausgelagerten Deep-Linking-Adapter."""

import sys

from .plugin_adapters.lti import deeplink as _adapter

sys.modules[__name__] = _adapter
