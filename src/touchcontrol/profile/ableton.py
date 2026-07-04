"""Ableton-Live-Profil – gemessen am 2026-07-03.

Alle Fader-Positionswerte wurden empirisch gegen Ableton Live gemessen
(Kanal 0, virtueller MCU-Port "TC-Calibrate").

Kennzeichen:
* MAX_14BIT = 16383  (Ableton nutzt den vollen MIDI-14-bit-Bereich)
* 0 dB Unity-Position = 85.0 % des Faderwegs
* Meter max. Stufe 11 fuer 0 dBFS; Stufe 12–15 werden NICHT gesendet
* Center-Pan setzt KEIN Center-LED-Bit (kein 0x40 im VPot-Ring-CC)
* Keine Verbindungssequenz noetig – Ableton sendet den Zustand
  automatisch ohne MCU-Handshake-Sysex
"""

from .base import DawProfile

# ── Fader-Kennlinie (empirisch, Ableton → MCU Pitch-Bend) ─────────────────────
# Jeder Eintrag: (Position 0.0–1.0, dB).
# Position = raw_14bit / MAX_14BIT (16383).
_FADER_CURVE: tuple[tuple[float, float], ...] = (
    (0.0000, float("-inf")),  # raw=0
    (0.1035, -48.0),          # raw=1696
    (0.1870, -36.0),          # raw=3064
    (0.3024, -24.0),          # raw=4954
    (0.4000, -18.0),          # raw=6553
    (0.5499, -12.0),          # raw=9009
    (0.5999, -10.0),          # raw=9828
    (0.6999,  -6.0),          # raw=11468
    (0.7748,  -3.0),          # raw=12694
    (0.8499,   0.0),          # raw=13924  ← Unity (0 dB)
    (0.9249,  +3.0),          # raw=15153
    (1.0000,  +6.0),          # raw=16383  ← Maximum
)

#: Fertige Ableton-Profil-Instanz – direkt importierbar.
ABLETON_PROFILE = DawProfile(
    name             = "ableton",
    max_14bit        = 16383,
    fader_db_curve   = _FADER_CURVE,
    meter_normal_max = 11,     # Stufe 11 = 0 dBFS
    meter_clip_level = None,   # Ableton sendet keine Clip-Stufen (12–15)
    vpot_center_led  = False,  # Center-Pan: kein Center-LED-Bit (0x16 = 22)
    connect_steps    = (),     # Keine Startsequenz noetig
)
