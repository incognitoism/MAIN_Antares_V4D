"""Time grid, burn-in and detection delay (prompt A step 6)."""
import numpy as np
import pytest

from vega4d import timegrid as tg

T = [3650.0 * i / 11 for i in range(12)]


def test_frame_interval_is_331_8_days():
    assert tg.frame_interval_days(T) == pytest.approx(331.818, abs=1e-3)
    assert tg.grid_interval_days([T[0], T[4]], [0, 4]) == pytest.approx(331.818, abs=1e-3)
    with pytest.raises(ValueError):
        tg.frame_interval_days([0.0, 300.0, 700.0])


def test_burn_in_is_all_windows_of_state_0():
    feats = np.arange(12 * 8 * 2).reshape(12, 8, 2)
    assert np.array_equal(tg.burn_in_windows(feats, range(12)), feats[0])
    assert tg.burn_in_windows(feats, range(12)).shape == (8, 2)        # all W windows
    assert np.array_equal(tg.burn_in_windows(feats[[0, 4]], [0, 4]), feats[0])
    with pytest.raises(ValueError, match="no burn-in"):
        tg.burn_in_windows(feats[[3, 4]], [3, 4])


def test_delay_is_from_the_kinetics_onset_and_quantised():
    onset = 1324.66                                    # between states 3 (995 d) and 4 (1327 d)
    d = tg.detection_delay(4, onset, T)
    assert d.onset_step == 4 and d.delay_frames == 0
    assert d.delay_days == pytest.approx(T[4] - onset) == pytest.approx(d.min_delay_days)
    assert d.delay_days == pytest.approx(2.61, abs=0.01)
    d6 = tg.detection_delay(6, onset, T)
    assert d6.delay_frames == 2
    assert d6.delay_days - d.delay_days == pytest.approx(2 * 331.818, abs=1e-2)   # whole frames
    assert 0 < d.min_delay_days <= d.frame_days
    for s in (tg.format_delay(d), tg.format_delay(d6)):
        assert "quantised to one frame = 331.8 d" in s


def test_false_alarms_and_misses():
    assert tg.detection_delay(3, 1324.66, T).false_alarm           # before the onset
    assert tg.detection_delay(5, None, T).false_alarm              # stable structure
    assert tg.detection_delay(5, float("nan"), T).false_alarm
    quiet = tg.detection_delay(None, None, T)
    assert not quiet.false_alarm and not quiet.missed and quiet.delay_days is None
    assert tg.detection_delay(None, 1324.66, T).missed
    late = tg.detection_delay(None, 5000.0, T)                     # onset after the record
    assert not late.missed and late.onset_step is None
    for d in (tg.detection_delay(3, 1324.66, T), quiet, tg.detection_delay(None, 1324.66, T)):
        assert "quantised to one frame = 331.8 d" in tg.format_delay(d)


def test_delay_on_a_partial_record():
    d = tg.detection_delay(4, 1324.66, [T[0], T[4], T[7]], [0, 4, 7])
    assert d.onset_step == 4 and d.delay_frames == 0 and d.frame_days == pytest.approx(331.818, abs=1e-3)
    assert tg.detection_delay(7, 1324.66, [T[0], T[4], T[7]], [0, 4, 7]).delay_frames == 1
