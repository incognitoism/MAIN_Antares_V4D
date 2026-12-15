"""Films and burn-in standardisation.

A *film* is one structure observed over ``T`` states with ``W`` windows per
state: a per-voxel feature mean ``x[T, W, V...]`` with the event counts
``n[T, W, V...]`` behind each mean (Stream 1 channel 8).

Burn-in (CONTRACTS section 9a): **all windows of state 0** are the structure's
own calibration set. They give the per-voxel baseline and the per-voxel noise
scale; no score is produced for state 0, and no detector may alarm there.

``burn_in_z`` returns, for every later state ``t``, the standardised deviation
of the frame (its windows pooled) from the baseline,

    z[t, v] = sign * (xbar_t - mu0) / sqrt(s2 * (1/N_t + 1/N_0)),

where ``s2`` is the per-event variance of the voxel. It is estimated from the
window-to-window scatter of the burn-in (W - 1 degrees of freedom), shrunk
towards the median over voxels because 7 degrees of freedom alone give heavy
tails; or it is supplied. The score is *not* assumed normal by the guarantee
layer: the conformal calibration is distribution-free. The Bonferroni
baselines do assume it, which is part of what the comparison measures.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..timegrid import BURN_IN_STEP

__all__ = ["Film", "burn_in_z", "film_from_h5", "frame_correlation"]


@dataclass
class Film:
    """x, n: [T, W, *voxels]; step_index: [T] (state numbers, 0 = burn-in)."""
    x: np.ndarray
    n: np.ndarray
    step_index: np.ndarray
    t_days: np.ndarray | None = None
    trajectory_id: str = ""
    kind: str = ""

    def __post_init__(self) -> None:
        self.x = np.asarray(self.x, dtype=np.float64)
        self.n = np.asarray(self.n, dtype=np.float64)
        self.step_index = np.asarray(self.step_index, dtype=int)
        if self.x.shape != self.n.shape or self.x.ndim < 3:
            raise ValueError("x and n must have the same shape [T, W, voxels...]")
        if len(self.step_index) != self.x.shape[0]:
            raise ValueError("step_index must have one entry per state")
        if np.any(np.diff(self.step_index) <= 0):
            raise ValueError("states must be in increasing time order")

    @property
    def has_burn_in(self) -> bool:
        return bool(len(self.step_index)) and int(self.step_index[0]) == BURN_IN_STEP


def film_from_h5(path: str | Path, channel: int = 2, stream: int = 1) -> Film:
    """One feature channel of a layout-2 trajectory file as a film
    (default: Stream 1 channel 2, the mean total scattering angle)."""
    import h5py

    with h5py.File(path, "r") as h5:
        s1 = h5["features_s1"]
        x = (h5["features_s2"][:, :, channel] if stream == 2 else s1[:, :, channel])
        n = s1[:, :, 8]
        step = h5["state/step_index"][()] if "state/step_index" in h5 else np.arange(x.shape[0])
        t_days = h5["state/t_days"][()] if "state/t_days" in h5 else None
        return Film(x=x, n=n, step_index=step, t_days=t_days,
                    trajectory_id=str(h5.attrs.get("trajectory_id", "")),
                    kind=str(h5.attrs.get("degradation_kind", "")))


def _pool(x: np.ndarray, n: np.ndarray, axis: int):
    tot = n.sum(axis=axis)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = np.where(tot > 0, (x * n).sum(axis=axis) / np.where(tot > 0, tot, 1.0), 0.0)
    return mean, tot


def burn_in_z(film: Film, sign: int = 0, var: np.ndarray | None = None,
              shrink_dof: float = 8.0, min_count: float = 2.0):
    """Standardised frame-minus-burn-in scores.

    sign: +1 (increase is a change), -1 (decrease), 0 (two-sided, |z|).
    var:  per-event variance per voxel (shape of one voxel grid); None = from
          the burn-in windows, shrunk with ``shrink_dof`` prior degrees of
          freedom towards the median over voxels (0 = no shrinkage).

    Returns ``(z [T-1, *voxels], steps [T-1], info)``. Voxels with fewer than
    ``min_count`` events in the burn-in or in the frame score 0 (never alarm).
    """
    if not film.has_burn_in:
        raise ValueError("the film does not start at state 0: no burn-in, no score "
                         "(CONTRACTS section 9a)")
    if film.x.shape[0] < 2:
        raise ValueError("a film needs the burn-in state and at least one later state")
    x0, n0 = film.x[0], film.n[0]
    mu0, big_n0 = _pool(x0, n0, axis=0)
    w = x0.shape[0]
    if var is None:
        if w < 2:
            raise ValueError("the burn-in has one window: supply `var`, the per-event variance")
        # each window mean has variance s2 / n_w: n_w (x_w - mu0)^2 estimates s2
        dev = n0 * (x0 - mu0) ** 2
        used = (n0 > 0).sum(axis=0)
        dof = np.maximum(used - 1, 0).astype(np.float64)
        s2 = np.where(dof > 0, dev.sum(axis=0) / np.where(dof > 0, dof, 1.0), np.nan)
        ok = np.isfinite(s2) & (s2 > 0)
        prior = float(np.median(s2[ok])) if ok.any() else 1.0
        if shrink_dof > 0:
            s2 = (np.where(ok, s2 * dof, 0.0) + shrink_dof * prior) / (np.where(ok, dof, 0.0) + shrink_dof)
        else:
            s2 = np.where(ok, s2, prior)
    else:
        s2 = np.broadcast_to(np.asarray(var, dtype=np.float64), mu0.shape)
        prior = float(np.median(s2))
    xt, nt = _pool(film.x[1:], film.n[1:], axis=1)            # [T-1, voxels]
    valid = (big_n0 >= min_count)[None] & (nt >= min_count)
    with np.errstate(divide="ignore", invalid="ignore"):
        se = np.sqrt(s2[None] * (1.0 / np.where(nt > 0, nt, 1.0) + 1.0 / np.where(big_n0 > 0, big_n0, 1.0)[None]))
        z = np.where(valid & (se > 0), (xt - mu0[None]) / np.where(se > 0, se, 1.0), 0.0)
    if sign == 0:
        z = np.abs(z)
    elif sign in (1, -1):
        z = sign * z
    else:
        raise ValueError("sign must be +1, -1 or 0")
    info = {"mu0": mu0, "s2": s2, "n0": big_n0, "nt": nt, "prior_variance": prior,
            "burn_in_windows": int(w), "sign": int(sign)}
    return z, film.step_index[1:].copy(), info


def frame_correlation(n0: np.ndarray, nt: np.ndarray) -> np.ndarray:
    """Null correlation between the scores of two frames that share a burn-in:
    rho = (1/N_0) / (1/N_t + 1/N_0); 1/2 at equal exposure, 1/(1+W0/Wt) in general."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where((n0 > 0) & (nt > 0), nt / (nt + n0), 0.0)
