"""Vectorised muon transport for the Vega-4D fast engine.

Model (documented approximations)
---------------------------------
* Primaries are sampled on the contract source plane (z = +2500 mm) via
  ``vega4d.physics.flux`` (Gaisser 1990 + Guan et al. 2015) or as 4 GeV
  vertical muons (``mono4gev_vertical`` paper-1 compatibility mode).
* Outside the block slab (z outside [-500, +500] mm) transport is a single
  straight segment per region: air multiple scattering is neglected
  (X0_air ~ 304 m) but the tiny air ionisation loss (~2.2 keV/cm) *is*
  applied so plane ekin bookkeeping is consistent.
* Inside the slab z in [-500, +500] the track is stepped in ``step_mm``
  substeps of path length (default 10 mm). Per substep, the material is
  queried at the substep midpoint through an injected ``material_fn``
  (adapter accepts a scalar name function or a vectorised id function —
  see :func:`make_material_lookup`).
* Multiple scattering per substep: two independent projected Gaussian kicks
  with the Highland/Lynch-Dahl width (``physics.highland.sigma_theta``) using
  the *current* momentum; the logarithmic bracket is evaluated with the
  cumulative traversed x/X0 of the track (Lynch-Dahl subdivision fix; for
  1 m of concrete in 10 mm steps this reproduces the single-step full-path
  Highland width to ~3 %).
* Correlated lateral displacement (PDG MCS stepping, eq. 34.19 region):
  exact PDG stepping uses y = ds*(theta_prev + theta0*(z1/sqrt(12) + z2/2))
  with two Gaussians per plane. We use the documented approximation
  ``y = ds * (theta_prev + kick/sqrt(3))``: the intra-step displacement is
  taken fully correlated with the angular kick and scaled by 1/sqrt(3),
  which reproduces the PDG intra-step displacement variance
  ds^2 sigma^2 (1/12 + 1/4) = ds^2 sigma^2 / 3 exactly, and approximates the
  PDG y-theta correlation coefficient sqrt(3)/2 ~ 0.87 by 1.
* Continuous ionisation loss: mean MIP dE/dx per material
  (``physics.materials``), no straggling. Track is stopped ("absorbed") when
  kinetic energy falls below ``e_cutoff_mev`` (default 10 MeV); large-angle
  walkers whose direction turns nearly horizontal (u_z > -0.05) are also
  terminated (out of the Highland small-angle regime; rare).
* Plane crossings (all six contract planes) are recorded when the straight
  segment crosses the plane inside its +-800 mm half-extent. Primary in-plane
  edep is a nominal constant 0.02 MeV (thin air scorer; contract note),
  t_ns accumulates path/(beta c).
* Secondaries: delegated to ``fastsim.secondaries`` (parameterized
  approximation, NOT physics-faithful; see that module's docstring).

Units: mm, MeV, ns; densities g/cm^3; grammage g/cm^2.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import (
    BLOCK_HALF_MM,
    PLANES_Z_MM,
    PLANE_HALF_MM,
    SOURCE_HALF_MM,
    SOURCE_Z_MM,
)
from ..physics import flux, highland, materials
from . import secondaries as sec_mod

__all__ = [
    "HIT_COLUMNS",
    "MUON_MASS_MEV",
    "C_MM_PER_NS",
    "make_material_lookup",
    "sample_primaries",
    "transport_primaries",
]

HIT_COLUMNS = [
    "event_id",
    "plane_id",
    "track_id",
    "parent_id",
    "pdg",
    "is_primary",
    "x_mm",
    "y_mm",
    "z_mm",
    "px_MeV",
    "py_MeV",
    "pz_MeV",
    "ekin_MeV",
    "edep_MeV",
    "t_ns",
]

MUON_MASS_MEV = 105.6583755
C_MM_PER_NS = 299.792458
PRIMARY_PLANE_EDEP_MEV = 0.02  # nominal thin-scorer deposit (contract note)

_PROPS = materials.property_arrays()  # indexed by DEFAULT_MATERIAL_IDS
_AIR_ID = materials.DEFAULT_MATERIAL_IDS["AIR"]
_AIR_DEDX_MEV_MM = float(_PROPS["dedx_MeV_cm"][_AIR_ID]) / 10.0


# -----------------------------------------------------------------------------
# material_fn adapter
# -----------------------------------------------------------------------------

def _ids_from_names(names) -> np.ndarray:
    table = materials.DEFAULT_MATERIAL_IDS
    try:
        return np.fromiter((table[str(n).upper()] for n in names), dtype=np.uint8,
                           count=len(names))
    except KeyError as exc:
        raise KeyError(f"material_fn returned unknown material name: {exc}") from exc


def _id_remap_from_mapping(mapping) -> np.ndarray:
    """Build remap[external_id] -> internal DEFAULT id from a MATERIAL_IDS mapping.

    Accepts either orientation: {name: id} (vega4d.scenes convention) or
    {id: name}.
    """
    items = list(mapping.items())
    if all(isinstance(k, str) for k, _ in items):
        pairs = [(int(v), str(k)) for k, v in items]
    else:
        pairs = [(int(k), str(v)) for k, v in items]
    n = max(i for i, _ in pairs) + 1
    remap = np.full(n, 255, dtype=np.uint8)
    for i, name in pairs:
        remap[i] = materials.DEFAULT_MATERIAL_IDS[name.upper()]
    return remap


def make_material_lookup(material_fn, material_ids=None):
    """Adapt an injected geometry callable to `pts[N,3] -> internal uint8 ids`.

    Accepted ``material_fn`` flavours (Agent B scene API, contract section 2/3):

    * vectorised id function ``fn(pts[N,3]) -> uint8[N]`` (e.g.
      ``lambda pts: vega4d.scenes.material_ids_at(scene, pts)``). External ids
      are remapped to the internal table via ``material_ids`` (a
      ``MATERIAL_IDS`` mapping, either {name: id} or {id: name}). If
      ``material_ids`` is None we try a *lazy* import of
      ``vega4d.scenes.MATERIAL_IDS``; failing that, ids are assumed to already
      follow the contract table order (materials.DEFAULT_MATERIAL_IDS).
    * vectorised name function ``fn(pts[N,3]) -> array/list of str``.
    * scalar name function ``fn(x, y, z) -> str`` (e.g. ``Scene.material_at``);
      wrapped in a per-point Python loop (slow path, fine for tests/small runs).

    Returns a callable ``lookup(pts[N,3]) -> np.uint8[N]`` in internal id space.
    """
    probe = np.array([[0.0, 0.0, 1e6]])  # far above the block: expect AIR
    mode = None
    try:
        res = material_fn(probe)
        if isinstance(res, str):
            mode = "scalar"  # a fn(pts) returning one name is not a contract API
        else:
            arr = np.asarray(res)
            if arr.shape[:1] == (1,):
                mode = "vector"
            else:
                mode = "scalar"
    except TypeError:
        mode = "scalar"

    if mode == "scalar":
        def lookup_scalar(pts: np.ndarray) -> np.ndarray:
            names = [material_fn(float(p[0]), float(p[1]), float(p[2])) for p in pts]
            return _ids_from_names(names)

        return lookup_scalar

    arr = np.asarray(material_fn(probe))
    if arr.dtype.kind in "ui" or arr.dtype.kind == "i":
        remap = None
        if material_ids is not None:
            remap = _id_remap_from_mapping(material_ids)
        else:
            try:  # lazy, optional — never at module import time
                from ..scenes import MATERIAL_IDS  # type: ignore

                remap = _id_remap_from_mapping(MATERIAL_IDS)
            except Exception:
                remap = None  # assume ids already in contract-table order

        if remap is None:
            def lookup_ids(pts: np.ndarray) -> np.ndarray:
                return np.asarray(material_fn(pts), dtype=np.uint8)

            return lookup_ids

        remap_arr = remap

        def lookup_ids_remap(pts: np.ndarray) -> np.ndarray:
            raw = np.asarray(material_fn(pts), dtype=np.int64)
            out = remap_arr[raw]
            if np.any(out == 255):
                raise KeyError("material_ids_at returned an id missing from MATERIAL_IDS")
            return out.astype(np.uint8)

        return lookup_ids_remap

    # vectorised names
    def lookup_names(pts: np.ndarray) -> np.ndarray:
        return _ids_from_names(list(np.asarray(material_fn(pts)).ravel()))

    return lookup_names


# -----------------------------------------------------------------------------
# primary generation
# -----------------------------------------------------------------------------

def sample_primaries(
    rng: np.random.Generator,
    n: int,
    generator: str = "gaisser_plane",
    e_range_gev: tuple[float, float] = (0.2, 500.0),
    zen_max_deg: float = 70.0,
    source_half_mm: float = SOURCE_HALF_MM,
    source_z_mm: float = SOURCE_Z_MM,
) -> dict:
    """Sample primary muons on the source plane (contract section 5).

    Returns dict of arrays: pos[n,3] mm, dir[n,3] (unit, dz<0), ekin[n] MeV
    (Gaisser spectrum energy taken as kinetic energy — the 105.7 MeV mass
    offset is far below the spectrum resolution at >= 0.2 GeV), pdg[n].
    """
    if generator == "gaisser_plane":
        e_gev, theta = flux.sample_energy_zenith(rng, n, e_range_gev, zen_max_deg)
        ekin = e_gev * 1000.0
        phi = rng.random(n) * 2.0 * np.pi
        st = np.sin(theta)
        u = np.stack([st * np.cos(phi), st * np.sin(phi), -np.cos(theta)], axis=1)
        pdg = flux.sample_charge_pdg(rng, n)
    elif generator == "mono4gev_vertical":
        ekin = np.full(n, 4000.0)
        u = np.tile(np.array([0.0, 0.0, -1.0]), (n, 1))
        pdg = flux.sample_charge_pdg(rng, n)
    else:
        raise ValueError(
            f"unknown generator {generator!r}; expected 'gaisser_plane' or "
            "'mono4gev_vertical' ('ecomug' is Geant4-only, see sim/)"
        )
    pos = np.empty((n, 3))
    pos[:, 0] = rng.uniform(-source_half_mm, source_half_mm, n)
    pos[:, 1] = rng.uniform(-source_half_mm, source_half_mm, n)
    pos[:, 2] = source_z_mm
    return {"pos": pos, "dir": u, "ekin": ekin, "pdg": pdg}


# -----------------------------------------------------------------------------
# kinematics helpers
# -----------------------------------------------------------------------------

def _p_beta(ekin: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    etot = ekin + MUON_MASS_MEV
    p = np.sqrt(np.maximum(etot * etot - MUON_MASS_MEV * MUON_MASS_MEV, 0.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        beta = np.where(etot > 0, p / etot, 0.0)
    return p, beta


def _transverse_basis(u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Orthonormal (e1, e2) perpendicular to unit vectors u[n,3] (vectorised)."""
    a = np.zeros_like(u)
    use_x = np.abs(u[:, 0]) < 0.9
    a[use_x, 0] = 1.0
    a[~use_x, 1] = 1.0
    e1 = np.cross(u, a)
    e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
    e2 = np.cross(u, e1)  # already unit: u ⊥ e1, both unit
    return e1, e2


def _record_plane_hits(
    store: list,
    ev: np.ndarray,
    pts: np.ndarray,
    u: np.ndarray,
    ekin: np.ndarray,
    t: np.ndarray,
    pdg: np.ndarray,
    ok: np.ndarray,
    plane_id_value: int,
) -> None:
    """Append primary hit rows for one plane (mask ok)."""
    if not np.any(ok):
        return
    p, _ = _p_beta(ekin[ok])
    uu = u[ok]
    store.append(
        {
            "event_id": ev[ok],
            "plane_id": np.full(int(ok.sum()), plane_id_value, dtype=np.int64),
            "track_id": np.ones(int(ok.sum()), dtype=np.int64),
            "parent_id": np.zeros(int(ok.sum()), dtype=np.int64),
            "pdg": pdg[ok],
            "is_primary": np.ones(int(ok.sum()), dtype=np.int64),
            "x_mm": pts[ok, 0],
            "y_mm": pts[ok, 1],
            "z_mm": pts[ok, 2],
            "px_MeV": p * uu[:, 0],
            "py_MeV": p * uu[:, 1],
            "pz_MeV": p * uu[:, 2],
            "ekin_MeV": ekin[ok],
            "edep_MeV": np.full(int(ok.sum()), PRIMARY_PLANE_EDEP_MEV),
            "t_ns": t[ok],
        }
    )


def _straight_to_planes(
    store: list,
    plane_zs,
    plane_id_of,
    pos: np.ndarray,
    u: np.ndarray,
    ekin: np.ndarray,
    t: np.ndarray,
    ev: np.ndarray,
    pdg: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Propagate straight through air across the given planes (descending z),
    recording in-extent crossings; returns (ekin, t) updated to the last plane's z.

    Air ionisation loss is applied along the path; scattering is neglected.
    """
    cur_z = pos[:, 2].copy()
    cur_pos = pos.copy()
    ekin = ekin.copy()
    t = t.copy()
    for zp in plane_zs:
        s = (zp - cur_z) / u[:, 2]  # u_z < 0 and zp < cur_z => s > 0
        pts = cur_pos + s[:, None] * u
        _, beta = _p_beta(ekin)
        dt = s / np.maximum(beta, 1e-9) / C_MM_PER_NS
        de = _AIR_DEDX_MEV_MM * s
        ekin = np.maximum(ekin - de, 0.0)
        t = t + dt
        ok = (
            (np.abs(pts[:, 0]) <= PLANE_HALF_MM)
            & (np.abs(pts[:, 1]) <= PLANE_HALF_MM)
            & (ekin > 0.0)
        )
        pid = plane_id_of[zp]
        _record_plane_hits(store, ev, pts, u, ekin, t, pdg, ok, pid)
        cur_pos = pts
        cur_z = pts[:, 2]
    return ekin, t, cur_pos


# -----------------------------------------------------------------------------
# main transport
# -----------------------------------------------------------------------------

def transport_primaries(
    rng: np.random.Generator,
    n: int,
    material_fn,
    *,
    generator: str = "gaisser_plane",
    e_range_gev: tuple[float, float] = (0.2, 500.0),
    zen_max_deg: float = 70.0,
    step_mm: float = 10.0,
    e_cutoff_mev: float = 10.0,
    source_half_mm: float = SOURCE_HALF_MM,
    source_z_mm: float = SOURCE_Z_MM,
    with_secondaries: bool = True,
    secondary_params: dict | None = None,
    material_ids=None,
) -> tuple[pd.DataFrame, dict]:
    """Transport ``n`` primaries and return (hits DataFrame, stats dict).

    hits columns follow contract section 6 exactly (HIT_COLUMNS); the frame is
    sorted by (event_id, plane_id, track_id) and is fully deterministic given
    ``rng``'s state. ``stats`` reports n_primaries, n_absorbed, n_exited,
    n_secondaries, n_hits_primary, n_hits_secondary.
    """
    lookup = make_material_lookup(material_fn, material_ids)
    prim = sample_primaries(
        rng, n, generator, e_range_gev, zen_max_deg, source_half_mm, source_z_mm
    )
    pos, u, ekin, pdg = prim["pos"], prim["dir"], prim["ekin"], prim["pdg"]
    ev = np.arange(n, dtype=np.int64)
    t = np.zeros(n)

    store: list[dict] = []
    sec_store: list[dict] = []
    plane_id_of = {z: i for i, z in enumerate(PLANES_Z_MM)}

    # --- Phase 1: source plane -> upper planes -> slab top (straight, air) ---
    upper = [z for z in PLANES_Z_MM if z > BLOCK_HALF_MM]  # 800, 700, 600
    ekin, t, pos = _straight_to_planes(
        store, upper, plane_id_of, pos, u, ekin, t, ev, pdg
    )
    # advance to slab top z = +500
    s = (BLOCK_HALF_MM - pos[:, 2]) / u[:, 2]
    _, beta = _p_beta(ekin)
    t = t + s / np.maximum(beta, 1e-9) / C_MM_PER_NS
    ekin = np.maximum(ekin - _AIR_DEDX_MEV_MM * s, 0.0)
    pos = pos + s[:, None] * u

    # --- Phase 2: substep through the slab z in [+500, -500] ---
    density = _PROPS["density"]
    x0_cm = _PROPS["X0_cm"]
    dedx_cm = _PROPS["dedx_MeV_cm"]
    zeff = _PROPS["zeff"]

    alive = ekin > e_cutoff_mev
    xi_cum = np.zeros(n)  # cumulative x/X0 (drives the Highland log bracket)
    z_bottom = -BLOCK_HALF_MM
    sqrt3 = np.sqrt(3.0)
    max_iter = int(20 * (2 * BLOCK_HALF_MM / step_mm) / max(np.cos(np.deg2rad(zen_max_deg)), 0.05)) + 200

    for _ in range(max_iter):
        act = alive & (pos[:, 2] > z_bottom + 1e-9)
        if not np.any(act):
            break
        ia = np.flatnonzero(act)
        ua = u[ia]
        pa = pos[ia]
        # path length to the bottom along current direction, capped at step_mm
        ds = np.minimum(step_mm, (pa[:, 2] - z_bottom) / (-ua[:, 2]))
        mid = pa + (0.5 * ds)[:, None] * ua
        mat = lookup(mid).astype(np.int64)

        ds_cm = ds / 10.0
        rho = density[mat]
        dxi = ds_cm / x0_cm[mat]
        xi_cum[ia] += dxi

        p, beta = _p_beta(ekin[ia])
        sig = highland.sigma_theta(p, beta, dxi, x_over_X0_log=xi_cum[ia])
        k1 = rng.normal(0.0, 1.0, ia.size) * sig
        k2 = rng.normal(0.0, 1.0, ia.size) * sig
        # clip pathological single-substep kicks (Gaussian tails outside the
        # small-angle Highland regime)
        k1 = np.clip(k1, -0.5, 0.5)
        k2 = np.clip(k2, -0.5, 0.5)

        e1, e2 = _transverse_basis(ua)
        # correlated lateral displacement approximation (module docstring):
        # y = ds * (theta_prev_direction + kick/sqrt(3))
        disp = (
            ua
            + (k1 / sqrt3)[:, None] * e1
            + (k2 / sqrt3)[:, None] * e2
        )
        new_pos = pa + ds[:, None] * disp
        # clamp exact bottom crossing onto z = -500 along the displacement segment
        crossed = new_pos[:, 2] <= z_bottom
        if np.any(crossed):
            frac = (pa[crossed, 2] - z_bottom) / np.maximum(
                pa[crossed, 2] - new_pos[crossed, 2], 1e-12
            )
            new_pos[crossed] = pa[crossed] + frac[:, None] * (new_pos[crossed] - pa[crossed])
            new_pos[crossed, 2] = z_bottom

        new_u = ua + k1[:, None] * e1 + k2[:, None] * e2
        new_u /= np.linalg.norm(new_u, axis=1, keepdims=True)

        dt = ds / np.maximum(beta, 1e-9) / C_MM_PER_NS
        de = dedx_cm[mat] * ds_cm
        new_e = ekin[ia] - de

        # secondaries: only inside non-air material, only while parent alive
        if with_secondaries:
            in_mat = mat != _AIR_ID
            if np.any(in_mat):
                hits = sec_mod.sample_substep(
                    rng,
                    ev=ev[ia][in_mat],
                    pos=mid[in_mat],
                    u=ua[in_mat],
                    ekin_mev=ekin[ia][in_mat],
                    t_ns=(t[ia] + 0.5 * dt)[in_mat],
                    mat_id=mat[in_mat],
                    ds_cm=ds_cm[in_mat],
                    lookup=lookup,
                    density=density,
                    x0_cm=x0_cm,
                    zeff=zeff,
                    params=secondary_params,
                )
                if hits is not None:
                    sec_store.append(hits)

        pos[ia] = new_pos
        u[ia] = new_u
        t[ia] = t[ia] + dt
        ekin[ia] = new_e

        # kill tracks below the energy cutoff or turned out of the downward
        # small-angle regime ("absorbed": they never reach the lower planes)
        died = (new_e <= e_cutoff_mev) | (new_u[:, 2] > -0.05)
        if np.any(died):
            alive[ia[died]] = False

    # --- Phase 3: slab bottom -> lower planes (straight, air) ---
    exited = alive & (pos[:, 2] <= z_bottom + 1e-6)
    n_exited = int(np.count_nonzero(exited))
    if n_exited:
        lower = [z for z in PLANES_Z_MM if z < -BLOCK_HALF_MM]  # -600, -700, -800
        _straight_to_planes(
            store,
            lower,
            plane_id_of,
            pos[exited],
            u[exited],
            ekin[exited],
            t[exited],
            ev[exited],
            pdg[exited],
        )

    # --- assemble DataFrame ---
    frames = []
    if store:
        prim_df = pd.DataFrame(
            {k: np.concatenate([h[k] for h in store]) for k in store[0]}
        )
        frames.append(prim_df)
    n_sec_hits = 0
    n_sec = 0
    if sec_store:
        sec_df = pd.DataFrame(
            {k: np.concatenate([h[k] for h in sec_store]) for k in sec_store[0]}
        )
        # deterministic per-event track ids for synthetic secondaries: 2, 3, ...
        # in generation order (substep-major); the primary is track_id 1.
        # Each secondary carries a globally increasing generation id "sec_gid";
        # its rank within the event becomes the track id.
        gid = sec_df["sec_gid"].to_numpy()
        evs = sec_df["event_id"].to_numpy()
        order = pd.DataFrame({"ev": evs, "gid": gid}).drop_duplicates()
        order = order.sort_values(["ev", "gid"], kind="mergesort")
        order["tid"] = order.groupby("ev").cumcount() + 2
        key = pd.MultiIndex.from_frame(order[["ev", "gid"]])
        tid_map = pd.Series(order["tid"].to_numpy(), index=key)
        sec_df["track_id"] = tid_map.loc[
            pd.MultiIndex.from_arrays([evs, gid])
        ].to_numpy()
        n_sec = int(order.shape[0])
        sec_df = sec_df.drop(columns=["sec_gid"])
        n_sec_hits = len(sec_df)
        frames.append(sec_df)

    if frames:
        df = pd.concat(frames, ignore_index=True)[HIT_COLUMNS]
    else:
        df = pd.DataFrame({c: np.array([]) for c in HIT_COLUMNS})
    for col in ("event_id", "plane_id", "track_id", "parent_id", "pdg", "is_primary"):
        df[col] = df[col].astype(np.int64)
    df = df.sort_values(
        ["event_id", "plane_id", "track_id"], kind="mergesort"
    ).reset_index(drop=True)

    stats = {
        "n_primaries": int(n),
        "n_absorbed": int(n) - n_exited,  # stopped/deflected inside the block
        "n_exited_block_bottom": n_exited,
        "n_secondaries": n_sec,
        "n_hits_primary": int((df["is_primary"] == 1).sum()),
        "n_hits_secondary": int(n_sec_hits),
    }
    return df, stats
