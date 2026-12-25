"""Gemeinsame Testvorbereitung."""

import bcrypt

# Volle bcrypt-Stärke kostet je Konto oder Anmeldung ~0,25 s und war der größte Teil der
# Testlaufzeit. Nur in Tests gilt die kleinste Stufe; der Anwendungscode bleibt unverändert.
_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda rounds=4, prefix=b"2b": _gensalt(4, prefix)
