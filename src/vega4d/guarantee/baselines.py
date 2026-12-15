"""Classical baselines on the burn-in-standardised scores (prompt B (c)).

All three take ``z [H, *voxels]`` from ``scores.burn_in_z`` (one-sided or
|z|) and never look at state 0.

1. ``frame_pair_ztest``: frame t against the burn-in, per voxel, Bonferroni
   over voxels and frames.
2. ``cusum_test`` and ``glr_test``: per-voxel sequential statistics with a
   Bonferroni split over voxels. Their thresholds come from a union bound over
   the segments (tau..t], using the exact normal law of each segment sum:
   frames that share a burn-in are equicorrelated with rho = N_t / (N_t + N_0)
   (1/2 at equal exposure), so a segment of length L has variance
   L (1 - rho) + L^2 rho, not L. Conservative, never optimistic.
3. ``scan_score``: a spatial scan (cubes of 1..k voxels, standardised box
   sums). It is a *score*; it gets its threshold from
   ``conformal.ConformalHorizon`` exactly as the guarantee layer's own score
   does, so the comparison is not Bonferroni's penalty against none.

The Bonferroni thresholds assume the scores are standard normal under the
null. The conformal ones do not.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage, optimize, stats

from ..theory.bound import z_alpha

__all__ = ["BonferroniResult", "frame_pair_ztest", "cusum_statistic", "cusum_threshold",
           "cusum_test", "glr_statistic", "glr_threshold", "glr_test", "scan_score"]


@dataclass
class BonferroniResult:
    alarm: bool
    index: int | None              # first post-burn-in state with an alarm
    step: int | None
    threshold: float
    statistic: float               # max over voxels at the alarm (or over the film)
    voxels: np.ndarray             # boolean map of voxels over threshold at the alarm state
    n_tests: int


def _result(stat: np.ndarray, thr: float, steps, n_tests: int) -> BonferroniResult:
    flat = stat.reshape(stat.shape[0], -1)
    over = np.flatnonzero((flat > thr).any(axis=1))
    if not len(over):
        return BonferroniResult(False, None, None, thr, float(flat.max()),
                                np.zeros(stat.shape[1:], dtype=bool), n_tests)
    i = int(over[0])
    return BonferroniResult(True, i, int(steps[i]) if steps is not None else None, thr,
                            float(flat[i].max()), stat[i] > thr, n_tests)


def _sided(sided: str) -> int:
    if sided not in ("one", "two"):
        raise ValueError("sided must be 'one' or 'two'")
    return 1 if sided == "one" else 2


def frame_pair_ztest(z: np.ndarray, alpha: float = 0.05, sided: str = "one",
                     steps=None) -> BonferroniResult:
    """Alarm when any voxel of any frame exceeds the Bonferroni z over
    voxels x frames. ``sided='two'`` expects |z| scores."""
    z = np.asarray(z, dtype=np.float64)
    m = int(np.prod(z.shape))
    return _result(z, z_alpha(alpha, m, sided), steps, m)


# ----------------------------------------------------------------------------- CUSUM

def _segment_sd(length, rho: float):
    length = np.asarray(length, dtype=np.float64)
    return np.sqrt(length * (1.0 - rho) + length ** 2 * rho)


def cusum_statistic(z: np.ndarray, k: float = 0.5) -> np.ndarray:
    """C_t = max(0, C_{t-1} + z_t - k), C_0 = 0, per voxel."""
    z = np.asarray(z, dtype=np.float64)
    c = np.zeros_like(z)
    prev = np.zeros(z.shape[1:])
    for t in range(z.shape[0]):
        prev = np.maximum(0.0, prev + z[t] - k)
        c[t] = prev
    return c


def cusum_crossing_bound(h: float, horizon: int, k: float, rho: float) -> float:
    """Upper bound on P(max_t C_t > h) for one voxel under the null:
    C_t > h iff some segment sum of (z - k) exceeds h."""
    lengths = np.arange(1, horizon + 1)
    count = horizon - lengths + 1
    return float((count * stats.norm.sf((h + k * lengths) / _segment_sd(lengths, rho))).sum())


def cusum_threshold(alpha: float, n_voxels: int, horizon: int, k: float = 0.5,
                    rho: float = 0.5, sided: str = "one") -> float:
    target = alpha / (n_voxels * _sided(sided))
    f = lambda h: cusum_crossing_bound(h, horizon, k, rho) - target  # noqa: E731
    return float(optimize.brentq(f, 0.0, 60.0 * math.sqrt(horizon))) if f(0.0) > 0 else 0.0


def cusum_test(z: np.ndarray, alpha: float = 0.05, k: float = 0.5, rho: float = 0.5,
               sided: str = "one", steps=None) -> BonferroniResult:
    """Per-voxel CUSUM, Bonferroni over voxels. For ``sided='two'`` pass signed
    z: the upper and lower CUSUMs are both run and alpha is halved."""
    z = np.asarray(z, dtype=np.float64)
    nvox = int(np.prod(z.shape[1:]))
    thr = cusum_threshold(alpha, nvox, z.shape[0], k, rho, sided)
    stat = cusum_statistic(z, k)
    if sided == "two":
        stat = np.maximum(stat, cusum_statistic(-z, k))
    return _result(stat, thr, steps, nvox * _sided(sided))


# ----------------------------------------------------------------------------- GLR

def glr_statistic(z: np.ndarray, rho: float = 0.5, sided: str = "one") -> np.ndarray:
    """G_t = max over change points tau <= t of the standardised segment sum
    sum_{s=tau..t} z_s / sd(L): the generalised likelihood ratio for a step of
    unknown size and onset, in z units."""
    z = np.asarray(z, dtype=np.float64)
    cs = np.concatenate([np.zeros((1,) + z.shape[1:]), np.cumsum(z, axis=0)], axis=0)
    g = np.full(z.shape, -np.inf)
    for t in range(1, z.shape[0] + 1):
        for tau in range(1, t + 1):
            seg = (cs[t] - cs[tau - 1]) / float(_segment_sd(t - tau + 1, rho))
            if sided == "two":
                seg = np.abs(seg)
            g[t - 1] = np.maximum(g[t - 1], seg)
    return g


def glr_threshold(alpha: float, n_voxels: int, horizon: int, sided: str = "one") -> float:
    """Bonferroni over voxels and over the H (H + 1) / 2 segments; each
    standardised segment sum is exactly N(0, 1) under the null."""
    return z_alpha(alpha, n_voxels * horizon * (horizon + 1) // 2, sided)


def glr_test(z: np.ndarray, alpha: float = 0.05, rho: float = 0.5, sided: str = "one",
             steps=None) -> BonferroniResult:
    z = np.asarray(z, dtype=np.float64)
    nvox = int(np.prod(z.shape[1:]))
    h = z.shape[0]
    return _result(glr_statistic(z, rho, sided), glr_threshold(alpha, nvox, h, sided), steps,
                   nvox * h * (h + 1) // 2)


# ----------------------------------------------------------------------------- scan

def scan_score(z: np.ndarray, sizes=(1, 2, 3)) -> np.ndarray:
    """Spatial scan: max over cube sides s in ``sizes`` of the standardised
    cube sum, sum_{cube} z / s^(3/2), stored at the cube's low-corner voxel
    (cube = [i, i+s) on each axis; cubes that leave the grid are skipped).

    Input [H, nx, ny, nz], signed or one-sided z (for a two-sided scan take
    the maximum of scan(z) and scan(-z)). The output has the input's shape, so
    it goes through ``structure_path`` and ``ConformalHorizon`` like any score."""
    z = np.asarray(z, dtype=np.float64)
    if z.ndim != 4:
        raise ValueError("scan_score needs [states, nx, ny, nz]")
    out = np.full(z.shape, -np.inf)
    for s in sizes:
        if s == 1:
            box = z
        else:
            o = -(s // 2)
            box = ndimage.uniform_filter(z, size=(1, s, s, s), mode="constant", cval=0.0,
                                         origin=(0, o, o, o)) * s ** 1.5
            box[:, z.shape[1] - s + 1:, :, :] = -np.inf
            box[:, :, z.shape[2] - s + 1:, :] = -np.inf
            box[:, :, :, z.shape[3] - s + 1:] = -np.inf
        out = np.maximum(out, box)
    return out
