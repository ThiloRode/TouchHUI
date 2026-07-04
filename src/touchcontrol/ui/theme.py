"""Theme- und DAW-Skalierungs-Definitionen fuer die TouchControl-Oberflaeche.

Uebernommen aus der ``Channelstrip Study`` und fuer den Produktivcode in das
Paket integriert. Enthaelt:

* :data:`THEMES` - mehrere Dark-Mode-Farbschemata (Akzent, Hintergrund,
  Widget-Hintergrund, Sekundaerfarbe sowie die dreistufigen Pegel-Farben).
* :func:`load_daw_scales` - laedt die Fader-Tick-Stuetzpunkte je DAW aus der
  ``daw_scales.json`` neben diesem Modul.

Die Farb- und Skalenauswahl wird zur Laufzeit ueber den Settings-Screen
gewechselt (siehe :class:`~touchcontrol.ui.settings_view.SettingsView`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

# Pfad zur DAW-Skalierungs-Konfiguration (liegt neben diesem Modul).
_SCALES_PATH = Path(__file__).with_name("daw_scales.json")

# Standardwerte, falls die Wahl ungueltig ist.
DEFAULT_THEME = "neon_ocean"
DEFAULT_DAW = "LogicPro"


# --- Dark-Mode-Farbschemata --------------------------------------------------
# Jedes Theme buendelt aufeinander abgestimmte RGBA-Werte. Neben Akzent,
# Hintergrund und Widget-Hintergrund sind die Pegelanzeigen-Farben
# (meter_low/mid/high) theme-spezifisch hinterlegt.
THEMES: Dict[str, Dict[str, object]] = {
    "neon_ocean": {
        "name": "Neon Ocean",
        "bg": [0.05, 0.05, 0.07, 1.0],
        "widget_bg": [0.08, 0.08, 0.11, 1.0],
        "accent": [0.0, 0.67, 1.0, 1.0],
        "secondary": [0.48, 0.17, 0.75, 1.0],
        "meter_low": [0.0, 0.67, 1.0, 0.85],
        "meter_mid": [0.2, 0.4, 0.9, 0.85],
        "meter_high": [0.48, 0.17, 0.75, 0.85],
    },
    "cyberpunk": {
        "name": "Cyberpunk 2077",
        "bg": [0.05, 0.03, 0.05, 1.0],
        "widget_bg": [0.09, 0.05, 0.09, 1.0],
        "accent": [1.0, 0.0, 0.5, 1.0],
        "secondary": [1.0, 0.67, 0.0, 1.0],
        "meter_low": [1.0, 0.0, 0.5, 0.85],
        "meter_mid": [1.0, 0.35, 0.25, 0.85],
        "meter_high": [1.0, 0.67, 0.0, 0.85],
    },
    "forest_emerald": {
        "name": "Forest Emerald",
        "bg": [0.04, 0.05, 0.04, 1.0],
        "widget_bg": [0.07, 0.09, 0.07, 1.0],
        "accent": [0.0, 0.9, 0.46, 1.0],
        "secondary": [1.0, 0.8, 0.0, 1.0],
        "meter_low": [0.0, 0.7, 0.35, 0.85],
        "meter_mid": [0.0, 0.9, 0.46, 0.85],
        "meter_high": [1.0, 0.8, 0.0, 0.85],
    },
    "obsidian": {
        "name": "Obsidian Slate",
        "bg": [0.04, 0.04, 0.04, 1.0],
        "widget_bg": [0.08, 0.08, 0.08, 1.0],
        "accent": [0.9, 0.9, 0.9, 1.0],
        "secondary": [0.4, 0.4, 0.4, 1.0],
        "meter_low": [0.35, 0.35, 0.35, 0.85],
        "meter_mid": [0.6, 0.6, 0.6, 0.85],
        "meter_high": [0.9, 0.9, 0.9, 0.85],
    },
    "amber_night": {
        "name": "Amber Night",
        "bg": [0.06, 0.05, 0.03, 1.0],
        "widget_bg": [0.11, 0.08, 0.05, 1.0],
        "accent": [1.0, 0.72, 0.2, 1.0],
        "secondary": [0.84, 0.36, 0.08, 1.0],
        "meter_low": [0.95, 0.62, 0.2, 0.85],
        "meter_mid": [1.0, 0.72, 0.2, 0.85],
        "meter_high": [1.0, 0.35, 0.15, 0.85],
    },
    "ice_blue": {
        "name": "Ice Blue",
        "bg": [0.03, 0.05, 0.07, 1.0],
        "widget_bg": [0.06, 0.1, 0.14, 1.0],
        "accent": [0.45, 0.87, 1.0, 1.0],
        "secondary": [0.0, 0.65, 0.88, 1.0],
        "meter_low": [0.3, 0.78, 0.96, 0.85],
        "meter_mid": [0.45, 0.87, 1.0, 0.85],
        "meter_high": [0.0, 0.65, 0.88, 0.85],
    },
    "sunset_drive": {
        "name": "Sunset Drive",
        "bg": [0.07, 0.03, 0.05, 1.0],
        "widget_bg": [0.12, 0.06, 0.08, 1.0],
        "accent": [1.0, 0.45, 0.32, 1.0],
        "secondary": [1.0, 0.73, 0.36, 1.0],
        "meter_low": [1.0, 0.45, 0.32, 0.85],
        "meter_mid": [1.0, 0.6, 0.32, 0.85],
        "meter_high": [1.0, 0.73, 0.36, 0.85],
    },
    "mint_matrix": {
        "name": "Mint Matrix",
        "bg": [0.03, 0.06, 0.05, 1.0],
        "widget_bg": [0.06, 0.1, 0.08, 1.0],
        "accent": [0.37, 1.0, 0.75, 1.0],
        "secondary": [0.0, 0.75, 0.56, 1.0],
        "meter_low": [0.2, 0.88, 0.65, 0.85],
        "meter_mid": [0.37, 1.0, 0.75, 0.85],
        "meter_high": [0.0, 0.75, 0.56, 0.85],
    },
    "ruby_room": {
        "name": "Ruby Room",
        "bg": [0.07, 0.02, 0.03, 1.0],
        "widget_bg": [0.12, 0.04, 0.06, 1.0],
        "accent": [1.0, 0.28, 0.4, 1.0],
        "secondary": [0.76, 0.12, 0.25, 1.0],
        "meter_low": [0.9, 0.2, 0.35, 0.85],
        "meter_mid": [1.0, 0.28, 0.4, 0.85],
        "meter_high": [0.76, 0.12, 0.25, 0.85],
    },
    "lime_punch": {
        "name": "Lime Punch",
        "bg": [0.04, 0.06, 0.02, 1.0],
        "widget_bg": [0.08, 0.1, 0.04, 1.0],
        "accent": [0.74, 1.0, 0.26, 1.0],
        "secondary": [0.34, 0.8, 0.12, 1.0],
        "meter_low": [0.58, 0.9, 0.2, 0.85],
        "meter_mid": [0.74, 1.0, 0.26, 0.85],
        "meter_high": [0.34, 0.8, 0.12, 0.85],
    },
    "royal_velvet": {
        "name": "Royal Velvet",
        "bg": [0.05, 0.03, 0.08, 1.0],
        "widget_bg": [0.09, 0.06, 0.14, 1.0],
        "accent": [0.74, 0.56, 1.0, 1.0],
        "secondary": [0.44, 0.27, 0.82, 1.0],
        "meter_low": [0.63, 0.46, 0.95, 0.85],
        "meter_mid": [0.74, 0.56, 1.0, 0.85],
        "meter_high": [0.44, 0.27, 0.82, 0.85],
    },
    "steel_teal": {
        "name": "Steel Teal",
        "bg": [0.03, 0.06, 0.07, 1.0],
        "widget_bg": [0.06, 0.11, 0.13, 1.0],
        "accent": [0.35, 0.88, 0.86, 1.0],
        "secondary": [0.1, 0.62, 0.66, 1.0],
        "meter_low": [0.28, 0.76, 0.76, 0.85],
        "meter_mid": [0.35, 0.88, 0.86, 0.85],
        "meter_high": [0.1, 0.62, 0.66, 0.85],
    },
    "mono_terminal": {
        "name": "Mono Terminal",
        "bg": [0.02, 0.02, 0.02, 1.0],
        "widget_bg": [0.06, 0.06, 0.06, 1.0],
        "accent": [0.72, 0.96, 0.72, 1.0],
        "secondary": [0.45, 0.75, 0.45, 1.0],
        "meter_low": [0.45, 0.75, 0.45, 0.85],
        "meter_mid": [0.72, 0.96, 0.72, 0.85],
        "meter_high": [0.9, 1.0, 0.9, 0.85],
    },
    "arctic_pink": {
        "name": "Arctic Pink",
        "bg": [0.05, 0.05, 0.08, 1.0],
        "widget_bg": [0.09, 0.09, 0.14, 1.0],
        "accent": [1.0, 0.62, 0.8, 1.0],
        "secondary": [0.56, 0.82, 1.0, 1.0],
        "meter_low": [0.56, 0.82, 1.0, 0.85],
        "meter_mid": [1.0, 0.62, 0.8, 0.85],
        "meter_high": [0.9, 0.42, 0.65, 0.85],
    },
}

# Reihenfolge fuer die Anzeige im Settings-Screen.
THEME_ORDER: List[str] = [
    "neon_ocean",
    "ice_blue",
    "steel_teal",
    "mint_matrix",
    "lime_punch",
    "amber_night",
    "sunset_drive",
    "ruby_room",
    "cyberpunk",
    "royal_velvet",
    "arctic_pink",
    "forest_emerald",
    "obsidian",
    "mono_terminal",
]


# --- Fallback-DAW-Skalen -----------------------------------------------------
# Werden genutzt, falls ``daw_scales.json`` fehlt oder fehlerhaft ist.
_FALLBACK_SCALES: Dict[str, List[Dict[str, object]]] = {
    "LogicPro": [
        {"pos": 1.00, "width": 44, "label": "6"},
        {"pos": 0.74, "width": 64, "label": "0"},
        {"pos": 0.51, "width": 44, "label": "5"},
        {"pos": 0.38, "width": 44, "label": "10"},
        {"pos": 0.28, "width": 44, "label": "15"},
        {"pos": 0.20, "width": 44, "label": "20"},
        {"pos": 0.10, "width": 44, "label": "30"},
        {"pos": 0.05, "width": 44, "label": "40"},
        {"pos": 0.00, "width": 44, "label": "00"},
    ],
}


def load_daw_scales() -> Dict[str, List[Dict[str, object]]]:
    """Laedt alle DAW-Skalierungsprofile aus ``daw_scales.json``.

    :returns: Dict ``{daw_name: [tick, ...]}``. Bei Lesefehlern wird das
        eingebaute Fallback-Profil zurueckgegeben.
    """
    try:
        with _SCALES_PATH.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:  # Datei fehlt oder ungueltiges JSON
        print(f"Warnung: daw_scales.json konnte nicht geladen werden: {exc}")
        return dict(_FALLBACK_SCALES)
