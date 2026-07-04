"""``ChannelStripWidget`` - ein einzelner Kanalzug im modernen Design.

Verbindet die optisch aufwendigen Controls aus :mod:`touchcontrol.ui.controls`
(:class:`ModernFader`, :class:`ModernPanner`, :class:`ChannelToggleButton`) mit
der bestehenden bidirektionalen MIDI-Anbindung:

* **Kanalname** (im BottomNavStrip, kommt per LCD-SysEx von der DAW)
* **Panner** (V-Pot, relative MCU-Schritte)
* **Fader** mit integriertem Pegelmeter (Pitch-Bend, dB-Skala)
* **Taster/Gesten** M / S / SEL (feedback-gesteuert, REC deaktiviert)

Das Widget registriert sich als Observer auf dem uebergebenen
:class:`~touchcontrol.model.ChannelState`. Bewegt die DAW den Fader, folgt der
Regler automatisch; umgekehrt sendet eine Benutzergeste sofort die passende
MCU-Nachricht. Ein Touch-Latch verhindert, dass das leicht verzoegerte
DAW-Echo den gerade beruehrten Regler zurueckspringen laesst.
"""

from __future__ import annotations

from kivy.app import App
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout

from touchcontrol.midi import MidiBackend
from touchcontrol.mcu import McuEncoder
from touchcontrol.mcu.constants import (
    MUTE_BASE,
    SELECT_BASE,
    SOLO_BASE,
)
from touchcontrol.model import ChannelState

from .controls import ModernFader, ModernPanner

# Wie viele relative V-Pot-Schritte entsprechen einem vollen Pan-Weg (0.0->1.0)?
# MCU-V-Pots sind relative Encoder; Cubase rechnet Schritte in Pan-Bewegung um.
# Etwas ueber dem theoretischen Minimum, damit der volle Reglerweg die
# Endanschlaege (L100/R100) sicher erreicht - Cubase begrenzt selbst.
PAN_SWEEP_TICKS = 132

# Maximaler Pegel eines MCU-MeterEvents fuer normale Aussteuerung (0 dBFS).
# Beide DAWs (Cubase + Ableton) senden max. Stufe 11 fuer 0 dBFS.
# Cubase nutzt Stufe 12 als Clip-Indikator. Korrekt: /11, nicht /15.
_METER_MAX = 11.0


class ChannelStripWidget(BoxLayout):
    """Ein einzelner Kanalzug im modernen Design.

    :param channel_state: Der Zustand dieses Kanals (Model).
    :param backend: MIDI-Backend fuer das Senden von Faderbewegungen.
    :param encoder: Encoder, der Reglerwerte in Bytes umwandelt.
    """

    def __init__(
        self,
        channel_state: ChannelState,
        backend: MidiBackend,
        encoder: McuEncoder,
        **kwargs,
    ) -> None:
        super().__init__(
            orientation="vertical",
            spacing=dp(6),
            padding=[dp(4), dp(22), dp(4), dp(4)],
            **kwargs,
        )

        self._state = channel_state
        self._backend = backend
        self._encoder = encoder

        # Guard: verhindert Rueckkopplung DAW -> Regler -> Senden -> DAW -> ...
        self._updating_from_daw = False

        # Letzter bekannter Pan-Wert (0.0-1.0) fuer relative V-Pot-Schritte.
        self._pan_value = 0.5
        # Bruchteil-Akkumulator: sammelt nicht ganzzahlige Schrittanteile, damit
        # auch langsame Bewegungen nicht durch Rundung auf 0 verloren gehen.
        self._pan_tick_accum = 0.0

        self._build_ui()

        # Observer registrieren (wird immer im Kivy-Hauptthread aufgerufen).
        channel_state.add_listener(self._on_state_changed)

    # ------------------------------------------------------------------
    # UI aufbauen
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        ch = self._state.channel

        # Hintergrund des Kanalschachts (Theme-Widget-Hintergrund).
        with self.canvas.before:
            self._bg_color = Color(0.08, 0.08, 0.11, 1)
            self._bg_rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

        # Auf Theme-Wechsel reagieren (App liefert widget_bg_color).
        app = App.get_running_app()
        if app is not None and hasattr(app, "widget_bg_color"):
            app.bind(widget_bg_color=self._apply_bg_color)
            self._apply_bg_color(app, app.widget_bg_color)

        # --- Panner (oben, V-Pot) – Doppeltap = Center, Single-Tap = SELECT ---
        self._panner = ModernPanner(size_hint=(1, 0.18))
        self._panner.bind(pan_value=self._on_pan_value)
        self._panner.on_single_tap = self._on_select_pan_tap
        self.add_widget(self._panner)

        # --- Fader mit integriertem Pegelmeter ---
        self._fader = ModernFader(size_hint=(1, 0.82))
        self._fader.bind(value=self._on_fader_value)
        self._fader.on_long_press = self._on_mute_longpress
        self._fader.on_single_tap = self._on_solo_tap
        self.add_widget(self._fader)

    # ------------------------------------------------------------------
    # Hintergrund / Theme

    def _update_bg(self, *_args) -> None:
        self._bg_rect.pos = self.pos
        self._bg_rect.size = self.size

    def _apply_bg_color(self, _app, rgba) -> None:
        self._bg_color.rgba = rgba

    # ------------------------------------------------------------------
    # Fader-Callbacks
    # ------------------------------------------------------------------

    def _on_fader_value(self, _instance, value: float) -> None:
        """Benutzer hat den Fader gezogen -> MCU-Pitch-Bend senden."""
        if not self._updating_from_daw:
            self._state.fader_position = value
            msg = self._encoder.fader_position(self._state.channel, value)
            self._backend.send(msg)

    # ------------------------------------------------------------------
    # Gesture-Callbacks (ersetzen die Buttons)
    # ------------------------------------------------------------------

    def _bang(self, base: int) -> None:
        """Note-Bang (Press+Release) fuer Kanal-Taster senden."""
        note = base + self._state.channel
        for msg in self._encoder.button_bang(note):
            self._backend.send(msg)

    def _on_mute_longpress(self) -> None:
        """Long-Press auf Fader -> MUTE toggling."""
        self._bang(MUTE_BASE)

    def _on_solo_tap(self) -> None:
        """Single-Tap auf Fader -> SOLO toggling."""
        self._bang(SOLO_BASE)

    def _on_select_pan_tap(self) -> None:
        """Single-Tap auf Pan -> SELECT toggling."""
        self._bang(SELECT_BASE)

    # ------------------------------------------------------------------
    # Pan-Callbacks (relative V-Pot-Schritte)
    # ------------------------------------------------------------------

    def _on_pan_value(self, _instance, pan_value: float) -> None:
        """Benutzer hat den Panner bewegt -> relative V-Pot-Schritte senden.

        Der Panner liefert ``-1.0 .. +1.0``; das Modell speichert ``0.0 .. 1.0``.
        """
        if self._updating_from_daw:
            return
        value01 = (pan_value + 1.0) / 2.0
        # Bewegung seit dem letzten Event in (Bruchteil-)Schritte umrechnen und
        # akkumulieren, damit auch viele kleine Bewegungen korrekt aufsummieren.
        self._pan_tick_accum += (value01 - self._pan_value) * PAN_SWEEP_TICKS
        self._pan_value = value01
        # Modell synchron halten.
        self._state.pan = value01
        ticks = int(self._pan_tick_accum)  # schneidet Richtung 0 ab
        if ticks != 0:
            self._pan_tick_accum -= ticks
            self._send_vpot_ticks(ticks)

    def _send_vpot_ticks(self, ticks: int) -> None:
        """V-Pot-Schritte senden, bei Bedarf in 6-bit-Haeppchen aufgeteilt.

        Eine einzelne V-Pot-Nachricht kann nur bis zu 0x3F (63) Schritte
        tragen. Groessere Bewegungen werden auf mehrere Nachrichten verteilt.
        """
        channel = self._state.channel
        schritt = 0x3F if ticks > 0 else -0x3F
        rest = ticks
        while abs(rest) > 0x3F:
            self._backend.send(self._encoder.vpot_rotate(channel, schritt))
            rest -= schritt
        if rest != 0:
            self._backend.send(self._encoder.vpot_rotate(channel, rest))

    # ------------------------------------------------------------------
    # Observer-Callback
    # ------------------------------------------------------------------

    def _on_state_changed(self, state: ChannelState) -> None:
        """ChannelState hat sich geaendert -> UI aktualisieren."""
        self._updating_from_daw = True
        try:
            if not self._fader.touch_active:
                self._fader.value = state.fader_position
            if not self._panner.touch_active:
                self._panner.pan_value = state.pan * 2.0 - 1.0
                self._pan_value = state.pan
            self._fader.meter_frac = max(
                0.0, min(1.0, state.meter_level / _METER_MAX)
            )
            # Visuelle Zustands-Anzeige (ersetzt die alten Button-LEDs)
            # MUTE: gesamter Fader blasser
            self._fader.opacity = 0.10 if state.mute else 1.0
            # SOLO: Tick-Linien farblich hervorgehoben (in ModernFader.draw_scale)
            self._fader.soloed = state.solo
            # REC ist global deaktiviert.
            self._fader.recording = False
        finally:
            self._updating_from_daw = False
