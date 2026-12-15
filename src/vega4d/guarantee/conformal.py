"""Structure-level guarantees.

The unit of calibration is the **structure**, not the voxel. A detector gives
a per-voxel score for every post-burn-in state; the score is made monotone in
time (running maximum: damage does not heal) and reduced to one number per
state, the maximum over voxels. Calibration structures are structures known
not to change (healthy, static honeycomb), scored the same way against their
own state-0 burn-in.

Fixed horizon (``ConformalHorizon``). With n calibration structures and
horizon H, the threshold is the k-th smallest of their horizon maxima,
k = ceil((n + 1)(1 - alpha)); infinite if k > n. If the test structure is
stable and exchangeable with the calibration structures,

    P(any alarm in the H states) <= alpha,

exactly floor(alpha (n + 1)) / (n + 1) for continuous scores. The probability
is over the test structure AND the draw of the calibration structures; with
``delta`` the threshold is raised so that the level holds for the calibration
set in hand with probability 1 - delta (see ``conformal_rank``). No assumption
on the score's distribution, on dependence between voxels or between states.
No Bonferroni over 8,000 voxels: the multiplicity is in the statistic.

Anytime (``ConformalEProcess``). For every state t a conformal e-value

    E_t = (n + 1) g(R_t) / (sum_i g(R_t^i) + g(R_t)),      E[E_t] = 1 under the null,

from the per-state structure statistic R_t (max over voxels of the score at
that state, not the running maximum) and any non-negative increasing g. The
process M_t = sum_{s<=t} w_s E_s with weights summing to at most 1 is
non-decreasing with E[sup_t M_t] <= 1 under ANY dependence between states, so

    P(M_t >= 1/alpha for some t) <= alpha        (Markov),

with no horizon fixed in advance. Weights: w_t = 6 / (pi^2 t^2) (open-ended)
or 1/H (known horizon, more power). Past the calibration horizon the
calibration values of state ((t - 1) mod H) + 1 are reused; that step, and
only that step, assumes the null statistic is stationary in t.

The e-value map e_t[v] uses the voxel's own score in the numerator and the
calibration structures' maxima in the denominator. Since the voxel score is
at most the structure maximum, e_t[v] <= E_t: a voxel whose accumulated
e-value crosses 1/alpha implies the structure alarm, so the map localises
without a second multiplicity correction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

__all__ = ["Alarm", "structure_path", "conformal_quantile", "conformal_rank", "ConformalHorizon",
           "ConformalEProcess", "exp_g"]


@dataclass
class Alarm:
    alarm: bool
    index: int | None          # position among the post-burn-in states (0 = first scored state)
    step: int | None           # state number (step_index), never the burn-in state
    statistic: float           # the statistic at the alarm, or its final value
    threshold: float
    voxel: tuple | None = None # argmax voxel at the alarm (localisation)


def structure_path(score: np.ndarray, monotone: bool = True) -> np.ndarray:
    """score [H, *voxels] (post-burn-in states only) -> structure statistic [H]:
    the maximum over voxels of the (running-maximum) score."""
    s = np.asarray(score, dtype=np.float64)
    if s.ndim < 2:
        raise ValueError("score must be [states, voxels...]")
    if np.isnan(s).any():
        raise ValueError("score contains NaN")
    path = s.reshape(s.shape[0], -1).max(axis=1)
    return np.maximum.accumulate(path) if monotone else path


def conformal_rank(n: int, alpha: float, delta: float | None = None) -> int:
    """Rank k of the calibration value used as threshold (k > n: no finite threshold).

    delta None: k = ceil((n+1)(1-alpha)). The guarantee is then *marginal*:
    P(false alarm) <= alpha averaged over the draw of the calibration
    structures. For one given calibration set the false-alarm probability is
    Beta(n+1-k, k) distributed: mean about alpha, sd about
    sqrt(alpha (1-alpha) / (n+1)) (0.022 for n = 100).

    delta in (0, 1): the smallest k for which, with probability at least
    1 - delta over the calibration draw, the false-alarm probability of the
    resulting threshold is at most alpha (training-conditional validity)."""
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    k = math.ceil((n + 1) * (1.0 - alpha) - 1e-12)
    if delta is None:
        return k
    from scipy import stats

    # coverage of the k-th order statistic ~ Beta(k, n+1-k); need P(coverage < 1-alpha) <= delta
    while k <= n and stats.beta.cdf(1.0 - alpha, k, n + 1 - k) > delta:
        k += 1
    return k


def conformal_quantile(values, alpha: float, delta: float | None = None) -> float:
    """Finite-sample conformal quantile: the ``conformal_rank``-th smallest of the
    n calibration values; +inf when n is too small for the level (n < 1/alpha - 1)."""
    v = np.sort(np.asarray(values, dtype=np.float64))
    n = len(v)
    k = conformal_rank(n, alpha, delta)
    return float(v[k - 1]) if 1 <= k <= n else math.inf


def _as_paths(cal, horizon: int | None) -> np.ndarray:
    paths = [np.asarray(p, dtype=np.float64) for p in cal]
    if not paths:
        raise ValueError("no calibration structures")
    h = min(len(p) for p in paths) if horizon is None else int(horizon)
    if any(len(p) < h for p in paths):
        raise ValueError("a calibration structure is shorter than the horizon")
    return np.stack([p[:h] for p in paths])


class ConformalHorizon:
    """Fixed-horizon structure-level test (see module docstring)."""

    def __init__(self, alpha: float = 0.05, delta: float | None = None) -> None:
        self.alpha = float(alpha)
        self.delta = delta
        self.threshold = math.inf
        self.horizon = 0
        self.n = 0
        self.cal_max = np.zeros(0)

    def fit(self, cal_paths, horizon: int | None = None) -> "ConformalHorizon":
        """cal_paths: one structure path per stable structure (``structure_path``)."""
        p = _as_paths(cal_paths, horizon)
        self.n, self.horizon = p.shape
        self.cal_max = p.max(axis=1)
        self.threshold = conformal_quantile(self.cal_max, self.alpha, self.delta)
        return self

    @property
    def guaranteed_level(self) -> float:
        """The false-alarm probability attained for continuous scores, averaged
        over the calibration draw: (n + 1 - k) / (n + 1) for threshold rank k."""
        k = conformal_rank(self.n, self.alpha, self.delta)
        return max(0, self.n + 1 - k) / (self.n + 1)

    def p_value(self, path) -> float:
        """Conformal p-value of the structure's horizon maximum."""
        s = float(np.max(np.asarray(path, dtype=np.float64)[: self.horizon]))
        return (1.0 + float((self.cal_max >= s).sum())) / (self.n + 1.0)

    def test(self, path, steps=None, score: np.ndarray | None = None) -> Alarm:
        path = np.asarray(path, dtype=np.float64)
        if len(path) > self.horizon:
            raise ValueError(f"the structure has {len(path)} scored states but the calibration "
                             f"horizon is {self.horizon}: the guarantee does not cover it")
        over = np.flatnonzero(path > self.threshold)
        if not len(over):
            return Alarm(False, None, None, float(path.max()) if len(path) else -math.inf,
                         self.threshold)
        i = int(over[0])
        voxel = None
        if score is not None:
            run = np.maximum.accumulate(np.asarray(score, dtype=np.float64)[: i + 1], axis=0)[i]
            voxel = tuple(int(a) for a in np.unravel_index(int(np.argmax(run)), run.shape))
        return Alarm(True, i, int(steps[i]) if steps is not None else None, float(path[i]),
                     self.threshold, voxel)


def exp_g(lam: float = 1.0):
    """g(r) = exp(lam * r): increasing and positive; lam sets how sharply the
    e-value rewards a large statistic. Fixed before the data are seen."""
    def g(r):
        return np.exp(np.minimum(lam * np.asarray(r, dtype=np.float64), 700.0))
    return g


class ConformalEProcess:
    """Anytime-valid structure-level test (see module docstring)."""

    def __init__(self, alpha: float = 0.05, g=None, weights: str = "open") -> None:
        self.alpha = float(alpha)
        self.g = g if g is not None else exp_g(1.0)
        if weights not in ("open", "horizon"):
            raise ValueError("weights must be 'open' or 'horizon'")
        self.weights = weights
        self.cal = np.zeros((0, 0))

    def fit(self, cal_steps, horizon: int | None = None) -> "ConformalEProcess":
        """cal_steps: per-state (NOT running-maximum) structure statistics of the
        stable structures, ``structure_path(score, monotone=False)``."""
        self.cal = _as_paths(cal_steps, horizon)
        self.n, self.horizon = self.cal.shape
        self._gsum = self.g(self.cal).sum(axis=0)             # [H]
        return self

    def weight(self, t: int) -> float:
        """Weight of the t-th scored state (t = 1, 2, ...)."""
        if self.weights == "horizon":
            return 1.0 / self.horizon if t <= self.horizon else 0.0
        return 6.0 / (math.pi ** 2 * t ** 2)

    def e_values(self, steps_stat) -> np.ndarray:
        r = np.asarray(steps_stat, dtype=np.float64)
        col = np.arange(len(r)) % self.horizon
        gr = self.g(r)
        return (self.n + 1.0) * gr / (self._gsum[col] + gr)

    def process(self, steps_stat) -> np.ndarray:
        e = self.e_values(steps_stat)
        w = np.array([self.weight(t) for t in range(1, len(e) + 1)])
        return np.cumsum(w * e)

    def e_map(self, score: np.ndarray) -> np.ndarray:
        """Accumulated per-voxel e-values [H, *voxels]; each is at most the
        structure process at the same state."""
        s = np.asarray(score, dtype=np.float64)
        col = np.arange(s.shape[0]) % self.horizon
        shape = (-1,) + (1,) * (s.ndim - 1)
        gs = self.g(s)
        e = (self.n + 1.0) * gs / (self._gsum[col].reshape(shape) + gs)
        w = np.array([self.weight(t) for t in range(1, s.shape[0] + 1)]).reshape(shape)
        return np.cumsum(w * e, axis=0)

    def test(self, steps_stat, steps=None, score: np.ndarray | None = None) -> Alarm:
        if self.weights == "horizon" and len(steps_stat) > self.horizon:
            raise ValueError("weights='horizon' cover the calibration horizon only; "
                             "use weights='open' for a longer film")
        m = self.process(steps_stat)
        thr = 1.0 / self.alpha
        over = np.flatnonzero(m >= thr)
        if not len(over):
            return Alarm(False, None, None, float(m[-1]) if len(m) else 0.0, thr)
        i = int(over[0])
        voxel = None
        if score is not None:
            em = self.e_map(np.asarray(score)[: i + 1])[i]
            voxel = tuple(int(a) for a in np.unravel_index(int(np.argmax(em)), em.shape))
        return Alarm(True, i, int(steps[i]) if steps is not None else None, float(m[i]), thr, voxel)
