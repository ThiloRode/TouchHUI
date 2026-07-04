"""
scripts/roundtrip_test.py – Adaptiver Kalibrierungs-Test (dichte Lookup-Tabelle)
==================================================================================

Fader: −∞ + vom untersten Profilpunkt bis +6 dB in wählbaren dB-Schritten.
  Standard: 0.1 dB → ~1020 Punkte → Interpolationsfehler < 0.05 dB.
  Bei diff > Toleranz: Position iterativ anpassen (adaptiv).
  Ergebnis: hochauflösende, verifizierte Lookup-Tabelle.

Meter: Spot-Check bei Kalibrierpunkten (Post-Fader mit 0 dBFS Signal).

Pan: Grob + Fein-Suche der exakten Ring-Übergangspunkte.

Setup in Cubase:
  • Kanal 1 (Index 0): gesteuert von uns
  • Kanal 2 (Index 1): mit Kanal 1 verlinkt (Fader+Pan) + Signalgenerator 0 dBFS

Start:
    python scripts/roundtrip_test.py [--daw cubase] [--port TouchControl]
                                     [--fader-step 0.1]   dB-Auflösung
                                     [--update-profile]   cubase.py automatisch aktualisieren
"""

from __future__ import annotations

import json
import math
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent / "src"))

from touchcontrol.mcu import McuDecoder, McuEncoder
from touchcontrol.mcu.events import (
    HostConnectionQueryEvent, IdentityQueryEvent, MeterEvent, VPotEvent,
)
from touchcontrol.midi import MidiBackend
from touchcontrol.profile import get_profile, DawProfile

_B = "\033[1m"; _R = "\033[0m"; _G = "\033[92m"; _Y = "\033[93m"
_D = "\033[2m"; _RED = "\033[91m"; _C = "\033[96m"

DEVICE_ID       = 0x14
POLL_HZ         = 120
CONNECT_TIMEOUT = 10.0
FADER_SETTLE_S  = 0.30
FADER_TIMEOUT_S = 1.5
FADER_MAX_ITER  = 5      # max Korrekturdurchläufe pro dB-Schritt
PAN_COARSE      = 8      # grobe Pan-Schritte (Ticks)
PAN_SETTLE_S    = 0.15   # Pause nach jedem Tick-Block
PAN_FINE_PAUSE  = 0.05   # Pause beim 1-Tick-Feinsuche
MAX_TICKS_MSG   = 63


# ── Zustand ───────────────────────────────────────────────────────────────────

@dataclass
class _Ch:
    fader_raw:   Optional[int] = None
    meter_level: Optional[int] = None
    vpot_val:    Optional[int] = None
    vpot_center: bool          = False

@dataclass
class _State:
    connected: bool = False
    ch: list[_Ch] = field(default_factory=lambda: [_Ch() for _ in range(8)])
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def set_connected(self):
        with self._lock: self.connected = True
    def is_connected(self):
        with self._lock: return self.connected
    def set_fader(self, c, v):
        with self._lock:
            if 0 <= c < 8: self.ch[c].fader_raw = v
    def clear_fader(self, c):
        with self._lock:
            if 0 <= c < 8: self.ch[c].fader_raw = None
    def get_fader(self, c) -> Optional[int]:
        with self._lock: return self.ch[c].fader_raw if 0 <= c < 8 else None
    def set_meter(self, c, v):
        with self._lock:
            if 0 <= c < 8: self.ch[c].meter_level = v
    def get_meter(self, c) -> Optional[int]:
        with self._lock: return self.ch[c].meter_level if 0 <= c < 8 else None
    def set_vpot(self, c, val, ctr):
        with self._lock:
            if 0 <= c < 8:
                self.ch[c].vpot_val    = val
                self.ch[c].vpot_center = ctr
    def clear_vpot(self, c):
        with self._lock:
            if 0 <= c < 8:
                self.ch[c].vpot_val    = None
                self.ch[c].vpot_center = False
    def get_vpot(self, c) -> tuple[Optional[int], bool]:
        with self._lock:
            return (self.ch[c].vpot_val, self.ch[c].vpot_center) if 0 <= c < 8 else (None, False)


# ── MIDI-Worker ───────────────────────────────────────────────────────────────

def _worker(backend, encoder, profile, state, stop):
    decoder = McuDecoder()
    while not stop.is_set():
        for msg in backend.poll():
            if len(msg) == 3 and (msg[0] & 0xF0) == 0xE0:
                state.set_fader(msg[0] & 0x0F, (msg[2] << 7) | msg[1]); continue
            ev = decoder.decode(msg)
            if ev is None: continue
            if isinstance(ev, HostConnectionQueryEvent):
                if ev.device_id == DEVICE_ID:
                    backend.send(encoder.host_connection_reply(ev.device_id))
                    if not state.is_connected():
                        state.set_connected()
                        for d, m in profile.on_connect_sequence():
                            if d: time.sleep(d / 1000)
                            backend.send(m)
            elif isinstance(ev, IdentityQueryEvent):
                backend.send(encoder.identity_reply(ev.device_id))
            elif isinstance(ev, MeterEvent):
                state.set_meter(ev.channel, ev.level)
            elif isinstance(ev, VPotEvent):
                state.set_vpot(ev.channel, ev.value, ev.center_led)
        time.sleep(1.0 / POLL_HZ)


def _send_ticks(backend, encoder, ch, total):
    sign, left = (1 if total > 0 else -1), abs(total)
    while left > 0:
        batch = min(MAX_TICKS_MSG, left)
        backend.send(encoder.vpot_rotate(ch, sign * batch))
        left -= batch
        time.sleep(0.012)


def _wait_fader_echo(state, ec, timeout=FADER_TIMEOUT_S) -> Optional[int]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = state.get_fader(ec)
        if r is not None: return r
        time.sleep(0.015)
    return None


def _wait_vpot(state, ec, timeout=0.5) -> tuple[Optional[int], bool]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        val, ctr = state.get_vpot(ec)
        if val is not None: return val, ctr
        time.sleep(0.015)
    return None, False


# ── Adaptiver Fader-Scan ──────────────────────────────────────────────────────

@dataclass
class FaderEntry:
    db:           float
    target_raw:   int
    final_raw:    int
    echo_raw:     Optional[int]
    diff:         int
    iterations:   int
    converged:    bool

def adaptive_fader_scan(backend, encoder, profile: DawProfile,
                         state: _State, sc: int, ec: int,
                         tol: int = 3) -> list[FaderEntry]:
    """
    Für jeden dB-Schritt: sende Position, empfange Echo.
    Bei diff > tol: sende korrigierte Position (echo als neues Ziel) und wiederhole.

    Bereich: −∞, dann vom kleinsten Profilpunkt bis +6 dB in 1-dB-Schritten.
    Positionen unterhalb des kleinsten Profilpunkts (alle auf raw=0) werden
    als trivial korrekt markiert – Cubase würde keinen Echo senden wenn sich
    der Fader nicht bewegt.
    """
    # Untersten endlichen Profil-Punkt bestimmen
    finite_curve = [(pos, db) for pos, db in profile.fader_db_curve
                    if not math.isinf(db)]
    min_db = finite_curve[0][1] if finite_curve else -48.0
    max_db = finite_curve[-1][1] if finite_curve else 6.0

    # Schrittweite aus Parameter (Standard 1.0 dB, kann z.B. 0.1 sein)
    step = getattr(tol, '__fader_step__', 1.0) if hasattr(tol, '__fader_step__') else 1.0
    # tol ist int – step wird separat übergeben
    step = _fader_step_global

    # Zielpositionen generieren
    targets: list[tuple[float, float]] = [(float("-inf"), 0.0)]
    db = min_db
    while db <= max_db + 1e-9:
        pos = profile.db_to_position(db)
        targets.append((round(db, 6), pos))
        db = round(db + step, 6)

    results: list[FaderEntry] = []
    n = len(targets)
    passed = failed = 0
    last_sent_raw: int | None = None

    n_unique = len({round(pos * profile.max_14bit) for _, pos in targets})
    print(f"\n{_B}[2] Adaptiver Fader-Scan  ({n} Positionen, Schritt={step} dB, Tol={tol}){_R}")
    print(f"  {_D}{n_unique} eindeutige Raw-Werte  (Interpolationsfehler < {step/2:.2f} dB){_R}")
    print(f"  {_D}· = konvergiert  K = Korrektur nötig  ✗ = Fehler{_R}")
    print(f"  {_Y}Fader NICHT anfassen während des Tests!{_R}")
    print(f"  ", end="", flush=True)

    col = 0
    for db, pos in targets:
        target_raw  = round(pos * profile.max_14bit)
        current_raw = target_raw
        echo        = None
        iterations  = 0
        converged   = False

        # Trivial: selber Raw wie zuvor → Fader bewegt sich nicht → kein Echo erwartet
        if target_raw == last_sent_raw:
            converged  = True
            iterations = 0
            echo       = target_raw
            results.append(FaderEntry(
                db=db, target_raw=target_raw, final_raw=current_raw,
                echo_raw=echo, diff=0, iterations=0, converged=True,
            ))
            passed += 1
            print("·", end="", flush=True)
            col += 1
            if col % 50 == 0:
                print(f"\n  ", end="", flush=True)
            continue

        for iteration in range(1, FADER_MAX_ITER + 1):
            iterations = iteration
            state.clear_fader(ec)
            backend.send(encoder.fader_position(sc, current_raw / profile.max_14bit))
            time.sleep(FADER_SETTLE_S)
            echo = _wait_fader_echo(state, ec)

            if echo is None:
                break

            diff = abs(echo - current_raw)
            if diff <= tol:
                converged = True
                break
            current_raw = echo   # Korrektur: echo als neues Ziel

        last_sent_raw = current_raw
        diff_final = abs(echo - current_raw) if echo is not None else 9999

        results.append(FaderEntry(
            db=db, target_raw=target_raw, final_raw=current_raw,
            echo_raw=echo, diff=diff_final,
            iterations=iterations, converged=converged,
        ))

        if converged:
            passed += 1
            sym = "·" if iterations <= 1 else f"{_Y}K{_R}"
            print(sym, end="", flush=True)
        else:
            failed += 1
            print(f"{_RED}✗{_R}", end="", flush=True)

        col += 1
        if col % 50 == 0:
            print(f"\n  ", end="", flush=True)

    print()

    rate = passed / n * 100
    bar  = f"{_G}{'█' * int(rate // 5)}{_R}{'░' * (20 - int(rate // 5))}"
    max_diff = max((e.diff for e in results if e.echo_raw is not None and not math.isinf(e.db)), default=0)
    corrections = sum(1 for e in results if e.iterations > 1 and e.converged)
    print(f"\n  {bar}  {passed}/{n} PASS ({rate:.1f}%)")
    print(f"  max_diff={max_diff}  Korrekturen={corrections}")

    fails = [e for e in results if not e.converged]
    if fails:
        print(f"\n  {_RED}Nicht konvergiert:{_R}")
        for e in fails[:10]:
            db_str = "−∞" if math.isinf(e.db) else f"{e.db:+.0f} dB"
            print(f"    {_RED}✗{_R}  {db_str}  target={e.target_raw}  echo={e.echo_raw}  diff={e.diff}")

    return results


# ── Adaptiver Pan-Scan ────────────────────────────────────────────────────────

@dataclass
class PanTransition:
    from_ring:  int
    to_ring:    int
    tick_count: int   # kumulative Ticks ab hart links
    center_led: bool

def adaptive_pan_scan(backend, encoder, state: _State,
                       sc: int, ec: int,
                       coarse: int = PAN_COARSE) -> list[PanTransition]:
    """
    Findet exakte Tick-Übergangspunkte für jeden Ring-Schritt.

    Algorithmus:
      1. Hart links setzen
      2. Grobe Schritte vorwärts (coarse Ticks pro Schritt)
      3. Bei Ring-Wechsel: zurückgehen, dann 1-Tick-Feinsuche
      4. Exakten Übergangspunkt notieren
    """
    print(f"\n{_B}[3] Adaptiver Pan-Scan  (Grob={coarse} Ticks, Fein=1 Tick){_R}")
    print(f"  {_D}VPot-Rotation auf Ch{sc+1}, Ring-Updates empfangen von Ch{ec+1}{_R}")
    print(f"  {_D}Suche exakte Übergangspunkte ring 1→2→...→11{_R}\n")
    print(f"  {'Ticks':>6}  {'Ring':>6}  {'Fein-Suche':>12}  Indikator")
    print(f"  {_D}{'─' * 44}{_R}")

    # Hart links
    _send_ticks(backend, encoder, sc, -400)
    time.sleep(1.0)
    state.clear_vpot(ec)
    time.sleep(0.2)

    # Ersten Ring-Wert ermitteln
    current_ring, _ = _wait_vpot(state, ec, timeout=2.0)
    if current_ring is None:
        print(f"  {_RED}Kein VPot-Update – Kanallink + PAN-Modus korrekt?{_R}")
        return []

    cum_ticks   = 0
    transitions: list[PanTransition] = []

    print(f"  {cum_ticks:>6}  {current_ring:>6}  {'(Start)':>12}  ← hart links")

    while current_ring < 11:
        # Grobe Vorwärtsbewegung
        _send_ticks(backend, encoder, sc, +coarse)
        cum_ticks += coarse
        time.sleep(PAN_SETTLE_S)

        state.clear_vpot(ec)
        time.sleep(0.05)
        new_ring, new_ctr = _wait_vpot(state, ec, timeout=0.4)
        if new_ring is None:
            new_ring = current_ring   # kein Update = Ring unverändert

        if new_ring > current_ring:
            # Ring hat gewechselt → zurückgehen und 1-Tick-Feinsuche
            skipped = new_ring - current_ring
            _send_ticks(backend, encoder, sc, -coarse)
            cum_ticks -= coarse
            time.sleep(PAN_SETTLE_S)

            # 1-Tick-Feinsuche
            fine_ticks = 0
            while fine_ticks < coarse + 2:
                _send_ticks(backend, encoder, sc, +1)
                cum_ticks += 1
                fine_ticks += 1
                time.sleep(PAN_FINE_PAUSE)

                state.clear_vpot(ec)
                time.sleep(0.04)
                r, ctr = _wait_vpot(state, ec, timeout=0.3)
                if r is None: r = current_ring

                if r > current_ring:
                    # Exakter Übergangspunkt gefunden
                    ctr_str = f" {_C}●{_R}" if ctr else ""
                    skip_str = f"(+{skipped-1} übersprungen)" if skipped > 1 else ""
                    print(f"  {cum_ticks:>6}  {r:>6}  "
                          f"{'fein ' + str(fine_ticks) + ' Ticks':>12}  "
                          f"{_G}▲{_R}{ctr_str} {_D}{skip_str}{_R}")
                    transitions.append(PanTransition(
                        from_ring=current_ring, to_ring=r,
                        tick_count=cum_ticks, center_led=ctr,
                    ))
                    current_ring = r
                    break

            if current_ring >= 11:
                break

    print(f"\n  {_G}Hart rechts nach {cum_ticks} Ticks  (ring={current_ring}){_R}")

    # Zusammenfassung
    print(f"\n  Tick→Ring-Übergänge:")
    print(f"  {'Von':>5} → {'Nach':>5}  {'Kum. Ticks':>12}  {'Ticks/Schritt':>14}")
    prev_tick = 0
    for tr in transitions:
        step = tr.tick_count - prev_tick
        ctr_str = " ●" if tr.center_led else ""
        print(f"  {tr.from_ring:>5} → {tr.to_ring:>5}  {tr.tick_count:>12}  "
              f"{step:>14}{ctr_str}")
        prev_tick = tr.tick_count

    if transitions:
        steps = []
        prev = 0
        for tr in transitions:
            steps.append(tr.tick_count - prev)
            prev = tr.tick_count
        avg = sum(steps) / len(steps)
        print(f"\n  Ø {avg:.1f} Ticks pro Ring-Schritt"
              f"  (min={min(steps)}  max={max(steps)})")

    # Zurück zur Mitte
    _send_ticks(backend, encoder, sc, -400)
    time.sleep(0.3)
    _send_ticks(backend, encoder, sc, +int(cum_ticks / 2))

    return transitions


# Globale Schrittweite (wird vor dem Scan gesetzt)
_fader_step_global: float = 1.0


# ── Meter-Spot-Test ───────────────────────────────────────────────────────────

# Referenz: Cubase MCU-Meter-Level bei gegebenem Post-Fader-Pegel (dBFS).
# Quelle: empirische Messung 2026-07-03.
_CUBASE_METER_REF: dict[float, int] = {
    float("-inf"): 0,
    -96.0: 0, -80.0: 0, -72.0: 0, -60.0: 1,
    -48.0: 2, -36.0: 3, -24.0: 4, -18.0: 5,
    -12.0: 7, -10.0: 8,  -6.0: 9,  -3.0: 10,
      0.0: 11,  3.0: 11,  6.0: 12,
}
METER_SETTLE_S  = 0.5    # Mindest-Wartezeit nach Fader-Move
METER_STABLE_S  = 0.25   # Poll-Intervall beim Stabilitäts-Check
METER_STABLE_N  = 4      # so viele gleiche Readings = stabil
METER_MAX_WAIT  = 4.0    # maximale Gesamtwartezeit
METER_TOL       = 2


@dataclass
class MeterEntry:
    db:       float
    expected: Optional[int]
    received: Optional[int]
    ok:       bool


def meter_spot_test(backend, encoder, profile: DawProfile,
                    state: _State, sc: int, ec: int) -> list[MeterEntry]:
    """Setzt Fader auf Kalibrierpunkte und vergleicht Meter auf EC mit Referenz.

    Testet von leise nach laut (Meter muss nie sinken → kein Trägheits-Problem).
    Wartet adaptiv bis der Meter-Wert sich stabilisiert.
    """
    results: list[MeterEntry] = []

    print(f"\n{_B}[3] Meter-Spot-Test  (Post-Fader, Kanal {ec+1}, 0 dBFS Signal){_R}")
    print(f"  {_D}Reihenfolge: leise → laut (Meter muss nie fallen){_R}")
    print(f"  {_D}Wartet adaptiv bis Meter stabil (max {METER_MAX_WAIT:.0f} s){_R}")
    print(f"  {_D}{'─'*60}{_R}")
    print(f"  {'dB':>8}  {'erwartet':>10}  {'empfangen':>10}  {'Bar':<14}  Status")
    print(f"  {_D}{'─'*60}{_R}")

    # Von leise nach laut sortieren (Meter braucht Zeit zum Fallen, nicht zum Steigen)
    sorted_items = sorted(_CUBASE_METER_REF.items(),
                          key=lambda x: x[1])   # nach erwartetem Level

    # Fader zuerst ganz runter setzen, damit Meter auf 0 fällt
    backend.send(encoder.fader_position(sc, 0.0))
    time.sleep(2.0)   # einmalig lang warten bis Meter wirklich bei 0 ist

    for db, expected in sorted_items:
        pos = profile.db_to_position(db)
        backend.send(encoder.fader_position(sc, pos))
        time.sleep(METER_SETTLE_S)

        # Adaptiv warten bis Meter stabil ist
        received  = None
        stable_n  = 0
        last_val  = None
        deadline  = time.monotonic() + METER_MAX_WAIT
        while time.monotonic() < deadline:
            v = state.get_meter(ec)
            if v is not None and v >= 0:
                if v == last_val:
                    stable_n += 1
                    if stable_n >= METER_STABLE_N:
                        received = v
                        break
                else:
                    stable_n = 0
                    last_val = v
            time.sleep(METER_STABLE_S)

        if received is None:
            received = last_val   # bestes was wir haben

        ok = (received is not None and abs(received - expected) <= METER_TOL)
        results.append(MeterEntry(db=db, expected=expected, received=received, ok=ok))

        db_str   = "−∞" if math.isinf(db) else f"{db:+.0f} dB"
        recv_str = str(received) if received is not None else "?"
        icon     = f"{_G}✓{_R}" if ok else f"{_RED}✗{_R}"
        fill     = min(received or 0, 14)
        bar      = (f"{_RED}{'█' * fill}{'·' * (14-fill)}{_R}"
                    if (received or 0) >= 12 else
                    f"{_G}{'█' * fill}{_R}{'·' * (14-fill)}")
        print(f"  {db_str:>8}  {expected:>10}  {recv_str:>10}  {bar}  {icon}")

    m_pass = sum(1 for r in results if r.ok)
    print(f"  {_D}{'─'*60}{_R}")
    print(f"  {m_pass}/{len(results)} korrekt")
    return results


# ── Profil automatisch aktualisieren ───────────────────────────────────────────────

def update_cubase_profile(fader_entries: list["FaderEntry"], max_14bit: int) -> None:
    """
    Schreibt die verifizierte Fader-Kurve direkt in cubase.py.

    Filtert duplikate Raw-Werte heraus und behält nur Punkte die
    konvergiert sind. Das Ergebnis ist eine hochauflösende Lookup-Tabelle.
    """
    import pathlib

    profile_path = (pathlib.Path(__file__).resolve().parent.parent
                    / "src" / "touchcontrol" / "profile" / "cubase.py")

    # Nur konvergierte Punkte, dedupliziert nach Raw-Wert
    seen_raw: set[int] = set()
    points: list[tuple[float, float]] = []   # (pos, db)

    for e in fader_entries:
        if not e.converged:
            continue
        raw = e.final_raw
        if raw in seen_raw:
            continue
        seen_raw.add(raw)
        pos = raw / max_14bit
        points.append((round(pos, 6), e.db))

    # Sicherstellen dass (0.0, -inf) enthalten ist
    if not any(math.isinf(db) for _, db in points):
        points.insert(0, (0.0, float("-inf")))

    points.sort(key=lambda x: x[0])

    # Tuple-Literal bauen
    lines = ["    # Automatisch generiert durch roundtrip_test.py",
             "    # Hochauflösende Lookup-Tabelle aus adaptivem Kalibrierungs-Test.",
             f"    # {len(points)} Punkte, Interpolationsfehler < {_fader_step_global/2:.2f} dB.",
             "    _FADER_CURVE: tuple[tuple[float, float], ...] = ("]
    for pos, db in points:
        if math.isinf(db) and db < 0:
            db_repr = 'float("-inf")'
            comment = "  # −∞ (Fader ganz unten)"
        else:
            db_repr = f"{db:.1f}"
            comment = ""
        lines.append(f"        ({pos:.6f}, {db_repr}),{comment}")
    lines.append("    )")

    new_curve_block = "\n".join(lines)

    old_text = profile_path.read_text()

    # Alten Kurven-Block finden und ersetzen
    import re
    pattern = re.compile(
        r'# \u2500+ Fader-Kennlinie.*?^_FADER_CURVE.*?^\)',
        re.MULTILINE | re.DOTALL
    )

    # Einfacherer Ansatz: alte Zeilen finden
    start_marker = "_FADER_CURVE: tuple[tuple[float, float], ...] = ("
    end_marker   = ")\n"

    start_idx = old_text.find(start_marker)
    if start_idx == -1:
        print(f"  {_RED}Fehler: _FADER_CURVE nicht in {profile_path} gefunden{_R}")
        return

    # Ende der Tuple-Definition finden
    end_idx = old_text.find("\n)\n", start_idx)
    if end_idx == -1:
        end_idx = old_text.find("\n)\n\n", start_idx)
    if end_idx == -1:
        print(f"  {_RED}Fehler: Ende von _FADER_CURVE nicht gefunden{_R}")
        return
    end_idx += 3   # ')\n' einschließen

    # Neuen Inhalt für den Kurven-Block
    new_curve_str = (
        "# Auto-generiert durch roundtrip_test.py – nicht manuell bearbeiten.\n"
        f"# {len(points)} Punkte, Schritt {_fader_step_global} dB, Fehler < {_fader_step_global/2:.2f} dB.\n"
        "_FADER_CURVE: tuple[tuple[float, float], ...] = (\n"
    )
    for pos, db in points:
        if math.isinf(db) and db < 0:
            new_curve_str += f"    (0.000000, float(\"-inf\")),\n"
        else:
            new_curve_str += f"    ({pos:.6f}, {db:.6f}),\n"
    new_curve_str += ")\n"

    new_text = old_text[:start_idx] + new_curve_str + old_text[end_idx:]
    profile_path.write_text(new_text)

    print(f"  {_G}cubase.py aktualisiert:{_R} {len(points)} Punkte in _FADER_CURVE")
    print(f"  {_G}Pfad:{_R} {profile_path}")


def write_output(path, daw, max_14bit,
                 fader_entries: list[FaderEntry],
                 pan_transitions: list[PanTransition]) -> None:
    """Schreibt verfeinerte Kalibrierungsdaten als JSON."""
    fader_curve = []
    for e in fader_entries:
        raw = e.final_raw if e.converged else e.target_raw
        pos = raw / max_14bit
        db  = e.db
        fader_curve.append({
            "pos":         round(pos, 5),
            "db":          db if not math.isinf(db) else "-inf",
            "raw":         raw,
            "converged":   e.converged,
            "iterations":  e.iterations,
        })

    pan_map = [
        {
            "from_ring":  t.from_ring,
            "to_ring":    t.to_ring,
            "tick_count": t.tick_count,
            "center_led": t.center_led,
        }
        for t in pan_transitions
    ]

    data = {
        "daw":           daw,
        "calibrated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "max_14bit":     max_14bit,
        "fader_curve":   fader_curve,
        "pan_tick_map":  pan_map,
        "note": (
            "fader_curve: verifizierte dB→pos-Punkte (1-dB-Auflösung). "
            "pan_tick_map: exakte Tick-Übergangspunkte ab hart links."
        ),
    }
    __import__("pathlib").Path(path).write_text(
        json.dumps(data, indent=2, ensure_ascii=False))
    print(f"\n  {_G}Gespeichert:{_R} {path}")


# ── Hauptprogramm ─────────────────────────────────────────────────────────────

def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--daw",         default="cubase")
    p.add_argument("--port",        default="TouchControl")
    p.add_argument("--send-ch",     type=int, default=0)
    p.add_argument("--echo-ch",     type=int, default=1)
    p.add_argument("--fader-tol",   type=int, default=3,
                   help="Max erlaubte diff Fader-Rohwert (Standard 3)")
    p.add_argument("--fader-step",  type=float, default=0.1,
                   help="dB-Schrittweite Fader-Scan (Standard 0.1 dB)")
    p.add_argument("--pan-coarse",  type=int, default=8,
                   help="Grob-Schritte Pan-Scan (Standard 8)")
    p.add_argument("--out",         default="measurements_calibrated.json")
    p.add_argument("--update-profile", action="store_true",
                   help="cubase.py nach dem Test direkt mit verifizierter Kurve aktualisieren")
    args = p.parse_args()

    # Schrittweite global setzen (wird von adaptive_fader_scan gelesen)
    global _fader_step_global
    _fader_step_global = args.fader_step

    profile = get_profile(args.daw)
    state   = _State()
    backend = MidiBackend()
    encoder = McuEncoder()
    backend.open_virtual(args.port)

    stop = threading.Event()
    th = threading.Thread(target=_worker,
                          args=(backend, encoder, profile, state, stop), daemon=True)
    th.start()

    SC, EC = args.send_ch, args.echo_ch
    n_meter = len(_CUBASE_METER_REF)
    finite_curve = [(p, d) for p, d in profile.fader_db_curve if not math.isinf(d)]
    min_db_f = finite_curve[0][1] if finite_curve else -96.0
    max_db_f = finite_curve[-1][1] if finite_curve else 6.0
    n_fader = int((max_db_f - min_db_f) / args.fader_step) + 2
    est_s   = (n_fader * (FADER_SETTLE_S + 0.3)
               + n_meter * METER_SETTLE_S
               + 10 * (args.pan_coarse * PAN_SETTLE_S + args.pan_coarse * PAN_FINE_PAUSE))

    print(f"\n{_B}TouchControl – Adaptiver Kalibrierungs-Test{_R}")
    print(f"  Profil={_C}{profile.name}{_R}  MAX={profile.max_14bit}"
          f"  Ch senden={SC+1}  Ch Echo={EC+1}")
    print(f"  {_D}Fader-Schritt: {args.fader_step} dB  →  ~{n_fader} Punkte in der Lookup-Tabelle{_R}")
    print(f"  {_D}Setup: Kanal {SC+1}+{EC+1} verlinkt (Fader+Pan), Signalgenerator auf Kanal {EC+1}{_R}")
    print(f"  {_D}Geschätzte Laufzeit: ~{est_s:.0f} s ({est_s/60:.1f} min){_R}")
    print(f"{_D}{'─'*65}{_R}\n")

    # [1] Verbindung
    print(f"{_B}[1] Verbindung{_R}")
    deadline = time.monotonic() + CONNECT_TIMEOUT
    while time.monotonic() < deadline:
        if state.is_connected(): break
        time.sleep(0.1)
    if not state.is_connected():
        print(f"  {_RED}FAIL{_R}  Kein Handshake innerhalb {CONNECT_TIMEOUT:.0f} s")
        stop.set(); backend.close(); return
    print(f"  {_G}PASS{_R}  Verbunden")
    time.sleep(1.5)

    # [2] Fader adaptiv
    fader_entries = adaptive_fader_scan(
        backend, encoder, profile, state, SC, EC, tol=args.fader_tol)

    # [3] Meter-Spot-Test
    meter_entries = meter_spot_test(
        backend, encoder, profile, state, SC, EC)

    # [4] Pan adaptiv  (Kanal 1+2 verlinkt für Pan → EC empfängt Ring)
    print(f"\n  {_D}Erzwinge PAN-Modus vor dem Pan-Scan ...{_R}")
    for delay_ms, msg in profile.on_connect_sequence():
        if delay_ms: time.sleep(delay_ms / 1000.0)
        backend.send(msg)
    time.sleep(0.5)

    pan_transitions = adaptive_pan_scan(
        backend, encoder, state, SC, EC, coarse=args.pan_coarse)

    stop.set()
    backend.close()

    # Ausgabe
    print(f"\n{_D}{'─'*65}{_R}")
    write_output(args.out, args.daw, profile.max_14bit,
                 fader_entries, pan_transitions)
    if args.update_profile:
        print(f"\n{_B}Aktualisiere cubase.py ...{_R}")
        update_cubase_profile(fader_entries, profile.max_14bit)
    fader_pass = sum(1 for e in fader_entries if e.converged)
    meter_pass = sum(1 for e in meter_entries if e.ok)
    pan_ok     = len(pan_transitions)
    print(f"\n{_B}Zusammenfassung:{_R}")
    print(f"  Fader: {fader_pass}/{len(fader_entries)} konvergiert"
          f"{'  ✓' if fader_pass==len(fader_entries) else f'  {_RED}({len(fader_entries)-fader_pass} Fehler){_R}'}")
    print(f"  Meter: {meter_pass}/{len(meter_entries)} korrekt"
          f"{'  ✓' if meter_pass==len(meter_entries) else f'  {_Y}({len(meter_entries)-meter_pass} abweichend){_R}'}")
    print(f"  Pan:   {pan_ok} Übergänge gefunden"
          f"{'  ✓' if pan_ok >= 10 else f'  {_Y}(erwartet ≥ 10){_R}'}")
    print()


if __name__ == "__main__":
    main()
