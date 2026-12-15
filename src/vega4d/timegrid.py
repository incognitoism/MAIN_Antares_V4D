"""The time grid of a trajectory, the burn-in set and detection delay
(prompt A step 6; CONTRACTS section 9a).

Decision of 2026-12-15: the grid stays at 12 states over 3,650 days, one
state every 331.8 days. Two consequences are fixed here so that every
consumer says the same thing:

* **Burn-in** is all windows of state 0. It is the per-structure calibration
  set: the only data of a structure that is known to predate any change.
  Nothing later than state 0 may be used to calibrate that structure.
* **Detection delay** is counted in days from the kinetics onset
  (``t_onset_days``) to the time of the first alarming state. An alarm can
  only be raised at a state, so the delay is quantised to one frame
  (331.8 days): it can never be shorter than the gap between the onset and
  the next state, and two detectors differ by whole frames. Every printed
  delay carries that statement; use :func:`format_delay`.

Days here are days of *structure time* (the ageing clock, ``state/t_days``),
not days of muon exposure (``window/livetime_days``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

BURN_IN_STEP = 0


def frame_interval_days(t_days: Sequence[float]) -> float:
    """Spacing of the full grid from the times of the states present.

    For a full trajectory this is the common difference (331.8 d for the
    campaign); a file holding a subset of states must pass ``step_index`` to
    :func:`grid_interval_days` instead."""
    t = np.asarray(t_days, dtype=float)
    if t.size < 2:
        raise ValueError("need at least two states to measure the frame interval")
    d = np.diff(t)
    if not np.allclose(d, d[0], rtol=1e-6, atol=1e-6):
        raise ValueError("states are not equally spaced; use grid_interval_days")
    return float(d[0])


def grid_interval_days(t_days: Sequence[float], step_index: Sequence[int]) -> float:
    """Frame interval of the underlying grid when only some states are present."""
    t = np.asarray(t_days, dtype=float)
    k = np.asarray(step_index, dtype=float)
    if t.size < 2 or np.ptp(k) == 0:
        raise ValueError("need two states with different step_index")
    return float((t[-1] - t[0]) / (k[-1] - k[0]))


def burn_in_index(step_index: Sequence[int]) -> int:
    """Position of state 0 among the states of a file; raises if it is absent
    (a file without state 0 has no burn-in and cannot be calibrated alone)."""
    k = [int(v) for v in step_index]
    if BURN_IN_STEP not in k:
        raise ValueError("state 0 is not in this file: no burn-in windows")
    return k.index(BURN_IN_STEP)


def burn_in_windows(features: np.ndarray, step_index: Sequence[int]) -> np.ndarray:
    """All windows of state 0: ``features[burn_in_index]``, shape [W, ...]."""
    return np.asarray(features)[burn_in_index(step_index)]


@dataclass(frozen=True)
class Delay:
    """Detection delay of one alarm against the kinetics onset."""

    delay_days: float | None      #: t(alarm state) - t_onset; None if no valid alarm
    delay_frames: int | None      #: alarm step - first step after onset (0 = earliest possible)
    min_delay_days: float | None  #: t(first step after onset) - t_onset: the floor set by the grid
    frame_days: float             #: the quantum
    alarm_step: int | None
    onset_step: int | None
    false_alarm: bool             #: alarm on a structure with no onset, or before the onset
    missed: bool                  #: onset within the record but no alarm


def detection_delay(alarm_step: int | None, t_onset_days: float | None,
                    t_days: Sequence[float], step_index: Sequence[int] | None = None) -> Delay:
    """Delay of an alarm raised at state ``alarm_step`` (a step index of the
    full grid; ``None`` = no alarm) for a change with kinetics onset
    ``t_onset_days`` (``None``/NaN = the structure never changes)."""
    t = np.asarray(t_days, dtype=float)
    k = np.arange(t.size) if step_index is None else np.asarray(step_index, dtype=int)
    frame = grid_interval_days(t, k)
    no_onset = t_onset_days is None or (isinstance(t_onset_days, float) and math.isnan(t_onset_days))
    if no_onset:
        return Delay(None, None, None, frame, alarm_step, None,
                     false_alarm=alarm_step is not None, missed=False)
    after = k[t > float(t_onset_days)]
    onset_step = int(after[0]) if after.size else None
    min_delay = float(t[k == onset_step][0] - t_onset_days) if onset_step is not None else None
    if alarm_step is None:
        return Delay(None, None, min_delay, frame, None, onset_step, False,
                     missed=onset_step is not None)
    if alarm_step not in k:
        raise ValueError(f"alarm_step {alarm_step} is not a state of this record")
    t_alarm = float(t[k == alarm_step][0])
    if onset_step is None or alarm_step < onset_step:
        return Delay(None, None, min_delay, frame, alarm_step, onset_step, True, False)
    frames = int(np.searchsorted(k, alarm_step) - np.searchsorted(k, onset_step))
    return Delay(t_alarm - float(t_onset_days), frames, min_delay, frame, alarm_step,
                 onset_step, False, False)


def format_delay(d: Delay) -> str:
    """The one way a detection delay is printed: always with its quantum."""
    q = f"quantised to one frame = {d.frame_days:.1f} d"
    if d.false_alarm:
        return f"false alarm at state {d.alarm_step} ({q})"
    if d.missed:
        return f"not detected (onset before state {d.onset_step}; {q})"
    if d.delay_days is None:
        return f"no alarm, no change ({q})"
    return (f"{d.delay_days:.0f} d after onset, alarm at state {d.alarm_step} "
            f"({d.delay_frames} frame(s) after the first possible state; {q}; "
            f"grid floor {d.min_delay_days:.0f} d)")
