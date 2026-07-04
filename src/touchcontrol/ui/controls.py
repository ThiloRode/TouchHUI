"""Moderne Touch-Controls fuer den Kanalzug (Design aus der Channelstrip Study).

Enthaelt drei wiederverwendbare Widgets, die in :mod:`touchcontrol.ui` und der
KV-Datei ``touchcontrol.kv`` verwendet werden:

* :class:`ModernFader` - vertikaler Fader mit nicht-linearer dB-Skala,
  offener U-Klammer-Kappe und integriertem dreistufigem Pegelmeter.
* :class:`ModernPanner` - runder Panorama-Regler mit Akzent-Bogen.
* :class:`ChannelToggleButton` - im Theme eingefaerbter Umschalt-Taster.

Anders als in der Study erzeugen diese Widgets **kein** simuliertes Audio.
Der Pegel (:attr:`ModernFader.meter_frac`) und die Reglerwerte werden von der
echten MIDI-Anbindung (``ChannelStripWidget``) gesetzt bzw. ausgelesen. Die
Widgets melden Benutzergesten ueber das jeweilige Wert-Property; der Kanalzug
bindet sich daran und sendet MCU-Nachrichten.
"""

from __future__ import annotations

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp, sp
from kivy.properties import (
    BooleanProperty,
    ListProperty,
    NumericProperty,
    ObjectProperty,
    StringProperty,
)
from kivy.uix.button import Button
from kivy.uix.widget import Widget

from .theme import DEFAULT_DAW, load_daw_scales

# Fallback-Farben, falls die laufende App (noch) keine Theme-Properties hat.
_FALLBACK_WIDGET_BG = [0.08, 0.08, 0.11, 1.0]
_FALLBACK_METER = [
    [0.0, 0.67, 1.0, 0.85],
    [0.2, 0.4, 0.9, 0.85],
    [0.48, 0.17, 0.75, 0.85],
]

# Pegel-Schwellen (Anteil des Reglerwegs) fuer den Farbwechsel des Meters.
_METER_LOW_END = 0.60   # bis hier "leise" (meter_low)
_METER_MID_END = 0.85   # bis hier "nominal" (meter_mid), darueber "peak"


def _app_color(prop: str, fallback: list) -> list:
    """Theme-Farbe der laufenden App lesen, sonst Fallback."""
    app = App.get_running_app()
    if app is not None and hasattr(app, prop):
        return getattr(app, prop)
    return fallback


class ModernFader(Widget):
    """Vertikaler Fader mit dB-Skala, U-Klammer-Kappe und Pegelmeter.

    Der Wert :attr:`value` (0.0 unten .. 1.0 oben) entspricht direkt der
    linearen Faderposition, die per MCU-Pitch-Bend uebertragen wird. Die
    dB-Beschriftung dient nur der Anzeige (DAW legt die echte Kennlinie fest).
    """

    value = NumericProperty(0.0)
    cap_y = NumericProperty(0)
    cap_w = NumericProperty(46)
    cap_h = NumericProperty(30)
    scale_config = ListProperty([])
    db_text = StringProperty("-\u221e")
    meter_frac = NumericProperty(0.0)
    touch_active = BooleanProperty(False)
    # Optionaler Callback: Long-Press (0.6s halten) -> MUTE
    on_long_press  = ObjectProperty(None, allownone=True)
    # Optionaler Callback: Single-Tap (schnelles Antippen) -> SOLO
    on_single_tap  = ObjectProperty(None, allownone=True)
    # Visuelle Zustands-Flags (werden von ChannelStripWidget gesetzt)
    soloed    = BooleanProperty(False)   # farblich hervorgehobene Tick-Linien
    recording = BooleanProperty(False)   # blinkende Tick-Linien
    _TRACK_PAD_DP = 34.0

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._scales = load_daw_scales()
        self.db_points: list[tuple[float, float]] = []
        # Gesture-Tracking
        self._touches: dict  = {}
        self._single_tap_clk = None    # verzoegerter Single-Tap (SOLO)
        self._last_tap_t     = 0.0     # Zeitpunkt des letzten Taps (Doppeltap-Erkennung)
        # Blink-Animation fuer REC
        self._rec_blink      = True    # True = hell, False = dunkel
        self._rec_clock      = None

        # DAW-Profil von der App uebernehmen und auf Wechsel reagieren.
        app = App.get_running_app()
        self._daw = getattr(app, "fader_daw", DEFAULT_DAW) if app else DEFAULT_DAW
        if app is not None:
            for prop in (
                "widget_bg_color",
                "accent_color",
                "meter_low_color",
                "meter_mid_color",
                "meter_high_color",
                "fader_cap_offset_x",
                "fader_cap_line_width",
                "fader_cap_corner_radius",
                "fader_indicator_font_sp",
                "fader_indicator_offset_x",
                "fader_indicator_offset_y",
                "fader_center_line_width",
                "fader_center_line_visible",
                "fader_rail_tick_text_size_sp",
                "fader_rail_tick_text_offset_x",
                "fader_rail_tick_text_offset_y",
                "fader_rail_tick_width_scale",
                "fader_rail_tick_thickness",
                "fader_rail_tick_offset_x",
                "fader_meter_width",
                "fader_meter_offset_x",
                "fader_meter_opacity",
            ):
                if hasattr(app, prop):
                    app.bind(**{prop: self.redraw})
            # Geometrie-Parameter muessen _on_size triggern, nicht nur redraw.
            for prop in ("fader_cap_height_ratio", "fader_cap_width_ratio"):
                if hasattr(app, prop):
                    app.bind(**{prop: self._on_size})
            if hasattr(app, "fader_daw"):
                app.bind(fader_daw=self._on_daw_changed)
            if hasattr(app, "fader_profile"):
                app.bind(fader_profile=self._on_profile_changed)

        self.load_daw_config()
        self.bind(
            pos=self.redraw,
            size=self._on_size,
            value=self.update_geometry,
            meter_frac=self.redraw,
            soloed=self.redraw,
            recording=self._on_recording_changed,
        )
        self._on_size()

    # ------------------------------------------------------------------
    # DAW-Skala
    # ------------------------------------------------------------------

    def _on_daw_changed(self, _app, daw_name: str) -> None:
        self._daw = daw_name
        self.load_daw_config()
        self.redraw()

    def _on_recording_changed(self, _instance, recording: bool) -> None:
        """REC-Blink-Clock starten/stoppen."""
        if self._rec_clock is not None:
            self._rec_clock.cancel()
            self._rec_clock = None
        if recording:
            self._rec_blink = True
            self._rec_clock = Clock.schedule_interval(self._blink_step, 0.35)
        else:
            self._rec_blink = True
            self.redraw()

    def _blink_step(self, _dt) -> None:
        self._rec_blink = not self._rec_blink
        self.redraw()

    def _on_profile_changed(self, _app, _profile) -> None:
        """Wird aufgerufen wenn app.fader_profile gesetzt/geaendert wird."""
        self.load_daw_config()
        self.redraw()

    def load_daw_config(self) -> None:
        """Tick-Stuetzpunkte laden: aus DawProfile wenn vorhanden, sonst daw_scales.json."""
        app     = App.get_running_app()
        profile = getattr(app, "fader_profile", None) if app else None

        if profile is not None:
            # Cubase-spezifische Fader-Skala (gleiche Markierungen wie im Cubase Mixer)
            import math as _math
            # (dB, breiter_strich)
            tick_defs = [
                ( 6,  False),   # +6 dB (Maximum)
                ( 0,  True),    # 0 dB  (Unity, breiter Hauptstrich)
                (-6,  False),
                (-12, False),
                (-18, False),
                (-24, False),
                (-30, False),
                (-40, False),
                (-50, False),
                (-60, False),
            ]
            self.scale_config = [
                {
                    "pos":   profile.db_to_position(float(db)),
                    "label": (f"+{db}" if db > 0 else "0" if db == 0
                              else str(db)),
                    "width": 64 if major else 44,
                }
                for db, major in tick_defs
            ]
            # db_points fuer Interpolation: gesamte Profilkurve, absteigend nach pos
            self.db_points = [
                (pos, (db if not _math.isinf(db) else float("-inf")))
                for pos, db in reversed(profile.fader_db_curve)
            ]
            return

        # Fallback: daw_scales.json
        self.scale_config = self._scales.get(
            self._daw, next(iter(self._scales.values()), [])
        )

        zero_pos = 0.74
        for tick in self.scale_config:
            if tick["label"] == "0":
                zero_pos = tick["pos"]
                break

        points: list[tuple[float, float]] = []
        for tick in self.scale_config:
            pos = tick["pos"]
            lbl = tick["label"]
            if lbl == "00":
                db_val = -96.0
            else:
                val = float(lbl)
                db_val = -val if pos < zero_pos else val
            points.append((pos, db_val))
        points.sort(key=lambda p: p[0], reverse=True)
        self.db_points = points

    # ------------------------------------------------------------------
    # Geometrie / Zeichnen
    # ------------------------------------------------------------------

    def _on_size(self, *_args) -> None:
        # Kappenhoehe proportional zur Faderhoehe, skaliert mit ui_scale.
        # Kein harter Pixel-Cap mehr – dp() sorgt fuer Dichte-Unabhaengigkeit.
        app   = App.get_running_app()
        scale = getattr(app, "ui_scale", 1.0) if app else 1.0
        h_ratio = getattr(app, "fader_cap_height_ratio", 0.07) if app else 0.07
        w_ratio = getattr(app, "fader_cap_width_ratio", 1.5) if app else 1.5
        self.cap_h = max(dp(12) * scale, self.height * h_ratio)
        self.cap_w = min(self.cap_h * w_ratio, self.width * 0.45)
        self.redraw()

    def redraw(self, *_args) -> None:
        self.draw_scale()
        self.update_geometry()

    def _track_geometry(self) -> tuple[float, float]:
        """Stabile Fader-Track-Geometrie (unabhaengig von States/Reconnect)."""
        pad = dp(self._TRACK_PAD_DP)
        track_bottom = self.y + pad
        track_height = self.height - (pad * 2)
        return track_bottom, track_height

    def get_pos_from_db(self, db_val: float) -> float:
        """Inverse Interpolation: dB-Wert -> relative Y-Position (0.0 - 1.0)."""
        if not self.db_points:
            return 0.0
        if db_val >= self.db_points[0][1]:
            return 1.0
        if db_val <= self.db_points[-1][1]:
            return 0.0
        for i in range(len(self.db_points) - 1):
            p1, db1 = self.db_points[i]
            p2, db2 = self.db_points[i + 1]
            if db2 <= db_val <= db1:
                ratio = (db_val - db2) / (db1 - db2)
                return p2 + ratio * (p1 - p2)
        return 0.0

    def get_db_value(self, pos: float) -> float:
        """Relative Position (0.0 - 1.0) -> dB-Wert (abschnittsweise linear)."""
        if not self.db_points:
            return 0.0
        if pos >= 1.0:
            return self.db_points[0][1]
        if pos <= 0.0:
            return float("-inf")
        for i in range(len(self.db_points) - 1):
            p1, db1 = self.db_points[i]
            p2, db2 = self.db_points[i + 1]
            if p2 <= pos <= p1:
                ratio = (pos - p2) / (p1 - p2)
                return db2 + ratio * (db1 - db2)
        return float("-inf")

    def draw_scale(self, *_args) -> None:
        """Hintergrund, Pegelmeter und Skalenstriche in ``canvas.before`` zeichnen."""
        app = App.get_running_app()
        self.canvas.before.clear()
        self.canvas.after.clear()
        with self.canvas.before:
            # 1. Widget-Hintergrund.
            Color(*_app_color("widget_bg_color", _FALLBACK_WIDGET_BG))
            Rectangle(pos=self.pos, size=self.size)

            track_bottom, track_height = self._track_geometry()
            if track_height <= 0:
                return

            # Style-Parameter der Fader-Schiene.
            meter_w = max(2.0, float(getattr(app, "fader_meter_width", 12.0))) if app else 12.0
            meter_offset_x = float(getattr(app, "fader_meter_offset_x", 0.0)) if app else 0.0
            meter_opacity = float(getattr(app, "fader_meter_opacity", 1.0)) if app else 1.0
            meter_opacity = max(0.0, min(1.0, meter_opacity))

            cap_offset_x = float(getattr(app, "fader_cap_offset_x", 0.0)) if app else 0.0
            cap_left_x = self.center_x + cap_offset_x - self.cap_w

            tick_offset_x = float(getattr(app, "fader_rail_tick_offset_x", 0.0)) if app else 0.0
            tick_width_scale = float(getattr(app, "fader_rail_tick_width_scale", 1.0)) if app else 1.0
            tick_width_scale = max(0.2, min(3.0, tick_width_scale))
            tick_thickness = float(getattr(app, "fader_rail_tick_thickness", 3.0)) if app else 3.0
            tick_thickness = max(1.0, min(12.0, tick_thickness))
            tick_text_size_sp = float(getattr(app, "fader_rail_tick_text_size_sp", 10.0)) if app else 10.0
            tick_text_offset_x = float(getattr(app, "fader_rail_tick_text_offset_x", 0.0)) if app else 0.0
            tick_text_offset_y = float(getattr(app, "fader_rail_tick_text_offset_y", 0.0)) if app else 0.0
            tick_text_offset_y_px = dp(tick_text_offset_y)

            # 2. Dreistufiges Pegelmeter.
            if self.meter_frac > 0.0:
                y_meter = track_bottom + track_height * self.meter_frac
                y_low_end = track_bottom + track_height * _METER_LOW_END
                y_mid_end = track_bottom + track_height * _METER_MID_END
                meter_x = self.center_x + meter_offset_x - meter_w / 2

                low = _app_color("meter_low_color", _FALLBACK_METER[0])
                mid = _app_color("meter_mid_color", _FALLBACK_METER[1])
                high = _app_color("meter_high_color", _FALLBACK_METER[2])

                h_low = min(y_meter, y_low_end) - track_bottom
                if h_low > 0:
                    Color(low[0], low[1], low[2], low[3] * meter_opacity)
                    Rectangle(pos=(meter_x, track_bottom), size=(meter_w, h_low))
                if y_meter > y_low_end:
                    h_mid = min(y_meter, y_mid_end) - y_low_end
                    if h_mid > 0:
                        Color(mid[0], mid[1], mid[2], mid[3] * meter_opacity)
                        Rectangle(pos=(meter_x, y_low_end), size=(meter_w, h_mid))
                if y_meter > y_mid_end:
                    h_high = y_meter - y_mid_end
                    if h_high > 0:
                        Color(high[0], high[1], high[2], high[3] * meter_opacity)
                        Rectangle(pos=(meter_x, y_mid_end), size=(meter_w, h_high))

            # 3. Skalenstriche + Labels.
            tick_alpha = (0.35 if not self._rec_blink else 0.85) if self.recording else 0.85
            solo_col = _app_color("accent_color", [0.0, 0.67, 1.0, 1.0])
            for tick in self.scale_config:
                y_pos = track_bottom + track_height * tick["pos"]
                w = tick["width"]
                tick_w = max(6.0, min(w, self.width * 0.5))
                is_zero = tick.get("label", "") in ("0", "+0")

                if self.soloed:
                    Color(solo_col[0], solo_col[1], solo_col[2], (1.0 if is_zero else 0.75) * tick_alpha)
                else:
                    Color(1, 1, 1, (1.0 if is_zero else 0.7) * tick_alpha)
                strich_h = tick_thickness + (1.0 if is_zero else 0.0)
                tick_w_raw = max(6.0, min(w * tick_width_scale, self.width * 0.9))
                Rectangle(
                    pos=(self.center_x + tick_offset_x - tick_w_raw / 2, y_pos),
                    size=(tick_w_raw, strich_h),
                )

                lbl_text = tick.get("label", "")
                if lbl_text:
                    font_px = sp(max(6.0, tick_text_size_sp))
                    lbl = CoreLabel(
                        text=lbl_text,
                        font_size=font_px,
                        bold=is_zero,
                        color=(1, 1, 1, 0.9 if is_zero else 0.55),
                    )
                    lbl.refresh()
                    tex = lbl.texture
                    if tex:
                        x_lbl = cap_left_x - tex.width - 3 + tick_text_offset_x
                        Color(1, 1, 1, 0.9 if is_zero else 0.55)
                        Rectangle(
                            texture=tex,
                            pos=(x_lbl, y_pos - tex.height / 2 + tick_text_offset_y_px),
                            size=tex.size,
                        )

    def update_geometry(self, *_args) -> None:
        """Kappenposition und dB-Text aus dem aktuellen Wert berechnen."""
        track_bottom, track_height = self._track_geometry()
        self.cap_y = track_bottom + track_height * self.value

        db_val = self.get_db_value(self.value)
        if db_val < -80:
            self.db_text = "-\u221e"
        elif db_val > 0.01:
            self.db_text = f"+{db_val:.1f}"
        else:
            self.db_text = f"{db_val:.1f}"

    # ------------------------------------------------------------------
    # Touch-Gesten – deterministische, touchscreen-robuste Erkennung.
    # Entscheidung faellt beim LOSLASSEN anhand der gemessenen Haltezeit:
    #   Ziehen (>10px)        -> Faderposition
    #   Halten >= 0.5 s       -> MUTE (on_long_press)
    #   Kurzer Tap            -> SOLO (on_single_tap), 0.30 s verzoegert
    #   Zweiter Tap < 0.30 s  -> Doppeltap = 0 dB (Unity)
    # Kein Timer feuert waehrend des Haltens -> ein kurzer Tap kann NIE MUTE sein.
    # ------------------------------------------------------------------

    _DTAP_TIME = 0.30   # Zeitfenster fuer Doppeltap
    _LP_TIME   = 0.5    # Haltezeit fuer MUTE (gemessen beim Loslassen)
    _DRAG_PX   = 10.0   # ab dieser Bewegung = Ziehen (kein Tap)

    def _cancel_single(self) -> None:
        if self._single_tap_clk is not None:
            self._single_tap_clk.cancel()
            self._single_tap_clk = None

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return super().on_touch_down(touch)
        if self._touches:            # weiteren Finger ignorieren
            return True
        touch.grab(self)
        self._touches[touch.uid] = {
            "start_y":   touch.y,
            "start_val": self.value,
            "t0":        Clock.get_time(),
            "moved":     False,
        }
        self.touch_active = True
        return True

    def on_touch_move(self, touch):
        if touch.grab_current is not self:
            return super().on_touch_move(touch)
        info = self._touches.get(touch.uid)
        if info is None:
            return True

        if abs(touch.y - info["start_y"]) > self._DRAG_PX and not info["moved"]:
            info["moved"] = True

        if info["moved"]:
            _track_bottom, track_height = self._track_geometry()
            if track_height > 0:
                delta = (touch.y - info["start_y"]) / track_height
                self.value = max(0.0, min(1.0, info["start_val"] + delta))
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return super().on_touch_up(touch)
        touch.ungrab(self)
        info = self._touches.pop(touch.uid, None)
        self.touch_active = False
        if info is None:
            return True

        # Ziehen -> nur Faderbewegung, keine Aktion.
        if info["moved"]:
            return True

        now      = Clock.get_time()
        duration = now - info["t0"]

        # Langes Halten -> MUTE (deterministisch beim Loslassen gemessen).
        if duration >= self._LP_TIME:
            self._cancel_single()
            if self.on_long_press:
                self.on_long_press()
            return True

        # Kurzer Tap: Doppeltap-Erkennung ueber Zeitabstand.
        if self._single_tap_clk is not None and (now - self._last_tap_t) < self._DTAP_TIME:
            # Zweiter Tap kurz nach erstem -> Doppeltap = 0 dB
            self._cancel_single()
            self._snap_to_unity()
        else:
            # Erster Tap -> SOLO verzoegert (falls kein zweiter folgt)
            self._last_tap_t = now
            self._single_tap_clk = Clock.schedule_once(
                self._fire_single_tap, self._DTAP_TIME
            )
        return True

    def _snap_to_unity(self) -> None:
        for pos, db_val in self.db_points:
            if abs(db_val) < 0.01:
                self.value = pos
                break

    def _fire_single_tap(self, _dt=None) -> None:
        self._single_tap_clk = None
        if self.on_single_tap:
            self.on_single_tap()


class ModernPanner(Widget):
    """Runder Panorama-Regler mit Akzent-Bogen.

    :attr:`pan_value` reicht von ``-1.0`` (ganz links) ueber ``0.0`` (Mitte)
    bis ``+1.0`` (ganz rechts). Der Kanalzug rechnet diesen Bereich in die
    relativen MCU-V-Pot-Schritte um.
    """

    pan_value = NumericProperty(0.0)          # -1.0 .. +1.0
    pan_text = StringProperty("C")
    radius = NumericProperty(48)              # Bogenradius (groessenabhaengig)
    active_angle_start = NumericProperty(134)
    active_angle_end = NumericProperty(136)
    touch_active = BooleanProperty(False)
    # Optionaler Callback: Single-Tap (Aktion wird im Kanalzug gebunden)
    on_single_tap = ObjectProperty(None, allownone=True)
    _TAP_MAX_S = 0.25
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.bind(pos=self._on_size, size=self._on_size, pan_value=self.update_pan)
        self.update_pan()

    def _on_size(self, *_args) -> None:
        # Bogen an die kleinste Kante koppeln, damit er immer ins Widget passt.
        self.radius = max(24.0, min(self.width, self.height) * 0.42)
        self.update_pan()

    def update_pan(self, *_args) -> None:
        """Bogen-Winkel und Beschriftung aus dem Pan-Wert ableiten."""
        val = self.pan_value
        pct = int(round(abs(val) * 100))
        if pct == 0:
            self.pan_text = "C"
        elif val < 0:
            self.pan_text = "L" if pct >= 100 else f"L{pct}"
        else:
            self.pan_text = "R" if pct >= 100 else f"R{pct}"

        # Winkel relativ zur unten liegenden Luecke (KV rotiert um 135 Grad).
        if pct == 0:
            self.active_angle_start = 134
            self.active_angle_end = 136
        elif val < 0:
            self.active_angle_start = 135 + val * 135
            self.active_angle_end = 135
        else:
            self.active_angle_start = 135
            self.active_angle_end = 135 + val * 135

    # ------------------------------------------------------------------
    # Touch-Gesten (Ziehen, Doppelklick -> Center, Single-Tap -> Callback)
    # ------------------------------------------------------------------

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            if touch.is_double_tap:
                self.pan_value = 0.0  # zurueck in die Mitte (Center)
                return True
            touch.grab(self)
            touch.ud["start_y"]   = touch.y
            touch.ud["start_x"]   = touch.x
            touch.ud["start_pan"] = self.pan_value
            touch.ud["moved"]     = False
            touch.ud["t0"]        = Clock.get_time()
            self.touch_active = True
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self:
            dx = abs(touch.x - touch.ud.get("start_x", touch.x))
            dy = abs(touch.y - touch.ud.get("start_y", touch.y))
            if dx > dp(6) or dy > dp(6):
                touch.ud["moved"] = True
            delta_pan = ((touch.y - touch.ud["start_y"]) / 150.0) * 2.0
            self.pan_value = max(-1.0, min(1.0, touch.ud["start_pan"] + delta_pan))
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self.touch_active = False
            duration = Clock.get_time() - touch.ud.get("t0", Clock.get_time())
            # Single-Tap: kein Ziehen, kurze Beruehrung -> Callback
            if (
                not touch.ud.get("moved", False)
                and duration <= self._TAP_MAX_S
                and self.on_single_tap
            ):
                self.on_single_tap()
            return True
        return super().on_touch_up(touch)


class ChannelToggleButton(Button):
    """LED-Taster fuer M/S/R/SEL.

    Der Zustand (an/aus) wird ausschliesslich ueber :attr:`active` gesteuert,
    das vom ChannelStripWidget gemaess DAW-Feedback gesetzt wird. Das Widget
    leitet Beruehrungen als ``on_press``-Event weiter (identisch zu Button),
    laesst aber kein lokales Toggle zu - die DAW liefert den echten LED-Zustand.
    """

    active = BooleanProperty(False)
