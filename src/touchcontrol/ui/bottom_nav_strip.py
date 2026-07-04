"""``BottomNavStrip`` – horizontaler Streifen am unteren Bildschirmrand.

Deterministische Gesten (zeit-basiert, unabhaengig von Kivys is_double_tap):
  Wischen links/rechts   → Bank-Navigation (±8 Kanaele)
    Kurzer Tap             → All Solo Off
    Halten >= 0.5 s        → All Mute Off
"""

from __future__ import annotations

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.widget import Widget

from touchcontrol.mcu import McuEncoder
from touchcontrol.mcu.constants import MUTE_BASE, SOLO_BASE
from touchcontrol.midi import MidiBackend

_BANK_L         = 0x2E
_BANK_R         = 0x2F
PIXELS_PER_BANK = 95.0    # px fuer einen Bank-Wechsel (reaktiveres Wischen)
_LP_TIME        = 0.5     # Haltezeit fuer All-Mute-Off


class BottomNavStrip(Widget):
    """Horizontaler Streifen mit Wisch-/Tap-/Halte-Gesten.

    :param backend:     Geoeffnetes MIDI-Backend.
    :param encoder:     MCU-Encoder.
    :param mixer_state: MixerState fuer All-Solo/Mute-Off.
    """

    def __init__(self, backend: MidiBackend, encoder: McuEncoder,
                 mixer_state=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._backend    = backend
        self._encoder    = encoder
        self._mixer      = mixer_state
        self._accum      = 0.0

        # Kanalnamen im Strip aktuell halten.
        if self._mixer is not None:
            for ch in self._mixer.channels:
                ch.add_listener(self._redraw)

        self.bind(pos=self._redraw, size=self._redraw)
        app = App.get_running_app()
        if app is not None:
            for prop in ("accent_color", "widget_bg_color", "secondary_color"):
                if hasattr(app, prop):
                    app.bind(**{prop: self._redraw})
        self._redraw()

    # ── Zeichnen ──────────────────────────────────────────────────────────────

    def _redraw(self, *_args) -> None:
        app = App.get_running_app()
        bg  = getattr(app, "widget_bg_color", [0.08, 0.08, 0.11, 1]) if app else [0.08, 0.08, 0.11, 1]
        sec = getattr(app, "secondary_color", [0.3,  0.3,  0.35, 1]) if app else [0.3, 0.3, 0.35, 1]

        self.canvas.before.clear()
        with self.canvas.before:
            Color(*bg)
            Rectangle(pos=self.pos, size=self.size)
            # Nur eine dezente Trennlinie oben, keine Pfeile.
            Color(*sec[:3], 0.35)
            Line(points=[self.x, self.top - 1, self.right, self.top - 1], width=1)

        self.canvas.after.clear()
        if self._mixer is None:
            return

        accent = getattr(app, "accent_color", [0.0, 0.67, 1.0, 1.0]) if app else [0.0, 0.67, 1.0, 1.0]
        zone_w = self.width / max(1, len(self._mixer.channels))

        with self.canvas.after:
            # Dezente vertikale Trenner fuer die 8 Kanalzonen.
            Color(*sec[:3], 0.25)
            for i in range(1, len(self._mixer.channels)):
                x = self.x + i * zone_w
                Line(points=[x, self.y + 2, x, self.top - 2], width=1)

            # Kanalnamen mittig je Zone.
            for i, ch in enumerate(self._mixer.channels):
                label = ch.name.strip() or f"CH {ch.channel + 1}"
                lbl = CoreLabel(
                    text=label[:7],
                    font_size=max(dp(9), self.height * 0.38),
                    bold=bool(ch.select),
                    color=(accent[0], accent[1], accent[2], 0.98 if ch.select else 0.72),
                )
                lbl.refresh()
                tex = lbl.texture
                if tex is None:
                    continue
                x = self.x + i * zone_w + (zone_w - tex.width) / 2
                y = self.y + (self.height - tex.height) / 2
                Color(1, 1, 1, 1)
                Rectangle(texture=tex, pos=(x, y), size=tex.size)

    # ── Touch (deterministisch, wie Fader) ────────────────────────────────────

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return super().on_touch_down(touch)
        touch.grab(self)
        touch.ud["start_x"]   = touch.x
        touch.ud["last_x"]    = touch.x
        touch.ud["t0"]        = Clock.get_time()
        touch.ud["nav_fired"] = False
        self._accum = 0.0
        return True

    def on_touch_move(self, touch):
        if touch.grab_current is not self:
            return super().on_touch_move(touch)
        dx = touch.x - touch.ud["last_x"]
        touch.ud["last_x"] = touch.x
        self._accum       += dx

        while self._accum >= PIXELS_PER_BANK:
            self._send_bang(_BANK_L)
            touch.ud["nav_fired"] = True
            self._accum -= PIXELS_PER_BANK
        while self._accum <= -PIXELS_PER_BANK:
            self._send_bang(_BANK_R)
            touch.ud["nav_fired"] = True
            self._accum += PIXELS_PER_BANK
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return super().on_touch_up(touch)
        touch.ungrab(self)
        self._accum = 0.0

        # Wischbewegung? Dann keine Tap-/Halte-Aktion.
        if touch.ud.get("nav_fired", False):
            return True

        now      = Clock.get_time()
        duration = now - touch.ud.get("t0", now)

        # Langes Halten -> All-Mute-Off (deterministisch beim Loslassen).
        if duration >= _LP_TIME:
            self._all_mute_off()
            return True

        # Kurzer Tap -> All-Solo-Off
        self._all_solo_off()
        return True

    # ── Aktionen ──────────────────────────────────────────────────────────────

    def _all_mute_off(self) -> None:
        if self._mixer is None:
            return
        for ch in self._mixer.channels:
            if ch.mute:
                self._send_bang(MUTE_BASE + ch.channel)

    def _all_solo_off(self) -> None:
        if self._mixer is None:
            return
        for ch in self._mixer.channels:
            if ch.solo:
                self._send_bang(SOLO_BASE + ch.channel)

    # ── Helfer ────────────────────────────────────────────────────────────────

    def _send_bang(self, note: int) -> None:
        try:
            for msg in self._encoder.button_bang(note):
                self._backend.send(msg)
        except Exception:
            pass
