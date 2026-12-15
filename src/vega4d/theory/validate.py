"""Monte-Carlo validation of the detectability bound against the fast engine.

Two closure questions:

1. **Efficiency**: does the simple moment estimator of the column-average
   lambda reach the CRLB?  Reported as kappa = sigma_emp / sigma_CRLB
   (1.0 = saturates the bound; >1 = information lost).
2. **Calibration**: for an injected degradation (100 mm honeycomb slab), does
   the empirical two-sample z-score match the bound's prediction?

Runs the fast engine in ``mono4gev_vertical`` mode (bound assumes known p;
the spectrum-mode information loss is a separate, larger kappa — measure by
passing generator='gaisser_plane').

Estimator: per event, with directions recorded at plane 2 (in) and plane 3
(out), theta_x/theta_y are the projected angle differences::

    lambda_hat = mean_events[(theta_x^2 + theta_y^2)] / (2 k_eff^2 B^2 H)

with k_eff from the mid-block momentum and B the Highland bracket, solved by
3-step fixed point (B depends on lambda). Per-event spread of the same
statistic gives sigma_emp without replica runs.
"""
from __future__ import annotations

import math

import numpy as np

from .. import BLOCK_HALF_MM
from ..fastsim.transport import transport_primaries
from ..physics import highland
from ..physics.materials import MATERIALS
from .bound import lam, crlb_sigma_lambda

MU_MASS = 105.6583745  # MeV
H_MM = 2.0 * BLOCK_HALF_MM


def _material_fn_uniform(name: str):
    def fn(x, y, z):
        return name
    return fn


def _material_fn_slab(base: str, slab: str, z0: float, z1: float):
    def fn(x, y, z):
        return slab if z0 <= z <= z1 else base
    return fn


def _angles(hits):
    """Per-event projected in/out angles and mid-block momentum, from recorded
    directions at planes 2 (above block) and 3 (below block)."""
    prim = hits[hits.is_primary == 1]
    p2 = prim[prim.plane_id == 2].set_index("event_id")
    p3 = prim[prim.plane_id == 3].set_index("event_id")
    ev = p2.index.intersection(p3.index)
    p2, p3 = p2.loc[ev], p3.loc[ev]

    def proj(df):
        return (np.arctan2(df.px_MeV, -df.pz_MeV).to_numpy(),
                np.arctan2(df.py_MeV, -df.pz_MeV).to_numpy())

    ax_i, ay_i = proj(p2)
    ax_o, ay_o = proj(p3)
    tx, ty = ax_o - ax_i, ay_o - ay_i
    ek = 0.5 * (p2.ekin_MeV.to_numpy() + p3.ekin_MeV.to_numpy())  # mid-block
    p = np.sqrt(ek**2 + 2.0 * MU_MASS * ek)
    beta = p / np.sqrt(p**2 + MU_MASS**2)
    return tx, ty, p, beta


def estimate_lambda_column(hits) -> tuple[float, float, int]:
    """(lambda_hat, sigma_emp, n_events) for a uniform column of height H_MM."""
    tx, ty, p, beta = _angles(hits)
    n = len(tx)
    if n < 10:
        raise ValueError("too few 6-plane events")
    k = 13.6 / (beta * p)  # 1/rad-ish prefactor: theta = k sqrt(x/X0) B
    lam_hat = lam("CONCRETE")  # fixed-point init
    for _ in range(3):
        xr = np.clip(lam_hat * H_MM, 1e-4, None)
        B = 1.0 + 0.038 * np.log(xr)
        per_ev = (tx**2 + ty**2) / (2.0 * (k * B) ** 2 * H_MM)  # per-event lambda est.
        lam_hat = float(per_ev.mean())
    sigma_emp = float(per_ev.std(ddof=1) / math.sqrt(n))
    return lam_hat, sigma_emp, n


def closure_experiment(
    n_muons: int = 40000,
    seed: int = 7,
    generator: str = "mono4gev_vertical",
    slab_material: str = "CONCRETE_HONEY",
    slab_half_mm: float = 50.0,
) -> dict:
    """Run baseline / null / degraded epochs; compare to the bound.

    Returns a dict with lambda estimates, kappa (efficiency vs CRLB),
    empirical and predicted z-scores, and the null z (should be ~N(0,1))."""
    kw = dict(generator=generator, with_secondaries=False)
    base_fn = _material_fn_uniform("CONCRETE")
    deg_fn = _material_fn_slab("CONCRETE", slab_material, -slab_half_mm, slab_half_mm)

    h0, _ = transport_primaries(np.random.default_rng([seed, 0]), n_muons, base_fn, **kw)
    h1, _ = transport_primaries(np.random.default_rng([seed, 1]), n_muons, base_fn, **kw)
    h2, _ = transport_primaries(np.random.default_rng([seed, 2]), n_muons, deg_fn, **kw)

    l0, s0, n0 = estimate_lambda_column(h0)
    l1, s1, n1 = estimate_lambda_column(h1)
    l2, s2, n2 = estimate_lambda_column(h2)

    lam_c = lam("CONCRETE")
    Lambda = lam_c * H_MM
    n_eff = min(n0, n1, n2)
    crlb = crlb_sigma_lambda(n_eff, H_MM, Lambda)
    kappa = s0 / crlb

    # truth of the injected change (column-average lambda)
    d_true = (lam(slab_material) - lam_c) * (2.0 * slab_half_mm) / H_MM
    z_null = (l1 - l0) / math.hypot(s0, s1)
    z_emp = (l2 - l0) / math.hypot(s0, s2)
    z_pred_crlb = abs(d_true) / (math.sqrt(2.0) * crlb)
    z_pred_emp = abs(d_true) / math.hypot(s0, s2)

    return {
        "n_events": (n0, n1, n2),
        "lambda_true_concrete": lam_c,
        "lambda_hat_baseline": l0,
        "bias_frac": l0 / lam_c - 1.0,
        "sigma_emp": s0,
        "sigma_crlb": crlb,
        "kappa": kappa,
        "delta_lambda_true": d_true,
        "delta_lambda_hat": l2 - l0,
        "z_null": z_null,
        "z_emp": z_emp,
        "z_pred_crlb": z_pred_crlb,
        "z_pred_emp": z_pred_emp,
        "generator": generator,
    }


def main() -> None:  # pragma: no cover
    import json

    out = closure_experiment()
    print(json.dumps({k: (v if not isinstance(v, tuple) else list(v))
                      for k, v in out.items()}, indent=2))


if __name__ == "__main__":  # pragma: no cover
    main()
