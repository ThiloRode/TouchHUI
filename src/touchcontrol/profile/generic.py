"""Generisches MCU-Profil – sicherer Fallback fuer unbekannte DAWs.

Verwendet den vollen 14-bit-MIDI-Bereich und eine vereinfachte
Fader-Kennlinie. Dient als Platzhalter, bis eine spezifische DAW
kalibriert und ein eigenes Profil angelegt wurde.
"""

from .base import DawProfile

# Vereinfachte Kennlinie: repraesentative Punkte, die fuer die meisten
# MCU-faehigen DAWs grob stimmen (kein Anspruch auf Praezision).
_FADER_CURVE: tuple[tuple[float, float], ...] = (
    (0.0000, float("-inf")),
    (0.1000, -48.0),
    (0.2000, -36.0),
    (0.3500, -24.0),
    (0.4500, -18.0),
    (0.5500, -12.0),
    (0.6800,  -6.0),
    (0.7500,  -3.0),
    (0.8400,   0.0),   # Unity bei ca. 84 %
    (0.9200,  +3.0),
    (1.0000,  +6.0),
)

#: Generisches Profil – direkt importierbar.
GENERIC_PROFILE = DawProfile(
    name             = "generic",
    max_14bit        = 16383,   # voller MIDI-14-bit-Bereich
    fader_db_curve   = _FADER_CURVE,
    meter_normal_max = 11,
    meter_clip_level = None,
    vpot_center_led  = False,
    connect_steps    = (),
)
