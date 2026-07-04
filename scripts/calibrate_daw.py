"""
scripts/calibrate_daw.py – Geführte DAW-Kalibrierungsmessung
=============================================================

Das Skript führt dich Schritt für Schritt durch die Messung.
Du stellst in Cubase den angezeigten Wert ein und drückst Enter –
das Skript notiert den empfangenen MIDI-Wert automatisch.

Alle Messungen laufen auf Kanal 0 (Fader 1 / Pan 1 in Cubase).

Start:
    python scripts/calibrate_daw.py [--daw cubase] [--out measurements.json]

Abbrechen mit Strg+C – bereits gemessene Werte werden trotzdem gespeichert.
"""

from __future__ import annotations

import argparse
import json
import select
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from touchcontrol.mcu import McuDecoder, McuEncoder
from touchcontrol.mcu.events import (
    HostConnectionQueryEvent,
    IdentityQueryEvent,
    MeterEvent,
    VPotEvent,
)
from touchcontrol.midi import MidiBackend

# ── ANSI-Farben ────────────────────────────────────────────────────────────────

_BOLD   = "\033[1m"
_CYAN   = "\033[96m"
_GREEN  = "\033[92m"
_YELLOW = "\033[93m"
_RED    = "\033[91m"
_DIM    = "\033[2m"
_RESET  = "\033[0m"

CHANNEL   = 0       # Nur Kanal 0 (Fader 1 in Cubase)
DEVICE_ID = 0x14    # Mackie Control Main
DEFAULT_PORT = "TC-Calibrate"
POLL_HZ   = 60


# ── Gemeinsamer Zustand (Thread-sicher) ───────────────────────────────────────

class _State:
    def __init__(self) -> None:
        self._lock            = threading.Lock()
        self.connected        = False
        self.last_fader_raw: int | None   = None
        self.last_meter:     int | None   = None
        self.last_vpot_raw:  int | None   = None

    def set_connected(self) -> None:
        with self._lock:
            self.connected = True

    def is_connected(self) -> bool:
        with self._lock:
            return self.connected

    def update_fader(self, raw: int) -> None:
        with self._lock:
            self.last_fader_raw = raw

    def update_meter(self, level: int) -> None:
        with self._lock:
            self.last_meter = level

    def update_vpot(self, raw_cc: int) -> None:
        with self._lock:
            self.last_vpot_raw = raw_cc

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "fader_raw":  self.last_fader_raw,
                "meter":      self.last_meter,
                "vpot_raw":   self.last_vpot_raw,
            }


# ── MIDI-Polling-Thread ────────────────────────────────────────────────────────

def _midi_worker(backend: MidiBackend, encoder: McuEncoder,
                 state: _State, stop: threading.Event) -> None:
    decoder = McuDecoder()
    pause   = 1.0 / POLL_HZ

    while not stop.is_set():
        for msg in backend.poll():
            # Jede eingehende Nachricht = DAW ist verbunden (Ableton sendet keinen Handshake)
            state.set_connected()

            # Fader: 14-bit-Rohwert direkt aus Bytes (kein Normalisieren)
            if len(msg) == 3 and (msg[0] & 0xF0) == 0xE0:
                ch = msg[0] & 0x0F
                if ch == CHANNEL:
                    state.update_fader((msg[2] << 7) | msg[1])
                continue   # nicht nochmal durch Decoder

            event = decoder.decode(msg)
            if event is None:
                continue

            if isinstance(event, HostConnectionQueryEvent):
                if event.device_id == DEVICE_ID:
                    backend.send(encoder.host_connection_reply(event.device_id))

            elif isinstance(event, IdentityQueryEvent):
                backend.send(encoder.identity_reply(event.device_id))

            elif isinstance(event, MeterEvent):
                if event.channel == CHANNEL:
                    state.update_meter(event.level)

            elif isinstance(event, VPotEvent):
                if event.channel == CHANNEL:
                    raw_cc = (event.mode << 4) | (event.value & 0x0F)
                    if event.center_led:
                        raw_cc |= 0x40
                    state.update_vpot(raw_cc)

        time.sleep(pause)


# ── Interaktive Hilfsroutinen ─────────────────────────────────────────────────

def _kbhit() -> bool:
    """True, wenn Enter (oder eine andere Taste) gedrückt wurde – nicht blockierend."""
    return bool(select.select([sys.stdin], [], [], 0)[0])


def _wait_for_enter(state: _State, key: str, unit: str = "") -> int | None:
    """Zeigt den aktuellen Wert live an; gibt ihn zurück, wenn Enter gedrückt wird."""
    try:
        while True:
            val = state.snapshot().get(key)
            display = f"{val}{unit}" if val is not None else "– (noch kein Wert empfangen)"
            print(f"\r  Aktuell: {_YELLOW}{display}{_RESET}    ", end="", flush=True)
            if _kbhit():
                sys.stdin.readline()   # Enter konsumieren
                print()                # Zeilenumbruch
                return val
            time.sleep(0.05)
    except KeyboardInterrupt:
        print()
        return None


def _step(n: int, total: int, instruction: str, hint: str = "") -> None:
    print(f"\n{_CYAN}{_BOLD}── Schritt {n}/{total} ──{_RESET}")
    print(f"  {_BOLD}{instruction}{_RESET}")
    if hint:
        print(f"  {_DIM}{hint}{_RESET}")
    print(f"  → Bereit? {_BOLD}Enter{_RESET} drücken …")


def _save(label: str, val: int | None, bucket: dict) -> None:
    if val is None:
        print(f"  {_RED}⚠ Kein Wert empfangen – übersprungen.{_RESET}")
    else:
        bucket[label] = val
        print(f"  {_GREEN}✓ {label} = {val}{_RESET}")


# ── Messplan ──────────────────────────────────────────────────────────────────

FADER_STEPS = [
    # (JSON-Key, Anweisung, optionaler Hinweis)
    ("bottom",  "Fader 1 ganz nach UNTEN (−∞ / Stille)",           ""),
    ("top",     "Fader 1 ganz nach OBEN (+6 dB Maximum)",           "← wichtigster Wert!"),
    ("p6",      "Fader 1 auf  +6 dB",                               "Cubase zeigt dB im Tooltip / Mixer"),
    ("p3",      "Fader 1 auf  +3 dB",                               ""),
    ("unity",   "Fader 1 auf   0 dB  (Unity / roter Strich)",       ""),
    ("m3",      "Fader 1 auf  −3 dB",                               ""),
    ("m6",      "Fader 1 auf  −6 dB",                               ""),
    ("m10",     "Fader 1 auf −10 dB",                               ""),
    ("m12",     "Fader 1 auf −12 dB",                               ""),
    ("m18",     "Fader 1 auf −18 dB",                               ""),
    ("m24",     "Fader 1 auf −24 dB",                               ""),
    ("m36",     "Fader 1 auf −36 dB",                               ""),
    ("m48",     "Fader 1 auf −48 dB",                               ""),
    # Unterer Bereich: Cubase hat hier noch echte Positionen vor −∞
    ("m60",     "Fader 1 auf −60 dB",                               "Cubase-Tooltip ablesen"),
    ("m72",     "Fader 1 auf −72 dB",                               ""),
    ("m80",     "Fader 1 auf −80 dB",                               ""),
    ("m96",     "Fader 1 auf −96 dB  (falls vorhanden)",            "Nicht alle DAWs haben −96"),
]

def _vpot_steps(daw: str) -> list[tuple[str, str, str]]:
    """Pan-Messschritte abhängig von der DAW-Notation."""
    if daw.lower() == "ableton":
        # Ableton Live: 50L … 0 … 50R
        return [
            ("L50",  "Pan auf 50L  (ganz links)",   ""),
            ("L38",  "Pan auf 38L",                 "ca. 75 % links"),
            ("L25",  "Pan auf 25L",                 "ca. 50 % links"),
            ("L13",  "Pan auf 13L",                 "ca. 25 % links"),
            ("C",    "Pan auf  0  (Center / Mitte)", ""),
            ("R13",  "Pan auf 13R",                 "ca. 25 % rechts"),
            ("R25",  "Pan auf 25R",                 "ca. 50 % rechts"),
            ("R38",  "Pan auf 38R",                 "ca. 75 % rechts"),
            ("R50",  "Pan auf 50R  (ganz rechts)",  ""),
        ]
    else:
        # Cubase und andere: L100 … 0 … R100
        return [
            ("L100", "Pan auf L100  (ganz links)",  ""),
            ("L75",  "Pan auf L75",                 ""),
            ("L50",  "Pan auf L50",                 ""),
            ("L25",  "Pan auf L25",                 ""),
            ("C",    "Pan auf  0  (Center / Mitte)", ""),
            ("R25",  "Pan auf R25",                 ""),
            ("R50",  "Pan auf R50",                 ""),
            ("R75",  "Pan auf R75",                 ""),
            ("R100", "Pan auf R100  (ganz rechts)", ""),
        ]

METER_STEPS = [
    # (JSON-Key, dBFS-Label, Anweisung)
    ("silence", "Stille",     "Kanal 1 stummschalten (kein Signal)"),
    ("m40",     "−40 dBFS",   "Sehr leises Signal: −40 dBFS auf Kanal 1"),
    ("m30",     "−30 dBFS",   "Pegel auf −30 dBFS anheben"),
    ("m24",     "−24 dBFS",   "Pegel auf −24 dBFS anheben"),
    ("m18",     "−18 dBFS",   "Pegel auf −18 dBFS anheben"),
    ("m12",     "−12 dBFS",   "Pegel auf −12 dBFS anheben"),
    ("m6",      "−6 dBFS",    "Pegel auf −6 dBFS anheben"),
    ("m3",      "−3 dBFS",    "Pegel auf −3 dBFS anheben"),
    ("p0",      "0 dBFS",     "Pegel auf 0 dBFS (volle Aussteuerung, kein Clip)"),
    ("p3",      "+3 dBFS",    "Pegel auf +3 dBFS anheben (Gain-Plugin oder Clip-Lautstärke > 0 dB)"),
    ("p6",      "+6 dBFS",    "Pegel auf +6 dBFS anheben"),
    ("clip",    "Clip/Max",   "Pegel so hoch wie möglich – maximalen Overload erzwingen"),
]


# ── Hauptprogramm ─────────────────────────────────────────────────────────────

def run(daw: str, out_path: Path, port_name: str, only: str | None = None) -> None:
    backend = MidiBackend()
    encoder = McuEncoder()
    state   = _State()
    stop    = threading.Event()

    backend.open_virtual(port_name)

    t = threading.Thread(target=_midi_worker,
                         args=(backend, encoder, state, stop), daemon=True)
    t.start()

    # Bestehende JSON laden falls vorhanden und --only gesetzt (nur Teilmessung)
    if only and out_path.exists():
        results = json.loads(out_path.read_text())
        print(f"\n{_YELLOW}Lade bestehende Datei: {out_path}{_RESET}")
    else:
        results = {
            "daw":        daw,
            "measured_at": datetime.now().isoformat(timespec="seconds"),
            "channel":    CHANNEL,
            "fader":      {},
            "vpot":       {},
            "meter":      {},
        }

    do_fader = only is None or only == "fader"
    do_vpot  = only is None or only == "vpot"
    do_meter = only is None or only == "meter"

    active_steps = (
        (len(FADER_STEPS)        if do_fader else 0) +
        (len(_vpot_steps(daw))   if do_vpot  else 0) +
        (len(METER_STEPS)        if do_meter else 0)
    )
    total = active_steps

    print(f"""
{_BOLD}{'─' * 62}{_RESET}
{_BOLD}  TouchControl – DAW-Kalibrierung (geführt){_RESET}
{'─' * 62}
  Port : {_BOLD}{port_name}{_RESET}
  DAW  : {_BOLD}{daw}{_RESET}
  Kanal: {_BOLD}0{_RESET} (= Fader 1 / Pan 1 in Cubase)

  1. In der DAW: Mackie Control anlegen
     Ein- und Ausgang = "{port_name}"
  2. Warte auf Verbindung …
{'─' * 62}
""")

    # Warten auf Verbindung (max. 30 s, danach trotzdem weitermachen)
    CONNECT_TIMEOUT = 30.0
    deadline = time.monotonic() + CONNECT_TIMEOUT
    try:
        while not state.is_connected():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                print(f"\r  {_YELLOW}Kein Handshake empfangen – starte trotzdem.{_RESET}")
                print(f"  {_DIM}(Ableton sendet keinen MCU-Handshake, das ist normal.){_RESET}")
                state.set_connected()
                break
            secs = int(remaining)
            print(f"\r  {_DIM}Warte auf DAW … (Timeout in {secs:2d} s){_RESET}  ", end="", flush=True)
            time.sleep(0.2)
    except KeyboardInterrupt:
        _finish(results, out_path, stop, backend)
        return

    print(f"\r  {_GREEN}{_BOLD}✓ Cubase verbunden!{_RESET}                    ")
    print(f"\n  Nach jeder Einstellung {_BOLD}Enter{_RESET} drücken → Wert wird aufgenommen.\n")

    step = 0

    # ── Fader ────────────────────────────────────────────────────────────────
    if do_fader:
        print(f"\n{_CYAN}{_BOLD}{'═' * 62}\n  FADER\n{'═' * 62}{_RESET}")
        for key, instr, hint in FADER_STEPS:
            step += 1
            _step(step, total, instr, hint)
            val = _wait_for_enter(state, "fader_raw")
            if val is None:
                _finish(results, out_path, stop, backend)
                return
            _save(key, val, results["fader"])

    # ── Pan / V-Pot ──────────────────────────────────────────────────────────
    if do_vpot:
        print(f"\n{_CYAN}{_BOLD}{'═' * 62}\n  PAN / V-POT\n{'═' * 62}{_RESET}")
        print(f"  {_DIM}Falls die DAW nicht im Pan-Modus ist: kurz auf TRACK klicken, dann PAN.{_RESET}")
        print(f"  {_DIM}Pan-Wert im Mixer ablesen (Rechtsklick → Wert eingeben).{_RESET}")
        for key, instr, hint in _vpot_steps(daw):
            step += 1
            _step(step, total, instr, hint)
            val = _wait_for_enter(state, "vpot_raw")
            if val is None:
                _finish(results, out_path, stop, backend)
                return
            _save(key, val, results["vpot"])

    # ── Meter ────────────────────────────────────────────────────────────────
    if do_meter:
        print(f"\n{_CYAN}{_BOLD}{'═' * 62}\n  METER\n{'═' * 62}{_RESET}")
        print(f"  {_DIM}Tipp: Oscillator/Rauschen-Spur anlegen, Gain anpassen.{_RESET}")
        for key, db_label, instr in METER_STEPS:
            step += 1
            _step(step, total, instr)
            val = _wait_for_enter(state, "meter")
            if val is None:
                _finish(results, out_path, stop, backend)
                return
            if val is not None:
                results["meter"][key] = {"dbfs": db_label, "level": val}
                bar = "█" * val + "·" * (15 - val)
                print(f"  {_GREEN}✓ {key} ({db_label}) = Stufe {val}/15  [{bar}]{_RESET}")

    _finish(results, out_path, stop, backend)


def _finish(results: dict, out_path: Path,
            stop: threading.Event, backend: MidiBackend) -> None:
    stop.set()

    # Abgeleitete Werte berechnen
    fader = results["fader"]
    if "top" in fader:
        fader["MAX_14BIT"] = fader["top"]
    if "unity" in fader and fader.get("top", 0) > 0:
        fader["unity_position"] = round(fader["unity"] / fader["top"], 4)

    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False))

    print(f"\n{'─' * 62}")
    print(f"{_GREEN}{_BOLD}✓ Gespeichert:{_RESET} {out_path.resolve()}")

    fader = results["fader"]
    if "MAX_14BIT" in fader:
        v = fader["MAX_14BIT"]
        print(f"\n  {_BOLD}MAX_14BIT{_RESET}     = {v}  (0x{v:04X})")
    if "unity_position" in fader:
        p = fader["unity_position"]
        print(f"  {_BOLD}0 dB Position{_RESET} = {p}  ({p*100:.1f} % des Faderwegs)")

    meter = results["meter"]
    if meter:
        print(f"\n  Meter-Stufen:")
        for key, entry in meter.items():
            lvl = entry["level"]
            bar = "█" * lvl + "·" * (15 - lvl)
            print(f"    {entry['dbfs']:<12} → Stufe {lvl:2d}/15  [{bar}]")

    print(f"\n{_BOLD}→ Nächster Schritt: DawProfile mit diesen Werten bauen.{_RESET}\n")
    backend.close()


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Geführte DAW-Kalibrierungsmessung")
    parser.add_argument("--daw", default="cubase",
                        help="DAW-Name für die JSON. Standard: cubase")
    parser.add_argument("--out", default="measurements.json",
                        help="Ausgabedatei. Standard: measurements.json")
    parser.add_argument("--port", default=DEFAULT_PORT,
                        help=f"Name des virtuellen MIDI-Ports. Standard: {DEFAULT_PORT}")
    parser.add_argument("--only", choices=["fader", "vpot", "meter"], default=None,
                        help="Nur einen Block messen und bestehende JSON aktualisieren")
    args = parser.parse_args()
    run(daw=args.daw, out_path=Path(args.out), port_name=args.port, only=args.only)


if __name__ == "__main__":
    main()
