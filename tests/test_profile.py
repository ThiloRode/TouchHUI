"""Tests fuer das DAW-Profil-Modul (touchcontrol.profile)."""

from __future__ import annotations

import math
import pytest

from touchcontrol.profile import (
    ABLETON_PROFILE,
    CUBASE_PROFILE,
    GENERIC_PROFILE,
    get_profile,
)
from touchcontrol.profile.base import DawProfile


# ── Fixtures ──────────────────────────────────────────────────────────────────

PROFILES = [CUBASE_PROFILE, ABLETON_PROFILE, GENERIC_PROFILE]


# ── get_profile ───────────────────────────────────────────────────────────────

class TestGetProfile:
    def test_cubase_by_name(self):
        assert get_profile("cubase") is CUBASE_PROFILE

    def test_ableton_by_name(self):
        assert get_profile("ableton") is ABLETON_PROFILE

    def test_case_insensitive(self):
        assert get_profile("Cubase") is CUBASE_PROFILE
        assert get_profile("ABLETON") is ABLETON_PROFILE

    def test_unknown_falls_back_to_generic(self):
        assert get_profile("protools") is GENERIC_PROFILE
        assert get_profile("") is GENERIC_PROFILE


# ── Profil-Grundeigenschaften ─────────────────────────────────────────────────

class TestProfileProperties:
    def test_cubase_max(self):
        assert CUBASE_PROFILE.max_14bit == 15280

    def test_ableton_max(self):
        assert ABLETON_PROFILE.max_14bit == 16383

    def test_cubase_has_clip_level(self):
        assert CUBASE_PROFILE.meter_clip_level == 12

    def test_ableton_no_clip_level(self):
        assert ABLETON_PROFILE.meter_clip_level is None

    def test_cubase_center_led(self):
        assert CUBASE_PROFILE.vpot_center_led is True

    def test_ableton_no_center_led(self):
        assert ABLETON_PROFILE.vpot_center_led is False

    def test_all_profiles_have_name(self):
        for p in PROFILES:
            assert isinstance(p.name, str) and p.name

    def test_all_profiles_have_curve(self):
        for p in PROFILES:
            assert len(p.fader_db_curve) >= 4

    def test_curve_sorted_ascending(self):
        for p in PROFILES:
            positions = [pos for pos, _ in p.fader_db_curve]
            assert positions == sorted(positions)


# ── meter_fraction ────────────────────────────────────────────────────────────

class TestMeterFraction:
    def test_silence_is_zero(self):
        for p in PROFILES:
            assert p.meter_fraction(0) == 0.0

    def test_normal_max_is_one(self):
        for p in PROFILES:
            assert p.meter_fraction(p.meter_normal_max) == pytest.approx(1.0)

    def test_clip_level_clamps_to_one(self):
        # Cubase: Stufe 12 (Clip) soll auch 1.0 liefern (nicht > 1.0)
        assert CUBASE_PROFILE.meter_fraction(12) == pytest.approx(1.0)
        assert CUBASE_PROFILE.meter_fraction(15) == pytest.approx(1.0)

    def test_cubase_known_values(self):
        # Aus Messung: −18 dBFS = Stufe 5 → 5/11 ≈ 0.4545
        assert CUBASE_PROFILE.meter_fraction(5) == pytest.approx(5 / 11, rel=1e-4)
        # −6 dBFS = Stufe 9 → 9/11 ≈ 0.8182
        assert CUBASE_PROFILE.meter_fraction(9) == pytest.approx(9 / 11, rel=1e-4)

    def test_ableton_known_values(self):
        # Aus Messung: −18 dBFS = Stufe 8 → 8/11 ≈ 0.7273
        assert ABLETON_PROFILE.meter_fraction(8) == pytest.approx(8 / 11, rel=1e-4)


# ── is_clip ───────────────────────────────────────────────────────────────────

class TestIsClip:
    def test_cubase_normal_not_clip(self):
        for lvl in range(12):
            assert not CUBASE_PROFILE.is_clip(lvl)

    def test_cubase_clip_at_12(self):
        assert CUBASE_PROFILE.is_clip(12)
        assert CUBASE_PROFILE.is_clip(15)

    def test_ableton_never_clips(self):
        for lvl in range(16):
            assert not ABLETON_PROFILE.is_clip(lvl)

    def test_generic_never_clips(self):
        for lvl in range(16):
            assert not GENERIC_PROFILE.is_clip(lvl)


# ── position_to_db ────────────────────────────────────────────────────────────

class TestPositionToDb:
    def test_bottom_is_minus_inf(self):
        for p in PROFILES:
            assert math.isinf(p.position_to_db(0.0))
            assert p.position_to_db(0.0) < 0

    def test_top_is_plus_six(self):
        for p in PROFILES:
            assert p.position_to_db(1.0) == pytest.approx(6.0, abs=0.1)

    def test_cubase_unity_at_measured_position(self):
        # Unity bei 0.8419 soll 0 dB liefern
        db = CUBASE_PROFILE.position_to_db(0.8419)
        assert db == pytest.approx(0.0, abs=0.2)

    def test_ableton_unity_at_measured_position(self):
        db = ABLETON_PROFILE.position_to_db(0.8499)
        assert db == pytest.approx(0.0, abs=0.2)

    def test_cubase_known_curve_points(self):
        cases = [
            (0.5460, -12.0),
            (0.6856,  -6.0),
            (0.7538,  -3.0),
        ]
        for pos, expected_db in cases:
            db = CUBASE_PROFILE.position_to_db(pos)
            assert db == pytest.approx(expected_db, abs=0.3), \
                f"position={pos}: expected {expected_db} dB, got {db:.2f}"

    def test_clips_at_zero_and_one(self):
        for p in PROFILES:
            # Unter 0.0 bleibt -inf, ueber 1.0 bleibt am Maximum
            assert math.isinf(p.position_to_db(-0.5))
            assert p.position_to_db(1.5) == pytest.approx(p.position_to_db(1.0))

    def test_monotone_increasing(self):
        # Groessere Position → groesserer dB-Wert (ausser -inf-Bereich)
        for p in PROFILES:
            last = float("-inf")
            for pos in [0.3, 0.5, 0.7, 0.85, 1.0]:
                db = p.position_to_db(pos)
                if not math.isinf(db):
                    assert db > last or math.isinf(last)
                    last = db


# ── db_to_position ────────────────────────────────────────────────────────────

class TestDbToPosition:
    def test_minus_inf_gives_bottom(self):
        for p in PROFILES:
            assert p.db_to_position(float("-inf")) == pytest.approx(0.0, abs=0.01)

    def test_top_db_gives_one(self):
        for p in PROFILES:
            assert p.db_to_position(6.0) == pytest.approx(1.0, abs=0.01)

    def test_cubase_unity_roundtrip(self):
        # 0 dB → position → 0 dB
        pos = CUBASE_PROFILE.db_to_position(0.0)
        db  = CUBASE_PROFILE.position_to_db(pos)
        assert db == pytest.approx(0.0, abs=0.5)

    def test_ableton_unity_roundtrip(self):
        pos = ABLETON_PROFILE.db_to_position(0.0)
        db  = ABLETON_PROFILE.position_to_db(pos)
        assert db == pytest.approx(0.0, abs=0.5)

    def test_cubase_known_points(self):
        for expected_pos, db in [
            (0.5460, -12.0),
            (0.6856,  -6.0),
            (0.8419,   0.0),
        ]:
            pos = CUBASE_PROFILE.db_to_position(db)
            assert pos == pytest.approx(expected_pos, abs=0.01), \
                f"db={db}: expected pos {expected_pos:.4f}, got {pos:.4f}"


# ── on_connect_sequence ───────────────────────────────────────────────────────

class TestOnConnectSequence:
    def test_cubase_has_four_steps(self):
        seq = CUBASE_PROFILE.on_connect_sequence()
        assert len(seq) == 4

    def test_cubase_first_step_is_track_press(self):
        delay, msg = CUBASE_PROFILE.on_connect_sequence()[0]
        assert delay == 0
        assert msg == [0x90, 0x28, 0x7F]

    def test_cubase_delays_increase(self):
        delays = [d for d, _ in CUBASE_PROFILE.on_connect_sequence()]
        assert delays == sorted(delays)
        assert delays[0] == 0
        assert delays[-1] > 0

    def test_cubase_pan_button_in_sequence(self):
        msgs = [msg for _, msg in CUBASE_PROFILE.on_connect_sequence()]
        pan_presses = [m for m in msgs if m[1] == 0x2A]
        assert len(pan_presses) == 2   # press + release

    def test_ableton_empty_sequence(self):
        assert ABLETON_PROFILE.on_connect_sequence() == []

    def test_generic_empty_sequence(self):
        assert GENERIC_PROFILE.on_connect_sequence() == []

    def test_sequence_returns_list_of_lists(self):
        for delay, msg in CUBASE_PROFILE.on_connect_sequence():
            assert isinstance(delay, int)
            assert isinstance(msg, list)
            assert all(isinstance(b, int) for b in msg)
