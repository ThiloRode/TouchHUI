"""``DawProfile`` – DAW-spezifische Kennlinien und Verbindungsparameter.

Ein Profil ist ein unveraenderliches Datenobjekt (frozen dataclass), das
alle Eigenheiten einer DAW kapselt:

* **Fader-Kennlinie**: gemessene (Position, dB)-Paare → Interpolation
* **Meter-Skalierung**: Normierungsmaximum und optionaler Clip-Pegel
* **VPot-Verhalten**: ob der Center-Pan eine Center-LED-Bit setzt
* **Verbindungssequenz**: MIDI-Nachrichten, die nach dem Handshake
  an die DAW gesendet werden (z. B. Cubase-PAN-Toggle)

Alle Profile sind Kivy-frei und vollstaendig mit pytest testbar.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DawProfile:
    """Kapselt alle DAW-spezifischen Eigenheiten.

    :param name: Eindeutiger Bezeichner, z. B. ``"cubase"``.
    :param max_14bit: Hoechster 14-bit-Rohwert, den diese DAW sendet.
        Wird zur Normierung der Faderposition (0.0–1.0) verwendet.
    :param fader_db_curve: Gemessene Kennlinie als Tupel von
        ``(position, db)``-Paaren, aufsteigend nach Position sortiert.
        ``float('-inf')`` steht fuer den unteren Anschlag (−∞ dB).
    :param meter_normal_max: Hoechste MCU-Meter-Stufe, die normalem
        Signalpegel entspricht (beide DAWs: 11 = 0 dBFS).
    :param meter_clip_level: MCU-Stufe, ab der Clipping angezeigt wird.
        ``None`` = DAW sendet keinen Clip-Indikator.
    :param vpot_center_led: Setzt die DAW das Center-LED-Bit (0x40) im
        VPot-Ring-CC, wenn Pan auf Mitte steht?
    :param connect_steps: MIDI-Nachrichten, die nach dem Handshake
        gesendet werden. Jedes Element: ``(delay_ms, b0, b1, ...)``.
        Der ``SurfaceController`` beachtet die Verzoegerungen.
    """

    name:             str
    max_14bit:        int
    fader_db_curve:   tuple[tuple[float, float], ...]
    meter_normal_max: int
    meter_clip_level: int | None
    vpot_center_led:  bool
    connect_steps:    tuple[tuple[int, ...], ...] = field(default=())

    # ── Meter ──────────────────────────────────────────────────────────────────

    def meter_fraction(self, level: int) -> float:
        """Normiert eine MCU-Meter-Stufe auf 0.0–1.0.

        Stufen ueber ``meter_normal_max`` (Clip-Bereich) werden auf 1.0
        begrenzt, damit die UI-Meter-Anzeige nicht ueberlaeuft.

        :param level: MCU-Meter-Stufe 0–15.
        :returns: Normierter Pegel 0.0–1.0.
        """
        if self.meter_normal_max == 0:
            return 0.0
        return min(1.0, level / self.meter_normal_max)

    def is_clip(self, level: int) -> bool:
        """True, wenn ``level`` den Clip-Indikator darstellt.

        :param level: MCU-Meter-Stufe.
        :returns: ``True`` → rote Clip-Anzeige in der UI.
        """
        if self.meter_clip_level is None:
            return False
        return level >= self.meter_clip_level

    # ── Fader-Kennlinie ───────────────────────────────────────────────────────

    def position_to_db(self, position: float) -> float:
        """Interpoliert Faderposition (0.0–1.0) → dB anhand der Messkurve.

        :param position: Normierte Position 0.0 (unten) bis 1.0 (oben).
        :returns: Dezibel-Wert; ``float('-inf')`` am unteren Anschlag.
        """
        curve = self.fader_db_curve
        if not curve:
            return float("-inf")

        position = max(0.0, min(1.0, position))
        positions = [p for p, _ in curve]
        dbs       = [d for _, d in curve]

        if position <= positions[0]:
            return dbs[0]
        if position >= positions[-1]:
            return dbs[-1]

        i  = bisect.bisect_right(positions, position) - 1
        p0, d0 = positions[i],     dbs[i]
        p1, d1 = positions[i + 1], dbs[i + 1]

        # Segment startet bei -inf → gesamtes Segment ist -inf
        if math.isinf(d0) and d0 < 0:
            return float("-inf")

        t = (position - p0) / (p1 - p0)
        return d0 + t * (d1 - d0)

    def db_to_position(self, db: float) -> float:
        """Interpoliert dB → Faderposition (0.0–1.0) anhand der Messkurve.

        :param db: Dezibel-Wert; ``float('-inf')`` liefert 0.0.
        :returns: Normierte Position 0.0–1.0.
        """
        curve = self.fader_db_curve
        if not curve:
            return 0.0

        # Nur endliche Punkte fuer die Interpolation verwenden
        finite = [(p, d) for p, d in curve if not math.isinf(d)]
        if not finite:
            return 0.0

        f_pos = [p for p, _ in finite]
        f_dbs = [d for _, d in finite]

        if math.isinf(db) or db <= f_dbs[0]:
            return curve[0][0]          # unterster Kurvenpunkt (inkl. -inf)
        if db >= f_dbs[-1]:
            return finite[-1][0]        # oberster endlicher Punkt

        i  = bisect.bisect_right(f_dbs, db) - 1
        d0, p0 = f_dbs[i],     f_pos[i]
        d1, p1 = f_dbs[i + 1], f_pos[i + 1]

        t = (db - d0) / (d1 - d0)
        return p0 + t * (p1 - p0)

    # ── Verbindung ────────────────────────────────────────────────────────────

    def on_connect_sequence(self) -> list[tuple[int, list[int]]]:
        """Gibt die Verbindungs-Startsequenz als Liste von (delay_ms, bytes) zurueck.

        Der ``SurfaceController`` sendet diese Nachrichten nach jedem
        erfolgreichen Handshake. Die Verzoegerungen stellen sicher, dass
        die DAW die Tastendr\u00fccke als separate Ereignisse registriert.

        :returns: Liste von ``(delay_ms, bytes)``-Paaren.
            Leere Liste = keine Startsequenz noetig (z. B. Ableton).
        """
        return [(step[0], list(step[1:])) for step in self.connect_steps]
