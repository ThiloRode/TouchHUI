"""DAW-Profil-Schicht von TouchControl.

Ein ``DawProfile`` kapselt alle DAW-spezifischen Eigenheiten:
Fader-Kennlinie, Meter-Skalierung, VPot-Verhalten und die Verbindungs-
Startsequenz. Die restliche App arbeitet nur gegen dieses Interface.
"""

from .base import DawProfile
from .ableton import ABLETON_PROFILE
from .cubase import CUBASE_PROFILE
from .generic import GENERIC_PROFILE

_PROFILES: dict[str, DawProfile] = {
    "cubase":  CUBASE_PROFILE,
    "ableton": ABLETON_PROFILE,
    "generic": GENERIC_PROFILE,
}


def get_profile(name: str) -> DawProfile:
    """Gibt das Profil fuer den angegebenen DAW-Namen zurueck.

    Gross-/Kleinschreibung wird ignoriert. Unbekannte Namen liefern
    ``GENERIC_PROFILE`` als sicheren Fallback.

    :param name: DAW-Name, z. B. ``"cubase"``, ``"ableton"``.
    :returns: Passendes :class:`DawProfile`-Objekt.
    """
    return _PROFILES.get(name.lower(), GENERIC_PROFILE)


__all__ = [
    "DawProfile",
    "CUBASE_PROFILE",
    "ABLETON_PROFILE",
    "GENERIC_PROFILE",
    "get_profile",
]
