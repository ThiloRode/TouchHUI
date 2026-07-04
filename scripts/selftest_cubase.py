"""
scripts/selftest_cubase.py – Live-Diagnose: Cubase-Werte vs. Profil-Interpretation
====================================================================================

Verbindet sich mit Cubase und zeigt alle 8 Kanaele in einer live-aktualisierten
Tabelle. Fuer jede Groesse steht nebeneinander:
  - Rohwert aus dem MIDI-Stream
  - Interpretation durch das DAW-Profil (dB, Pan-Label, Meter-%)

So laesst sich sofort pruefen, ob Fader, Pan und Meter korrekt kalibriert sind.

Start:
    python scripts/selftest_cubase.py [--daw cubase] [--port TouchControl]

Beenden mit Strg+C.
"""

from __future__ import annotations

import math
import sys
import threading
import time
from dataclasses import dataclass, field

sys.path.insert(0, __import__("pathlib").Path(__file__).resolve().parent.parent.__str__() + "/src")

from touchcontrol.mcu import McuDecoder, McuEncoder
from touchcontrol.mcu.events import (
    FaderEvent, HostConnectionQueryEvent, IdentityQueryEvent,
    MeterEvent, VPotEvent, LcdEvent,
)
from touchcontrol.midi import MidiBackend
from touchcontrol.profile import get_profile, DawProfile

# ── ANSI ──────────────────────────────────────────────────────────────────────
_B = "\033[1m"; _R = "\033[0m"; _G = "\033[92m"; _Y = "\033[93m"
_C = "\033[96m"; _D = "\033[2m"; _RED = "\033[91m"

DEVICE_ID = 0x14
POLL_HZ   = 60
REFRESH_HZ = 4   # Tabellenausgabe pro Sekunde


# ── Kanalzustand ──────────────────────────────────────────────────────────────

@dataclass
class ChState:
    name:          str  = ""
    fader_raw:     int  = 0
    fader_pos:     float = 0.0   # 0.0–1.0 normiert gegen Profil-MAX
    meter_level:   int  = 0
    vpot_raw:      int  = 0      # VPot-Ring-CC-Rohwert
    vpot_val:      int  = 0      # Bits 3-0
    vpot_mode:     int  = 0
    vpot_center:   bool = False
    pan_01:        float = 0.5   # 0.0=links … 0.5=Mitte … 1.0=rechts


@dataclass
class AppState:
    channels:  list[ChState] = field(default_factory=lambda: [ChState() for _ in range(8)])
    connected: bool = False
    daw:       str  = "?"
    lock:      threading.Lock = field(default_factory=threading.Lock)


# ── MIDI-Thread ───────────────────────────────────────────────────────────────

def _midi_worker(backend: MidiBackend, encoder: McuEncoder,
                 profile: DawProfile, state: AppState,
                 stop: threading.Event) -> None:
    decoder = McuDecoder()
    pause   = 1.0 / POLL_HZ

    while not stop.is_set():
        for msg in backend.poll():
            # Fader: 14-bit-Rohwert direkt aus Bytes
            if len(msg) == 3 and (msg[0] & 0xF0) == 0xE0:
                ch = msg[0] & 0x0F
                if 0 <= ch < 8:
                    raw = (msg[2] << 7) | msg[1]
                    pos = min(1.0, raw / profile.max_14bit)
                    with state.lock:
                        state.channels[ch].fader_raw = raw
                        state.channels[ch].fader_pos = pos
                continue

            event = decoder.decode(msg)
            if event is None:
                continue

            if isinstance(event, HostConnectionQueryEvent):
                if event.device_id == DEVICE_ID:
                    backend.send(encoder.host_connection_reply(event.device_id))
                    with state.lock:
                        state.connected = True

            elif isinstance(event, IdentityQueryEvent):
                backend.send(encoder.identity_reply(event.device_id))

            elif isinstance(event, MeterEvent):
                if 0 <= event.channel < 8:
                    with state.lock:
                        state.channels[event.channel].meter_level = event.level

            elif isinstance(event, VPotEvent):
                if 0 <= event.channel < 8:
                    raw_cc = (event.mode << 4) | (event.value & 0x0F)
                    if event.center_led:
                        raw_cc |= 0x40
                    # Pan 0..1 aus Ring-Wert 1–11
                    pan = 0.5 if event.value <= 0 else max(0.0, min(1.0, (event.value - 1) / 10.0))
                    with state.lock:
                        s = state.channels[event.channel]
                        s.vpot_raw    = raw_cc
                        s.vpot_val    = event.value
                        s.vpot_mode   = event.mode
                        s.vpot_center = event.center_led
                        s.pan_01      = pan

            elif isinstance(event, LcdEvent):
                # Kanalnamen aus unterer LCD-Zeile (Offset 56–111)
                if event.offset >= 56:
                    name_start = event.offset - 56
                    ch = name_start // 7
                    if 0 <= ch < 8:
                        with state.lock:
                            existing = list(state.channels[ch].name.ljust(7))
                            for i, c in enumerate(event.text):
                                if name_start % 7 + i < 7:
                                    existing[name_start % 7 + i] = c
                            state.channels[ch].name = "".join(existing).strip()

        time.sleep(pause)


# ── Tabellen-Ausgabe ──────────────────────────────────────────────────────────

def _pan_label(pan_01: float) -> str:
    val = pan_01 * 2.0 - 1.0   # -1..+1
    pct = int(round(abs(val) * 100))
    if pct == 0:   return "C"
    if val < 0:    return "L" if pct >= 100 else f"L{pct}"
    return "R" if pct >= 100 else f"R{pct}"


def _meter_bar(frac: float, clip: bool, width: int = 12) -> str:
    filled = round(frac * width)
    bar = ("█" * filled).ljust(width)
    if clip:
        return f"{_RED}{bar}{_R}"
    if frac > 0.85:
        return f"{_Y}{bar}{_R}"
    return f"{_G}{bar}{_R}"


def _print_table(state: AppState, profile: DawProfile) -> None:
    with state.lock:
        snap = [ChState(**vars(ch)) for ch in state.channels]
        connected = state.connected
        daw = state.daw

    conn_str = f"{_G}verbunden{_R}" if connected else f"{_Y}warte ...{_R}"
    print(f"\033[H\033[2J", end="")   # Cursor Home + Clear
    print(f"{_B}TouchControl – Selbsttest  |  DAW: {daw}  |  {conn_str}{_R}")
    print(f"{_D}{'─'*100}{_R}")

    # Header
    print(f"{'CH':<4} {'Name':<8} {'Fader raw':>10} {'Pos':>6} {'dB':>8} "
          f"{'Pan raw':>8} {'Pan':>5} {'Meter':>6} {'Meter-Bar':<15} {'Clip':>4}")
    print(f"{_D}{'─'*100}{_R}")

    for i, ch in enumerate(snap):
        # dB aus Profil
        db = profile.position_to_db(ch.fader_pos)
        db_str = "−∞" if math.isinf(db) and db < 0 else (
            f"+{db:.1f}" if db > 0.01 else f"{db:.1f}")

        # Meter
        frac = profile.meter_fraction(ch.meter_level)
        clip = profile.is_clip(ch.meter_level)
        bar  = _meter_bar(frac, clip)
        clip_str = f"{_RED}CLIP{_R}" if clip else f"{_D}–{_R}"

        pan_str = _pan_label(ch.pan_01)

        # Fader-Highlight: bei Position 0 (−∞) grau
        raw_str = f"{_D}{ch.fader_raw:5d}{_R}" if ch.fader_raw == 0 else f"{ch.fader_raw:5d}"

        print(
            f"{i:>2}    {ch.name[:7]:<8} {raw_str:>10} "
            f"{ch.fader_pos*100:5.1f}% {db_str:>8} "
            f"0x{ch.vpot_raw:02X}={ch.vpot_raw:3d} {pan_str:>5} "
            f"{ch.meter_level:2d}/11  {bar}  {clip_str}"
        )

    print(f"{_D}{'─'*100}{_R}")
    print(f"{_D}Profil: {profile.name}  |  MAX_14BIT={profile.max_14bit}"
          f"  |  meter_normal_max={profile.meter_normal_max}"
          f"  |  clip_level={profile.meter_clip_level}"
          f"  |  center_led={'ja' if profile.vpot_center_led else 'nein'}{_R}")
    print(f"{_D}Strg+C zum Beenden{_R}", flush=True)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Live-Diagnose Cubase ↔ Profil")
    parser.add_argument("--daw",  default="cubase",       help="Profilname (cubase/ableton/generic)")
    parser.add_argument("--port", default="TouchControl", help="Virtueller MIDI-Port-Name")
    args = parser.parse_args()

    profile = get_profile(args.daw)
    state   = AppState(daw=args.daw)

    backend = MidiBackend()
    encoder = McuEncoder()
    backend.open_virtual(args.port)

    stop = threading.Event()
    t = threading.Thread(target=_midi_worker,
                         args=(backend, encoder, profile, state, stop), daemon=True)
    t.start()

    print(f"Port '{args.port}' geoeffnet. In Cubase als MCU-Ein-/Ausgang einstellen.")
    print("Warte auf Verbindung ...")

    try:
        while True:
            _print_table(state, profile)
            time.sleep(1.0 / REFRESH_HZ)
    except KeyboardInterrupt:
        pass

    stop.set()
    backend.close()
    print("\nBeendet.")


if __name__ == "__main__":
    main()
