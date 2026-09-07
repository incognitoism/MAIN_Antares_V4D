"""Track fitting on contract section 6 hits files.

Per event, the primary muon's crossings of the three upper planes (0-2) give
the *incoming* line and the three lower planes (3-5) the *outgoing* line, each
via an exact closed-form least-squares straight-line fit parameterised by z
(planes are horizontal, tracks are downward with |dz| > 0):

    x(z) = ax + bx*z,   y(z) = ay + by*z
    b = sum((z - zbar)(x - xbar)) / sum((z - zbar)^2),  a = xbar - b*zbar

Events missing any of the six primary plane crossings are dropped and counted
in the QC dict (contract section 8). Duplicate primary crossings of one plane
(possible in Geant4 output for curlers) keep the earliest-in-time row.

Derived per-event quantities (Stream 1 inputs):
    theta_x, theta_y   projected scattering angles: atan(b_out) - atan(b_in)
    theta_total        3-D space angle between the fitted directions
    dx, dy             lateral displacement between the extrapolated lines at
                       the z = 0 mid-plane: a_out - a_in
    delta_e            ekin(plane 2) - ekin(plane 3) (in - out; NaN -> 0)
    edep_primary_sum   sum of the primary's edep over the six planes
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .. import PLANES_Z_MM, UPPER_PLANE_IDS, LOWER_PLANE_IDS

__all__ = ["load_hits", "fit_tracks"]


def load_hits(path) -> pd.DataFrame:
    """Read a hits CSV(.gz) file (compression inferred from the extension)."""
    return pd.read_csv(Path(path))


def _station_fit(xs: np.ndarray, zs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Closed-form LS fit x(z) = a + b z for fixed plane z's. xs: [n, 3]."""
    zbar = zs.mean()
    dz = zs - zbar
    denom = float((dz * dz).sum())
    b = (xs * dz).sum(axis=1) / denom
    a = xs.mean(axis=1) - b * zbar
    return a, b


def fit_tracks(hits: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Fit incoming/outgoing lines for every event with all six primary crossings.

    Returns ``(events, qc)`` where ``events`` has one row per accepted event
    (columns: event_id, ax_in, bx_in, ay_in, by_in, ax_out, bx_out, ay_out,
    by_out, theta_x, theta_y, theta_total, dx, dy, delta_e, edep_primary_sum)
    and ``qc`` counts {n_events_seen, n_dropped_missing_planes, n_fitted}.
    """
    qc = {"n_events_seen": 0, "n_dropped_missing_planes": 0, "n_fitted": 0}
    empty_cols = [
        "event_id", "ax_in", "bx_in", "ay_in", "by_in",
        "ax_out", "bx_out", "ay_out", "by_out",
        "theta_x", "theta_y", "theta_total", "dx", "dy",
        "delta_e", "edep_primary_sum",
    ]
    prim = hits[hits["is_primary"] == 1]
    if prim.empty:
        return pd.DataFrame(columns=empty_cols), qc
    qc["n_events_seen"] = int(prim["event_id"].nunique())

    prim = prim.sort_values(["event_id", "plane_id", "t_ns"], kind="mergesort")
    prim = prim.drop_duplicates(["event_id", "plane_id"], keep="first")

    def pv(col):
        t = prim.pivot(index="event_id", columns="plane_id", values=col)
        return t.reindex(columns=range(6))

    px_ = pv("x_mm")
    py_ = pv("y_mm")
    pe_ = pv("ekin_MeV")
    pd_ = pv("edep_MeV")

    full = px_.notna().all(axis=1)
    qc["n_dropped_missing_planes"] = int((~full).sum())
    if not bool(full.any()):
        return pd.DataFrame(columns=empty_cols), qc

    ev_ids = px_.index[full].to_numpy()
    xs = px_.loc[full].to_numpy()
    ys = py_.loc[full].to_numpy()
    eks = pe_.loc[full].to_numpy()
    eds = np.nan_to_num(pd_.loc[full].to_numpy(), nan=0.0)

    z_up = np.array([PLANES_Z_MM[i] for i in UPPER_PLANE_IDS])
    z_lo = np.array([PLANES_Z_MM[i] for i in LOWER_PLANE_IDS])
    up = list(UPPER_PLANE_IDS)
    lo = list(LOWER_PLANE_IDS)

    ax_in, bx_in = _station_fit(xs[:, up], z_up)
    ay_in, by_in = _station_fit(ys[:, up], z_up)
    ax_out, bx_out = _station_fit(xs[:, lo], z_lo)
    ay_out, by_out = _station_fit(ys[:, lo], z_lo)

    theta_x = np.arctan(bx_out) - np.arctan(bx_in)
    theta_y = np.arctan(by_out) - np.arctan(by_in)

    d_in = np.stack([bx_in, by_in, np.ones_like(bx_in)], axis=1)
    d_out = np.stack([bx_out, by_out, np.ones_like(bx_out)], axis=1)
    cosang = np.einsum("ij,ij->i", d_in, d_out) / (
        np.linalg.norm(d_in, axis=1) * np.linalg.norm(d_out, axis=1)
    )
    theta_total = np.arccos(np.clip(cosang, -1.0, 1.0))

    delta_e = eks[:, 2] - eks[:, 3]
    delta_e = np.nan_to_num(delta_e, nan=0.0)  # "0 if unavailable" (contract)

    events = pd.DataFrame(
        {
            "event_id": ev_ids,
            "ax_in": ax_in, "bx_in": bx_in, "ay_in": ay_in, "by_in": by_in,
            "ax_out": ax_out, "bx_out": bx_out, "ay_out": ay_out, "by_out": by_out,
            "theta_x": theta_x,
            "theta_y": theta_y,
            "theta_total": theta_total,
            "dx": ax_out - ax_in,
            "dy": ay_out - ay_in,
            "delta_e": delta_e,
            "edep_primary_sum": eds.sum(axis=1),
        }
    )
    qc["n_fitted"] = len(events)
    return events, qc
