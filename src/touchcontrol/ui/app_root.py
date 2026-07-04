"""``build_root`` - baut die komplette Oberflaeche aus Screens + Wisch-Streifen.

Aufbau (horizontal):

    +-------------------------------+------+
    |                               |  o   |
    |         ScreenManager         |  *   |  <- SwipeStrip (rechts, frei)
    |   (Mixer / Settings / ...)    |  o   |
    |                               |      |
    +-------------------------------+------+

Der :class:`~kivy.uix.screenmanager.ScreenManager` fuellt die Hauptflaeche, der
schmale :class:`~touchcontrol.ui.swipe_strip.SwipeStrip` bleibt rechts als freie
Wischflaeche stehen. Die KV-Styling-Datei wird einmalig geladen.
"""

from __future__ import annotations

from pathlib import Path

from kivy.lang import Builder
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen, ScreenManager, SlideTransition

from touchcontrol.midi import MidiBackend
from touchcontrol.mcu import McuEncoder
from touchcontrol.model import MixerState

from .mixer_view import MixerView
from .settings_view import SettingsView
from .style_view import StyleView
from .swipe_strip import SwipeStrip
from .bottom_nav_strip import BottomNavStrip

# Breite des freien Wisch-Streifens am rechten Rand (Pixel).
#: Breite des Wisch-Streifens rechts (dp-unabhaengig, passt sich der Pixeldichte an).
STRIP_WIDTH = dp(34)

#: Hoehe des unteren Navigations-Streifens (dp).
NAV_STRIP_HEIGHT = dp(28)
_KV_LOADED = False


def _ensure_kv_loaded() -> None:
    global _KV_LOADED
    if not _KV_LOADED:
        Builder.load_file(str(Path(__file__).with_name("touchcontrol.kv")))
        _KV_LOADED = True


def build_root(
    mixer_state: MixerState,
    backend: MidiBackend,
    encoder: McuEncoder,
) -> BoxLayout:
    """Erzeugt das Wurzel-Widget mit Mixer-/Settings-Screen und Wisch-Streifen.

    :param mixer_state: Gesamt-Mixer-Zustand (alle ChannelStates).
    :param backend: MIDI-Backend.
    :param encoder: MCU-Encoder.
    :returns: Ein horizontales :class:`~kivy.uix.boxlayout.BoxLayout`.
    """
    _ensure_kv_loaded()

    manager = ScreenManager(transition=SlideTransition(duration=0.22))

    mixer_screen = Screen(name="mixer")
    mixer_screen.add_widget(
        MixerView(mixer_state=mixer_state, backend=backend, encoder=encoder)
    )
    manager.add_widget(mixer_screen)

    settings_screen = Screen(name="settings")
    settings_screen.add_widget(SettingsView())
    manager.add_widget(settings_screen)

    style_screen = Screen(name="style")
    style_screen.add_widget(StyleView())
    manager.add_widget(style_screen)

    screen_order = ["mixer", "settings", "style"]

    root = BoxLayout(orientation="horizontal")

    # Linker Bereich: ScreenManager (oben) + Navigations-Streifen (unten)
    left = BoxLayout(orientation="vertical")
    left.add_widget(manager)
    left.add_widget(
        BottomNavStrip(
            backend=backend,
            encoder=encoder,
            mixer_state=mixer_state,
            size_hint=(1, None),
            height=NAV_STRIP_HEIGHT,
        )
    )
    root.add_widget(left)
    root.add_widget(
        SwipeStrip(
            manager=manager,
            screen_order=screen_order,
            backend=backend,
            encoder=encoder,
            size_hint=(None, 1),
            width=STRIP_WIDTH,
        )
    )
    return root
