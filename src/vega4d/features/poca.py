"""Point of Closest Approach (PoCA) between the incoming and outgoing track lines.

For two lines  L1: p1 + s*d1  and  L2: p2 + t*d2  the closest points satisfy
(classic skew-line formula, e.g. Eberly, "Distance between lines"):

    w0 = p1 - p2
    a = d1.d1, b = d1.d2, c = d2.d2, d = d1.w0, e = d2.w0
    denom = a*c - b^2            (>= 0; == 0 iff parallel)
    s = (b*e - c*d) / denom
    t = (a*e - b*d) / denom

PoCA = midpoint of the two closest points; DOCA = their distance. Directions
need not be normalised.

Degenerate (parallel) case: the closest-point parameters are underdetermined.
Per the Vega-4D convention we take the midpoint of the two lines' points at
the z = 0 plane (the block mid-plane) and set ``parallel=True`` — callers get
a well-defined location and a flag to count/drop in QC.
"""

from __future__ import annotations

import numpy as np

__all__ = ["poca_lines"]


def _point_at_z0(p: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Point on line p + s*d with z = 0 (falls back to p when d_z == 0)."""
    dz = d[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(np.abs(dz) > 1e-300, -p[:, 2] / dz, 0.0)
    return p + s[:, None] * d


def poca_lines(p1, d1, p2, d2, parallel_eps: float = 1e-12):
    """Vectorised PoCA of line pairs.

    Parameters
    ----------
    p1, d1, p2, d2 : array_like [n, 3]
        Points and (not necessarily unit) directions of the incoming (1) and
        outgoing (2) lines.
    parallel_eps : float
        Lines with denom <= parallel_eps * a * c are treated as parallel.

    Returns
    -------
    dict with keys
        ``poca``      [n, 3] PoCA points (parallel pairs: z=0 midpoint),
        ``doca``      [n]    distance of closest approach,
        ``s``, ``t``  [n]    line parameters of the closest points,
        ``parallel``  [n]    bool degeneracy flag.
    """
    p1 = np.atleast_2d(np.asarray(p1, dtype=float))
    d1 = np.atleast_2d(np.asarray(d1, dtype=float))
    p2 = np.atleast_2d(np.asarray(p2, dtype=float))
    d2 = np.atleast_2d(np.asarray(d2, dtype=float))

    w0 = p1 - p2
    a = np.einsum("ij,ij->i", d1, d1)
    b = np.einsum("ij,ij->i", d1, d2)
    c = np.einsum("ij,ij->i", d2, d2)
    d = np.einsum("ij,ij->i", d1, w0)
    e = np.einsum("ij,ij->i", d2, w0)
    denom = a * c - b * b
    parallel = denom <= parallel_eps * a * c

    safe = np.where(parallel, 1.0, denom)
    s = (b * e - c * d) / safe
    t = (a * e - b * d) / safe
    q1 = p1 + s[:, None] * d1
    q2 = p2 + t[:, None] * d2
    poca = 0.5 * (q1 + q2)
    doca = np.linalg.norm(q1 - q2, axis=1)

    if np.any(parallel):
        m1 = _point_at_z0(p1[parallel], d1[parallel])
        m2 = _point_at_z0(p2[parallel], d2[parallel])
        poca[parallel] = 0.5 * (m1 + m2)
        doca[parallel] = np.linalg.norm(m1 - m2, axis=1)
        s[parallel] = np.nan
        t[parallel] = np.nan

    return {"poca": poca, "doca": doca, "s": s, "t": t, "parallel": parallel}
