"""``SurfaceController`` – kapselt eine MCU-Surface (ein Geraet, 8 Kanaele).

Eine *Surface* ist ein physisches (oder virtuelles) MCU-Geraet: ein
MIDI-Port-Paar, 8 Kanalzuege, ein Profil. Der Controller verbindet alle
Bausteine und verwaltet den **Verbindungs-Lebenszyklus**:

* Auf *jeden* ``HostConnectionQueryEvent`` antworten (nicht nur einmal).
* Eine **(Wieder-)Verbindung erkennen** – erste oder neue Verbindung nach
  einer Pause laenger als ``HEARTBEAT_TIMEOUT`` Sekunden.
* Bei jeder (Wieder-)Verbindung ``profile.on_connect_sequence()`` ausfuehren
  → automatischer Voll-Abgleich ohne manuelles Toggeln in der DAW.
* Bei **Verbindungsverlust** (kein Heartbeat) den Zustand als getrennt
  markieren, damit der naechste Query wieder als Neuverbindung gilt.

Die Klasse ist **Kivy-frei**: sie hat eine ``poll()``-Methode, die die App
regelmaessig aufruft (z. B. per ``Clock.schedule_interval``).
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from touchcontrol.mcu import McuDecoder, McuEncoder
from touchcontrol.mcu.events import (
    HostConnectionQueryEvent,
    IdentityQueryEvent,
    McuEvent,
)
from touchcontrol.midi import MidiBackend
from touchcontrol.model import MixerState
from touchcontrol.profile import DawProfile

#: Sekunden ohne ``HostConnectionQueryEvent``, nach denen die Verbindung
#: als getrennt gilt. Der naechste Query loest dann erneut ``on_connect``aus.
HEARTBEAT_TIMEOUT: float = 4.0


class SurfaceController:
    """Steuert eine MCU-Surface und verwaltet ihren Verbindungs-Lebenszyklus.

    :param backend: Geoeffneter :class:`~touchcontrol.midi.MidiBackend`.
    :param profile: DAW-Profil (Kennlinien + Verbindungssequenz).
    :param mixer_state: :class:`~touchcontrol.model.MixerState`-Instanz,
        die Events empfaengt und die UI benachrichtigt.
    :param device_id: MCU-Geraete-ID (``0x14`` = Main, ``0x15`` = Extender).
    :param on_connected: Optionaler Callback, der bei jeder
        (Wieder-)Verbindung aufgerufen wird.
    :param on_disconnected: Optionaler Callback bei Verbindungsverlust.
    """

    def __init__(
        self,
        backend:       MidiBackend,
        profile:       DawProfile,
        mixer_state:   MixerState,
        device_id:     int = 0x14,
        on_connected:  Callable[[], None] | None = None,
        on_disconnected: Callable[[], None] | None = None,
    ) -> None:
        self._backend   = backend
        self._profile   = profile
        self._mixer     = mixer_state
        self._device_id = device_id
        self._decoder   = McuDecoder()
        self._encoder   = McuEncoder()

        self._on_connected    = on_connected
        self._on_disconnected = on_disconnected

        # Verbindungs-Tracking
        self._connected:       bool  = False
        self._last_query_time: float = 0.0

        # Laufende Timer fuer die verzoegerte Verbindungssequenz
        self._pending_timers: list[threading.Timer] = []

    # ── Oeffentliche API ──────────────────────────────────────────────────────

    @property
    def connected(self) -> bool:
        """True, wenn die DAW aktuell als verbunden gilt."""
        return self._connected

    @property
    def profile(self) -> DawProfile:
        """Das aktive DAW-Profil."""
        return self._profile

    def poll(self, _dt: float = 0.0) -> None:
        """MIDI-Nachrichten abholen und verarbeiten.

        Muss regelmaessig im **Hauptthread** aufgerufen werden.
        Kompatibel mit ``Clock.schedule_interval(surface.poll, 1/POLL_HZ)``.

        :param _dt: Zeitdelta (wird von Kivy Clock geliefert, hier ignoriert).
        """
        self._check_heartbeat_timeout()

        for message in self._backend.poll():
            event = self._decoder.decode(message)
            if event is not None:
                self._dispatch(event)

    def close(self) -> None:
        """Verbindungssequenz-Timer abbrechen und Backend schliessen."""
        self._cancel_pending_timers()
        self._backend.close()

    # ── Interne Verbindungslogik ───────────────────────────────────────────────

    def _check_heartbeat_timeout(self) -> None:
        """Markiert die Verbindung als getrennt, wenn der Heartbeat ausbleibt."""
        if self._connected:
            elapsed = time.monotonic() - self._last_query_time
            if elapsed > HEARTBEAT_TIMEOUT:
                self._connected = False
                print(
                    f"[SurfaceController] Verbindung verloren "
                    f"(kein Heartbeat seit {elapsed:.1f} s).",
                    flush=True,
                )
                if self._on_disconnected:
                    self._on_disconnected()

    def _dispatch(self, event: McuEvent) -> None:
        """Ein einzelnes Event verarbeiten."""
        if isinstance(event, HostConnectionQueryEvent):
            self._handle_host_query(event)
        elif isinstance(event, IdentityQueryEvent):
            self._backend.send(self._encoder.identity_reply(event.device_id))
        else:
            # FaderEvent, MeterEvent, ButtonEvent, VPotEvent, LcdEvent …
            self._mixer.apply_event(event)

    def _handle_host_query(self, event: HostConnectionQueryEvent) -> None:
        """Auf den MCU-Handshake antworten und ggf. Verbindungssequenz starten."""
        if event.device_id != self._device_id:
            return   # Andere Geraete-ID (z. B. Extender) – ignorieren

        # Immer antworten, auch bei wiederholtem Heartbeat.
        self._backend.send(self._encoder.host_connection_reply(event.device_id))

        was_connected = self._connected
        self._connected = True
        self._last_query_time = time.monotonic()

        if not was_connected:
            # (Wieder-)Verbindung → Profil-Sequenz ausfuehren
            print(
                f"[SurfaceController] Verbunden mit DAW "
                f"(device_id=0x{event.device_id:02X}, profil={self._profile.name}).",
                flush=True,
            )
            self._run_connect_sequence()
            if self._on_connected:
                self._on_connected()

    def _run_connect_sequence(self) -> None:
        """Sendet die DAW-spezifische Startsequenz nach dem Handshake.

        Verzoegerte Nachrichten (z. B. Cubase TRACK→PAN-Toggle) werden
        per ``threading.Timer`` geplant, damit der Hauptthread nicht blockiert.
        """
        self._cancel_pending_timers()

        for delay_ms, msg in self._profile.on_connect_sequence():
            if delay_ms == 0:
                self._backend.send(msg)
            else:
                t = threading.Timer(
                    delay_ms / 1000.0,
                    self._backend.send,
                    args=[msg],
                )
                t.daemon = True
                t.start()
                self._pending_timers.append(t)

    def _cancel_pending_timers(self) -> None:
        for t in self._pending_timers:
            t.cancel()
        self._pending_timers.clear()
