"""``ThemedAppMixin`` - macht eine Kivy-:class:`~kivy.app.App` theme-faehig.

Die moderne Oberflaeche (Fader, Panner, Buttons, Panels) referenziert in der
KV-Datei reaktive Farb-Properties wie ``app.accent_color``. Damit jede App,
die diese UI nutzt, diese Properties besitzt, werden sie hier gebuendelt.

Verwendung::

    class MeineApp(ThemedAppMixin, App):
        ...

Beim Wechsel von Theme oder DAW-Profil (Settings-Screen) werden lediglich die
Properties dieser Mixin-Klasse aktualisiert - alle KV-Bindungen und die
Canvas-Anweisungen der Widgets zeichnen sich daraufhin automatisch neu.
"""

from __future__ import annotations

import json
from pathlib import Path

from kivy.core.window import Window
from kivy.properties import (
    BooleanProperty,
    ListProperty,
    NumericProperty,
    ObjectProperty,
    StringProperty,
)

from .theme import DEFAULT_DAW, DEFAULT_THEME, THEMES

#: Referenz-Aufloesung (Pi-Display). ui_scale = 1.0 auf diesem Bildschirm.
_REF_W = 1280.0
_REF_H = 800.0
_STYLE_FILE = Path.home() / ".touchcontrol_style.json"


class ThemedAppMixin:
    """Stellt reaktive Theme-Properties und Umschalt-Methoden bereit.

    Muss zusammen mit :class:`kivy.app.App` (einem ``EventDispatcher``)
    verwendet werden, damit die Kivy-Properties funktionieren.
    """

    # Farb-Properties (RGBA). Defaults stammen aus dem Standard-Theme.
    accent_color     = ListProperty(THEMES[DEFAULT_THEME]["accent"])
    secondary_color  = ListProperty(THEMES[DEFAULT_THEME]["secondary"])
    bg_color         = ListProperty(THEMES[DEFAULT_THEME]["bg"])
    widget_bg_color  = ListProperty(THEMES[DEFAULT_THEME]["widget_bg"])
    meter_low_color  = ListProperty(THEMES[DEFAULT_THEME]["meter_low"])
    meter_mid_color  = ListProperty(THEMES[DEFAULT_THEME]["meter_mid"])
    meter_high_color = ListProperty(THEMES[DEFAULT_THEME]["meter_high"])

    # Aktuell gewaehltes Theme bzw. DAW-Skalierungsprofil.
    current_theme_name = StringProperty(DEFAULT_THEME)
    fader_daw          = StringProperty(DEFAULT_DAW)
    # Aktuelles DAW-Profil-Objekt (DawProfile); None = Fallback auf daw_scales.json
    fader_profile      = ObjectProperty(None, allownone=True)
    # Skalierungsfaktor relativ zur Referenzaufloesung 1280x800.
    # 1.0 auf dem Pi-Display, > 1.0 auf groesseren Schirmen.
    ui_scale = NumericProperty(1.0)

    # Persistente Style-Parameter fuer die Faderkappe.
    fader_cap_height_ratio = NumericProperty(0.07)
    fader_cap_width_ratio = NumericProperty(1.5)
    fader_cap_offset_x = NumericProperty(0.0)
    fader_cap_line_width = NumericProperty(4.0)
    fader_cap_corner_radius = NumericProperty(8.0)
    fader_indicator_font_sp = NumericProperty(14.0)
    fader_indicator_offset_x = NumericProperty(-18.0)
    fader_indicator_offset_y = NumericProperty(0.0)
    fader_center_line_width = NumericProperty(1.0)
    fader_center_line_visible = BooleanProperty(True)

    # Persistente Style-Parameter fuer die Fader-Schiene (Ticks + Meter).
    fader_rail_tick_text_size_sp = NumericProperty(10.0)
    fader_rail_tick_text_offset_x = NumericProperty(0.0)
    fader_rail_tick_text_offset_y = NumericProperty(0.0)
    fader_rail_tick_width_scale = NumericProperty(1.0)
    fader_rail_tick_thickness = NumericProperty(3.0)
    fader_rail_tick_offset_x = NumericProperty(0.0)
    fader_meter_width = NumericProperty(12.0)
    fader_meter_offset_x = NumericProperty(0.0)
    fader_meter_opacity = NumericProperty(1.0)

    def set_theme(self, theme_name: str) -> None:
        """Alle Farb-Properties auf das gewaehlte Theme setzen.

        :param theme_name: Schluessel aus :data:`touchcontrol.ui.theme.THEMES`.
            Unbekannte Namen werden ignoriert.
        """
        theme = THEMES.get(theme_name)
        if theme is None:
            return
        self.current_theme_name = theme_name
        self.accent_color = theme["accent"]
        self.secondary_color = theme["secondary"]
        self.bg_color = theme["bg"]
        self.widget_bg_color = theme["widget_bg"]
        self.meter_low_color = theme["meter_low"]
        self.meter_mid_color = theme["meter_mid"]
        self.meter_high_color = theme["meter_high"]

    def set_fader_daw(self, daw_name: str) -> None:
        """DAW-Skalierungsprofil fuer alle Fader umschalten."""
        self.fader_daw = daw_name

    def set_fader_profile(self, profile) -> None:
        """DawProfile-Objekt setzen (hat Vorrang vor daw_scales.json)."""
        self.fader_profile = profile

    def update_ui_scale(self, *_args) -> None:
        """ui_scale aus der aktuellen Fenstergroesse neu berechnen.

        Wird beim App-Start und bei jedem Groessenwechsel aufgerufen.
        1.0 entspricht der Referenzaufloesung 1280x800 (Pi-Display).
        """
        w, h = Window.size
        self.ui_scale = min(w / _REF_W, h / _REF_H)

    # ------------------------------------------------------------------
    # Persistente Style-Settings
    # ------------------------------------------------------------------

    def load_style_settings(self) -> None:
        """Style-Settings aus JSON laden (falls vorhanden)."""
        if not _STYLE_FILE.exists():
            return
        try:
            data = json.loads(_STYLE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return

        # Nur bekannte Keys uebernehmen.
        for key in (
            "fader_cap_height_ratio",
            "fader_cap_width_ratio",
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
            if key in data:
                setattr(self, key, data[key])

        # Legacy-Migration: frueheres AN/AUS-Feld auf Radius ueberfuehren.
        if "fader_cap_corner_radius" not in data and "fader_cap_corner_round" in data:
            try:
                legacy = float(data["fader_cap_corner_round"])
            except Exception:
                legacy = 1.0
            self.fader_cap_corner_radius = 8.0 if legacy >= 0.5 else 0.0

        # Legacy-Migration: alter Auto-Modus (0.0) fuer Tick-Textgroesse.
        if float(getattr(self, "fader_rail_tick_text_size_sp", 10.0)) <= 0.0:
            self.fader_rail_tick_text_size_sp = 10.0

    def save_style_settings(self) -> None:
        """Aktuelle Style-Settings als JSON speichern."""
        payload = {
            "fader_cap_height_ratio": float(self.fader_cap_height_ratio),
            "fader_cap_width_ratio": float(self.fader_cap_width_ratio),
            "fader_cap_offset_x": float(self.fader_cap_offset_x),
            "fader_cap_line_width": float(self.fader_cap_line_width),
            "fader_cap_corner_radius": float(self.fader_cap_corner_radius),
            "fader_indicator_font_sp": float(self.fader_indicator_font_sp),
            "fader_indicator_offset_x": float(self.fader_indicator_offset_x),
            "fader_indicator_offset_y": float(self.fader_indicator_offset_y),
            "fader_center_line_width": float(self.fader_center_line_width),
            "fader_center_line_visible": bool(self.fader_center_line_visible),
            "fader_rail_tick_text_size_sp": float(self.fader_rail_tick_text_size_sp),
            "fader_rail_tick_text_offset_x": float(self.fader_rail_tick_text_offset_x),
            "fader_rail_tick_text_offset_y": float(self.fader_rail_tick_text_offset_y),
            "fader_rail_tick_width_scale": float(self.fader_rail_tick_width_scale),
            "fader_rail_tick_thickness": float(self.fader_rail_tick_thickness),
            "fader_rail_tick_offset_x": float(self.fader_rail_tick_offset_x),
            "fader_meter_width": float(self.fader_meter_width),
            "fader_meter_offset_x": float(self.fader_meter_offset_x),
            "fader_meter_opacity": float(self.fader_meter_opacity),
        }
        try:
            _STYLE_FILE.write_text(
                json.dumps(payload, indent=2, ensure_ascii=True),
                encoding="utf-8",
            )
        except Exception:
            pass
