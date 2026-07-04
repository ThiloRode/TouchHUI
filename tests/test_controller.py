"""Tests fuer SurfaceController (touchcontrol.controller)."""

from __future__ import annotations

import time
from unittest.mock import MagicMock, call, patch

import pytest

from touchcontrol.controller import HEARTBEAT_TIMEOUT, SurfaceController
from touchcontrol.mcu.events import (
    ButtonEvent,
    FaderEvent,
    HostConnectionQueryEvent,
    IdentityQueryEvent,
    LcdEvent,
    MeterEvent,
)
from touchcontrol.profile import CUBASE_PROFILE, ABLETON_PROFILE, GENERIC_PROFILE


# ── Hilfsfunktionen ───────────────────────────────────────────────────────────

def _make_surface(
    profile=GENERIC_PROFILE,
    device_id=0x14,
    on_connected=None,
    on_disconnected=None,
) -> tuple[SurfaceController, MagicMock, MagicMock]:
    """Erzeugt einen SurfaceController mit Mock-Backend und Mock-MixerState."""
    backend = MagicMock()
    backend.poll.return_value = []
    mixer   = MagicMock()
    surface = SurfaceController(
        backend=backend,
        profile=profile,
        mixer_state=mixer,
        device_id=device_id,
        on_connected=on_connected,
        on_disconnected=on_disconnected,
    )
    return surface, backend, mixer


def _query(device_id: int = 0x14) -> HostConnectionQueryEvent:
    return HostConnectionQueryEvent(device_id=device_id)


def _inject(surface: SurfaceController, *events) -> None:
    """Events direkt in _dispatch schicken (umgeht Decoder)."""
    for ev in events:
        surface._dispatch(ev)


# ── Verbindungs-Handshake ─────────────────────────────────────────────────────

class TestHandshake:
    def test_reply_sent_on_query(self):
        surface, backend, _ = _make_surface()
        _inject(surface, _query(0x14))
        backend.send.assert_called()
        # Reply muss SysEx fuer device_id 0x14 enthalten
        reply_bytes = backend.send.call_args[0][0]
        assert reply_bytes[4] == 0x14

    def test_wrong_device_id_ignored(self):
        surface, backend, _ = _make_surface(device_id=0x14)
        _inject(surface, _query(0x15))   # Extender-ID
        backend.send.assert_not_called()

    def test_identity_query_sends_reply(self):
        surface, backend, _ = _make_surface()
        _inject(surface, IdentityQueryEvent(device_id=0x00))
        backend.send.assert_called_once()

    def test_initially_not_connected(self):
        surface, _, _ = _make_surface()
        assert not surface.connected

    def test_connected_after_first_query(self):
        surface, _, _ = _make_surface()
        _inject(surface, _query())
        assert surface.connected


# ── Verbindungs-Lebenszyklus ─────────────────────────────────────────────────

class TestConnectionLifecycle:
    def test_on_connected_callback_on_first_query(self):
        cb = MagicMock()
        surface, _, _ = _make_surface(on_connected=cb)
        _inject(surface, _query())
        cb.assert_called_once()

    def test_on_connected_not_repeated_on_heartbeat(self):
        cb = MagicMock()
        surface, _, _ = _make_surface(on_connected=cb)
        _inject(surface, _query(), _query(), _query())
        cb.assert_called_once()

    def test_on_disconnected_after_timeout(self):
        cb = MagicMock()
        surface, _, _ = _make_surface(on_disconnected=cb)
        _inject(surface, _query())
        # Timeout simulieren: _last_query_time in die Vergangenheit schieben
        surface._last_query_time -= HEARTBEAT_TIMEOUT + 1
        surface._check_heartbeat_timeout()
        cb.assert_called_once()

    def test_reconnect_after_timeout_triggers_on_connected_again(self):
        cb = MagicMock()
        surface, _, _ = _make_surface(on_connected=cb)
        _inject(surface, _query())
        surface._last_query_time -= HEARTBEAT_TIMEOUT + 1
        surface._check_heartbeat_timeout()   # → getrennt
        _inject(surface, _query())            # → neues Verbinden
        assert cb.call_count == 2

    def test_no_timeout_if_heartbeat_arrives_in_time(self):
        cb = MagicMock()
        surface, _, _ = _make_surface(on_disconnected=cb)
        _inject(surface, _query())
        surface._last_query_time -= HEARTBEAT_TIMEOUT - 1  # noch OK
        surface._check_heartbeat_timeout()
        cb.assert_not_called()
        assert surface.connected


# ── Verbindungssequenz ────────────────────────────────────────────────────────

class TestConnectSequence:
    def test_cubase_connect_sequence_sends_track_pan(self):
        surface, backend, _ = _make_surface(profile=CUBASE_PROFILE)
        _inject(surface, _query())
        # Erste sofortige Nachricht (delay=0): TRACK-Taste druecken
        calls = [c[0][0] for c in backend.send.call_args_list]
        # Handshake-Reply + TRACK-press muessen enthalten sein
        assert any(msg == [0x90, 0x28, 0x7F] for msg in calls)

    def test_ableton_no_connect_sequence(self):
        surface, backend, _ = _make_surface(profile=ABLETON_PROFILE)
        _inject(surface, _query())
        # Nur Handshake-Reply, keine weiteren Nachrichten synchron
        # (Ableton hat leere Sequenz)
        calls = [c[0][0] for c in backend.send.call_args_list]
        assert not any(msg == [0x90, 0x28, 0x7F] for msg in calls)

    def test_connect_sequence_runs_again_after_reconnect(self):
        surface, backend, _ = _make_surface(profile=CUBASE_PROFILE)
        _inject(surface, _query())
        first_count = backend.send.call_count

        # Verbindung trennen + neu verbinden
        surface._last_query_time -= HEARTBEAT_TIMEOUT + 1
        surface._check_heartbeat_timeout()
        backend.reset_mock()
        _inject(surface, _query())

        # Sequenz muss erneut gesendet worden sein
        calls = [c[0][0] for c in backend.send.call_args_list]
        assert any(msg == [0x90, 0x28, 0x7F] for msg in calls)

    def test_pending_timers_cancelled_on_reconnect(self):
        surface, backend, _ = _make_surface(profile=CUBASE_PROFILE)
        _inject(surface, _query())
        timers_after_first = list(surface._pending_timers)

        surface._last_query_time -= HEARTBEAT_TIMEOUT + 1
        surface._check_heartbeat_timeout()
        _inject(surface, _query())

        # Kurz warten, damit gecancelte Timer-Threads beendet werden
        time.sleep(0.05)
        # Alle alten Timer muessen nach cancel() gestoppt sein
        for t in timers_after_first:
            assert not t.is_alive()


# ── Event-Dispatch ────────────────────────────────────────────────────────────

class TestEventDispatch:
    def test_fader_event_goes_to_mixer(self):
        surface, _, mixer = _make_surface()
        ev = FaderEvent(channel=0, position=0.5)
        _inject(surface, ev)
        mixer.apply_event.assert_called_once_with(ev)

    def test_meter_event_goes_to_mixer(self):
        surface, _, mixer = _make_surface()
        ev = MeterEvent(channel=2, level=7)
        _inject(surface, ev)
        mixer.apply_event.assert_called_once_with(ev)

    def test_button_event_goes_to_mixer(self):
        surface, _, mixer = _make_surface()
        ev = ButtonEvent(note=0x10, pressed=True)
        _inject(surface, ev)
        mixer.apply_event.assert_called_once_with(ev)

    def test_lcd_event_goes_to_mixer(self):
        surface, _, mixer = _make_surface()
        ev = LcdEvent(device_id=0x14, offset=56, text="Drums  ")
        _inject(surface, ev)
        mixer.apply_event.assert_called_once_with(ev)

    def test_events_processed_without_connection(self):
        """Events kommen auch an wenn kein Handshake stattgefunden hat."""
        surface, _, mixer = _make_surface()
        assert not surface.connected
        ev = FaderEvent(channel=0, position=0.8)
        _inject(surface, ev)
        mixer.apply_event.assert_called_once_with(ev)


# ── poll()-Integration ────────────────────────────────────────────────────────

class TestPoll:
    def test_poll_calls_backend(self):
        surface, backend, _ = _make_surface()
        surface.poll()
        backend.poll.assert_called_once()

    def test_poll_accepts_dt_argument(self):
        """Kompatibel mit Kivy Clock.schedule_interval."""
        surface, _, _ = _make_surface()
        surface.poll(0.016)   # darf kein TypeError werfen

    def test_poll_dispatches_decoded_events(self):
        surface, backend, mixer = _make_surface()
        # Backend liefert rohe Fader-Bytes (Kanal 0, Position ~0.5)
        fader_raw = [0xE0, 0x30, 0x37]   # raw=0x1BB0 ≈ 7024
        backend.poll.return_value = [fader_raw]
        surface.poll()
        mixer.apply_event.assert_called_once()

    def test_close_cancels_timers_and_closes_backend(self):
        surface, backend, _ = _make_surface()
        surface.close()
        backend.close.assert_called_once()
