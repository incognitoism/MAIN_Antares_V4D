"""APPROXIMATE parameterized secondary-particle ("shower") model for the fast engine.

.. warning::
   This module is a PIPELINE-DEVELOPMENT APPROXIMATION, **not** a
   physics-faithful shower simulation. It exists so that the Stream-2
   (shower/secondary) feature tensors, file formats and dataloaders can be
   developed and unit-tested end-to-end at fastsim speed. Physics-faithful
   secondaries come from the Geant4 engine (sim/). Do not use fastsim
   Stream-2 outputs for physics conclusions.

Model, exactly as implemented (all knobs in :data:`DEFAULTS`):

1. **Yield.** Per transport substep of length ``ds`` inside a non-air material
   with radiation length ``X0`` and effective atomic number ``Zeff``, the
   number of secondaries is Poisson with mean

       lambda = k * (ds/X0) * max(1 + 0.2*ln(E_GeV), 0) * (Zeff/11)^alpha

   with ``k = 0.02`` and ``alpha = 1.0``. The (Zeff/11)^alpha factor biases
   production upward in high-Z material (steel/rust vs concrete) — it encodes
   the Z-dependence of radiative/photonuclear secondary production that
   motivates the shower feature stream. The energy factor is clipped at zero
   (no production below E ~ 7 MeV).
2. **Species.** pdg sampled from {22 (gamma): 0.6, 11 (e-): 0.3, -11 (e+): 0.1}.
3. **Energy.** Exponential with mean 50 MeV.
4. **Direction.** Parent muon direction smeared by independent Gaussian
   (sigma = 0.2 rad) kicks on the two transverse axes (then renormalised).
   Up-going smeared secondaries are discarded (they cannot reach the lower
   planes; upper planes are unreachable from inside the block going up
   through >= 100 mm of overburden at these energies).
5. **Attenuation.** Each secondary is propagated in a STRAIGHT line to the
   lower tracking planes. The remaining block material is approximated by the
   average density at 3 sample points (path fractions 1/6, 1/2, 5/6 between
   the creation point and the block-bottom crossing); the traversed grammage
   g = rho_avg * L gives a single survival Bernoulli with
   p = exp(-g / 30 g/cm^2)  (30 g/cm^2 ~ few radiation lengths, an effective
   e/gamma attenuation length). One Bernoulli decides survival to *all* lower
   planes (a particle absorbed before plane 3 cannot reach planes 4-5;
   air between the planes is ignored).
6. **Energy at plane.** E_plane = E0 - 2.0 MeV/(g/cm^2) * g (effective loss),
   dropped if below 0.1 MeV. The same value is used for all three lower
   planes (air loss ignored).
7. **In-plane deposit.** edep = 0.5 * E_plane — a heuristic "half the energy
   sticks in the scorer" proxy that gives Stream-2 edep features realistic
   dynamic range; NOT a thin-scorer physics estimate.
8. **Timing.** t = parent substep time + straight path / c (beta = 1).
9. Secondaries are only generated inside non-air material — never in the air
   above/around the block (transport enforces this).

Hit rows carry ``is_primary = 0``, ``parent_id = 1`` and per-event
``track_id`` 2, 3, ... assigned by the transport in generation order.
"""

from __future__ import annotations

import numpy as np

from .. import BLOCK_HALF_MM, PLANES_Z_MM, PLANE_HALF_MM

__all__ = ["DEFAULTS", "sample_substep"]

C_MM_PER_NS = 299.792458
ELECTRON_MASS_MEV = 0.51099895

DEFAULTS: dict = {
    "k": 0.02,                 # yield constant per radiation length
    "alpha": 1.0,              # Zeff bias exponent
    "z_ref": 11.0,             # reference Zeff (~concrete)
    "e_log_coeff": 0.2,        # energy factor 1 + coeff*ln(E_GeV)
    "e_mean_mev": 50.0,        # exponential secondary energy mean
    "dir_sigma_rad": 0.2,      # Gaussian direction smear (per transverse axis)
    "attenuation_gcm2": 30.0,  # effective attenuation length
    "loss_mev_per_gcm2": 2.0,  # effective continuous loss to the planes
    "min_ekin_mev": 0.1,       # drop secondaries below this at the planes
    "edep_fraction": 0.5,      # in-plane edep = fraction * ekin_at_plane
    "pdg_probs": ((22, 0.6), (11, 0.3), (-11, 0.1)),
}

_LOWER_PLANES = tuple(z for z in PLANES_Z_MM if z < -BLOCK_HALF_MM)
_LOWER_IDS = tuple(i for i, z in enumerate(PLANES_Z_MM) if z < -BLOCK_HALF_MM)

_gid_counter = 0  # module-level generation counter; reset per transport call not
# needed: ids only need to be increasing within one call, and a fresh process
# (same seed) reproduces the same *relative* order => same track ids.


def _momentum(pdg: np.ndarray, ekin: np.ndarray) -> np.ndarray:
    """|p| for photons (p = E) and e+- (p = sqrt((E+m)^2 - m^2))."""
    is_photon = pdg == 22
    etot = ekin + ELECTRON_MASS_MEV
    p_e = np.sqrt(np.maximum(etot * etot - ELECTRON_MASS_MEV**2, 0.0))
    return np.where(is_photon, ekin, p_e)


def sample_substep(
    rng: np.random.Generator,
    *,
    ev: np.ndarray,
    pos: np.ndarray,
    u: np.ndarray,
    ekin_mev: np.ndarray,
    t_ns: np.ndarray,
    mat_id: np.ndarray,
    ds_cm: np.ndarray,
    lookup,
    density: np.ndarray,
    x0_cm: np.ndarray,
    zeff: np.ndarray,
    params: dict | None = None,
) -> dict | None:
    """Sample and project secondaries for one transport substep (vectorised).

    Parameters are parallel arrays over the muons currently inside non-air
    material: event ids, substep midpoints [mm], unit directions, kinetic
    energies [MeV], times [ns], internal material ids, substep lengths [cm].
    ``lookup`` is the transport's vectorised point->material-id function and
    ``density/x0_cm/zeff`` the per-id property arrays.

    Returns a dict of contract hit-row arrays (plus the helper key
    ``sec_gid`` consumed by the transport for track-id assignment), or None.
    """
    global _gid_counter
    prm = dict(DEFAULTS)
    if params:
        prm.update(params)

    e_gev = np.maximum(ekin_mev, 1e-3) / 1000.0
    efac = np.maximum(1.0 + prm["e_log_coeff"] * np.log(e_gev), 0.0)
    lam = (
        prm["k"]
        * (ds_cm / x0_cm[mat_id])
        * efac
        * (zeff[mat_id] / prm["z_ref"]) ** prm["alpha"]
    )
    counts = rng.poisson(lam)
    m = int(counts.sum())
    if m == 0:
        return None

    rep = np.repeat(np.arange(ev.size), counts)
    ev_s = ev[rep]
    pos_s = pos[rep]
    u_par = u[rep]
    t0 = t_ns[rep]
    gid = np.arange(_gid_counter, _gid_counter + m, dtype=np.int64)
    _gid_counter += m

    # species
    r = rng.random(m)
    probs = prm["pdg_probs"]
    edges = np.cumsum([p for _, p in probs])
    pdg = np.full(m, probs[-1][0], dtype=np.int64)
    pdg[r < edges[1]] = probs[1][0]
    pdg[r < edges[0]] = probs[0][0]

    # energy and smeared direction
    e0 = rng.exponential(prm["e_mean_mev"], m)
    a = np.zeros_like(u_par)
    use_x = np.abs(u_par[:, 0]) < 0.9
    a[use_x, 0] = 1.0
    a[~use_x, 1] = 1.0
    e1 = np.cross(u_par, a)
    e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
    e2 = np.cross(u_par, e1)
    k1 = rng.normal(0.0, prm["dir_sigma_rad"], m)
    k2 = rng.normal(0.0, prm["dir_sigma_rad"], m)
    us = u_par + k1[:, None] * e1 + k2[:, None] * e2
    us /= np.linalg.norm(us, axis=1, keepdims=True)

    # survival Bernoulli — draw for ALL m before filtering so the rng stream
    # (and hence determinism) does not depend on intermediate masks.
    surv_u = rng.random(m)

    down = us[:, 2] < -1e-3
    if not np.any(down):
        return None

    # straight path from creation point to block bottom (z = -500)
    zc = pos_s[:, 2]
    length_mm = np.where(down, (zc - (-BLOCK_HALF_MM)) / np.maximum(-us[:, 2], 1e-9), 0.0)
    fracs = (1.0 / 6.0, 0.5, 5.0 / 6.0)
    rho_sum = np.zeros(m)
    for f in fracs:
        pts = pos_s + (f * length_mm)[:, None] * us
        rho_sum += density[lookup(pts).astype(np.int64)]
    rho_avg = rho_sum / len(fracs)
    grammage = rho_avg * (length_mm / 10.0)  # g/cm^2

    p_surv = np.exp(-grammage / prm["attenuation_gcm2"])
    e_plane = e0 - prm["loss_mev_per_gcm2"] * grammage
    keep = down & (surv_u < p_surv) & (e_plane > prm["min_ekin_mev"])
    if not np.any(keep):
        return None

    ev_s, pos_s, us, t0, gid = ev_s[keep], pos_s[keep], us[keep], t0[keep], gid[keep]
    pdg, e_plane = pdg[keep], e_plane[keep]
    p_mag = _momentum(pdg, e_plane)

    out: dict[str, list] = {key: [] for key in (
        "event_id", "plane_id", "track_id", "parent_id", "pdg", "is_primary",
        "x_mm", "y_mm", "z_mm", "px_MeV", "py_MeV", "pz_MeV",
        "ekin_MeV", "edep_MeV", "t_ns", "sec_gid",
    )}
    for pid, zp in zip(_LOWER_IDS, _LOWER_PLANES):
        s = (zp - pos_s[:, 2]) / us[:, 2]  # > 0 for down-going
        pts = pos_s + s[:, None] * us
        ok = (np.abs(pts[:, 0]) <= PLANE_HALF_MM) & (np.abs(pts[:, 1]) <= PLANE_HALF_MM)
        if not np.any(ok):
            continue
        nk = int(ok.sum())
        out["event_id"].append(ev_s[ok])
        out["plane_id"].append(np.full(nk, pid, dtype=np.int64))
        out["track_id"].append(np.zeros(nk, dtype=np.int64))  # assigned by transport
        out["parent_id"].append(np.ones(nk, dtype=np.int64))
        out["pdg"].append(pdg[ok])
        out["is_primary"].append(np.zeros(nk, dtype=np.int64))
        out["x_mm"].append(pts[ok, 0])
        out["y_mm"].append(pts[ok, 1])
        out["z_mm"].append(pts[ok, 2])
        out["px_MeV"].append(p_mag[ok] * us[ok, 0])
        out["py_MeV"].append(p_mag[ok] * us[ok, 1])
        out["pz_MeV"].append(p_mag[ok] * us[ok, 2])
        out["ekin_MeV"].append(e_plane[ok])
        out["edep_MeV"].append(prm["edep_fraction"] * e_plane[ok])
        out["t_ns"].append(t0[ok] + s[ok] / C_MM_PER_NS)
        out["sec_gid"].append(gid[ok])

    if not out["event_id"]:
        return None
    return {k: np.concatenate(v) for k, v in out.items()}
