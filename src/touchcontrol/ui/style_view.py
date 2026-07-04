"""Style-Editor fuer Bedienelemente.

Diese View oeffnet sich als eigene Seite ueber den rechten SwipeStrip.
Aktuell wird die Faderkappe bearbeitet; weitere Elemente koennen spaeter
in derselben Struktur ergaenzt werden.
"""

from __future__ import annotations

from typing import Callable

from kivy.app import App
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView


class SwipeNumberField(BoxLayout):
    """Wertfeld: Tap + Wischen hoch/runter aendert den Zahlenwert."""

    def __init__(
        self,
        title: str,
        get_value: Callable[[], float],
        set_value: Callable[[float], None],
        step: float,
        min_value: float,
        max_value: float,
        formatter: Callable[[float], str],
        **kwargs,
    ) -> None:
        super().__init__(orientation="horizontal", spacing=dp(6), size_hint=(1, None), height=dp(31), **kwargs)
        self._get_value = get_value
        self._set_value = set_value
        self._step = step
        self._min = min_value
        self._max = max_value
        self._formatter = formatter

        self._title = Label(
            text=title,
            size_hint=(0.58, 1),
            halign="left",
            valign="middle",
            color=(1, 1, 1, 0.85),
            font_size=sp(13),
        )
        self._title.bind(size=lambda i, *_a: setattr(i, "text_size", i.size))
        self.add_widget(self._title)

        self._value = Label(
            text="",
            size_hint=(0.42, 1),
            halign="center",
            valign="middle",
            color=(1, 1, 1, 0.96),
            font_size=sp(14),
            bold=True,
        )
        self._value.bind(size=lambda i, *_a: setattr(i, "text_size", i.size))
        self.add_widget(self._value)

        self._drag = None
        self.refresh()

    def refresh(self) -> None:
        self._value.text = self._formatter(self._get_value())

    def on_touch_down(self, touch):
        if self._value.collide_point(*touch.pos):
            touch.grab(self)
            self._drag = {
                "start_y": touch.y,
                "start_val": self._get_value(),
                "last_steps": 0,
            }
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is not self or self._drag is None:
            return super().on_touch_move(touch)
        steps = int((touch.y - self._drag["start_y"]) / dp(10))
        if steps != self._drag["last_steps"]:
            new_val = self._drag["start_val"] + steps * self._step
            new_val = max(self._min, min(self._max, new_val))
            self._set_value(new_val)
            self.refresh()
            self._drag["last_steps"] = steps
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self._drag = None
            return True
        return super().on_touch_up(touch)


class StyleView(BoxLayout):
    """Seite zur Bearbeitung der Optik-Parameter."""

    def __init__(self, **kwargs) -> None:
        super().__init__(orientation="vertical", spacing=dp(6), padding=[dp(14), dp(8), dp(14), dp(8)], **kwargs)
        self._app = App.get_running_app()
        self._active_tab = "cap"

        with self.canvas.before:
            self._bg_color = Color(0.05, 0.05, 0.07, 1)
            self._bg_rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

        if self._app is not None and hasattr(self._app, "bg_color"):
            self._bg_color.rgba = self._app.bg_color
            self._app.bind(bg_color=lambda _a, c: setattr(self._bg_color, "rgba", c))

        self._build_ui()

    def _update_bg(self, *_args) -> None:
        self._bg_rect.pos = self.pos
        self._bg_rect.size = self.size

    def _build_ui(self) -> None:
        self.add_widget(self._heading("STYLE"))

        # Oberer Streifen: Tab-Auswahl.
        item_row = BoxLayout(
            orientation="horizontal",
            spacing=dp(12),
            padding=[dp(4), dp(4), dp(4), dp(4)],
            size_hint=(1, None),
            height=dp(52),
        )
        self._cap_tab_btn = Button(
            text="Faderkappe",
            bold=True,
            background_normal="",
            background_down="",
            color=[1, 1, 1, 1],
            font_size=sp(16),
        )
        self._rail_tab_btn = Button(
            text="Fader-Schiene",
            bold=True,
            background_normal="",
            background_down="",
            color=[1, 1, 1, 1],
            font_size=sp(16),
        )
        self._cap_tab_btn.bind(on_release=lambda *_a: self._set_tab("cap"))
        self._rail_tab_btn.bind(on_release=lambda *_a: self._set_tab("rail"))
        item_row.add_widget(self._cap_tab_btn)
        item_row.add_widget(self._rail_tab_btn)
        self.add_widget(item_row)

        self.add_widget(self._heading("Parameter (tap + swipe hoch/runter)", size=sp(14), height=dp(24)))

        self._fields_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False, do_scroll_y=True, bar_width=dp(8))
        self._fields_wrap = BoxLayout(orientation="vertical", spacing=dp(2), size_hint=(1, None))
        self._fields_wrap.bind(minimum_height=lambda i, h: setattr(i, "height", h))
        self._fields_scroll.add_widget(self._fields_wrap)
        self.add_widget(self._fields_scroll)

        self._set_tab("cap")

    def _set_tab(self, tab: str) -> None:
        self._active_tab = tab

        active_bg = [0.05, 0.55, 0.85, 0.95]
        inactive_bg = [0.22, 0.22, 0.28, 0.92]
        self._cap_tab_btn.background_color = active_bg if tab == "cap" else inactive_bg
        self._rail_tab_btn.background_color = active_bg if tab == "rail" else inactive_bg
        self._cap_tab_btn.color = [1, 1, 1, 1] if tab == "cap" else [0.9, 0.9, 0.9, 1]
        self._rail_tab_btn.color = [1, 1, 1, 1] if tab == "rail" else [0.9, 0.9, 0.9, 1]

        self._fields_wrap.clear_widgets()

        if tab == "cap":
            self._build_cap_tab()
        else:
            self._build_rail_tab()

    def _build_cap_tab(self) -> None:
        fields = self._fields_wrap
        fields.add_widget(self._num_field("Kappenhoehe", "fader_cap_height_ratio", 0.005, 0.03, 0.20, lambda v: f"{v:.3f}"))
        fields.add_widget(self._num_field("Kappenbreite", "fader_cap_width_ratio", 0.05, 0.8, 3.0, lambda v: f"{v:.2f}"))
        fields.add_widget(self._num_field("Kappen-Offset X", "fader_cap_offset_x", 1.0, -120.0, 120.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Kappen-Linienbreite", "fader_cap_line_width", 0.2, 1.0, 12.0, lambda v: f"{v:.1f}"))
        fields.add_widget(self._num_field("Eckradius", "fader_cap_corner_radius", 1.0, 0.0, 36.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Indikator-Textgroesse", "fader_indicator_font_sp", 1.0, 8.0, 32.0, lambda v: f"{int(round(v))} sp"))
        fields.add_widget(self._num_field("Indikator-Offset X", "fader_indicator_offset_x", 1.0, -80.0, 80.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Indikator-Offset Y", "fader_indicator_offset_y", 1.0, -80.0, 80.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Mittelstrich-Breite", "fader_center_line_width", 0.2, 0.2, 8.0, lambda v: f"{v:.1f}"))
        fields.add_widget(self._bool_field("Mittelstrich sichtbar", "fader_center_line_visible"))

    def _build_rail_tab(self) -> None:
        fields = self._fields_wrap
        fields.add_widget(self._num_field("Tick-Textgroesse", "fader_rail_tick_text_size_sp", 1.0, 6.0, 28.0, lambda v: f"{int(round(v))} sp"))
        fields.add_widget(self._num_field("Tick-Text Offset X", "fader_rail_tick_text_offset_x", 1.0, -120.0, 120.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Tick-Text Offset Y", "fader_rail_tick_text_offset_y", 1.0, -200.0, 200.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Tick-Laenge", "fader_rail_tick_width_scale", 0.05, 0.2, 3.0, lambda v: f"{v:.2f}"))
        fields.add_widget(self._num_field("Tick-Staerke", "fader_rail_tick_thickness", 0.2, 1.0, 12.0, lambda v: f"{v:.1f}"))
        fields.add_widget(self._num_field("Tick-Offset X", "fader_rail_tick_offset_x", 1.0, -120.0, 120.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Meter-Breite", "fader_meter_width", 0.5, 2.0, 48.0, lambda v: f"{v:.1f}"))
        fields.add_widget(self._num_field("Meter-Offset X", "fader_meter_offset_x", 1.0, -120.0, 120.0, lambda v: f"{v:.0f}"))
        fields.add_widget(self._num_field("Meter-Opazitaet", "fader_meter_opacity", 0.05, 0.0, 1.0, lambda v: f"{v:.2f}"))

    def _heading(self, text: str, size=sp(20), height=dp(30)) -> Label:
        lbl = Label(
            text=text,
            bold=True,
            font_size=size,
            size_hint=(1, None),
            height=height,
            halign="left",
            valign="middle",
            color=(1, 1, 1, 0.92),
        )
        lbl.bind(size=lambda i, *_a: setattr(i, "text_size", i.size))
        return lbl

    def _set_and_save(self, key: str, value) -> None:
        if self._app is None:
            return
        setattr(self._app, key, value)
        if hasattr(self._app, "save_style_settings"):
            self._app.save_style_settings()

    def _num_field(
        self,
        title: str,
        key: str,
        step: float,
        min_v: float,
        max_v: float,
        fmt: Callable[[float], str],
    ) -> SwipeNumberField:
        return SwipeNumberField(
            title=title,
            get_value=lambda k=key: float(getattr(self._app, k)),
            set_value=lambda v, k=key: self._set_and_save(k, float(v)),
            step=step,
            min_value=min_v,
            max_value=max_v,
            formatter=fmt,
        )

    def _bool_field(self, title: str, key: str) -> SwipeNumberField:
        def get_val() -> float:
            return 1.0 if bool(getattr(self._app, key)) else 0.0

        def set_val(v: float) -> None:
            self._set_and_save(key, bool(v >= 0.5))

        return SwipeNumberField(
            title=title,
            get_value=get_val,
            set_value=set_val,
            step=1.0,
            min_value=0.0,
            max_value=1.0,
            formatter=lambda v: "AN" if v >= 0.5 else "AUS",
        )
