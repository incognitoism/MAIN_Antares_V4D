"""Extended ground truth (CONTRACTS §4a): cumulative change, continuous
per-voxel quantities and the two derived change masks.

The original ``{scene_id}_gt.npz`` (5 % presence-threshold labels on a 4³
sub-lattice) is kept byte-for-byte; everything here goes into a second file,
``{scene_id}_gtx.npz``, computed from the scene JSON and the stored labels.
It is a relabel: no scene is regenerated.

Why a second file. The 4³ lattice has no point inside a rust annulus (bars
sit on voxel corners, the nearest sub-points are at r = 8.84 and 19.76 mm),
so corrosion never changed a stored label. The bar volumes are therefore
integrated exactly here (disc ∩ voxel column, closed form); only the non-bar
materials (world, defect primitives) use the sub-lattice.

Per voxel, per state:

``rust_frac``            volume fraction of RUST
``steel_loss_frac``      1 - V_steel(t)/V_steel(t0) (0 where there is no steel)
``scat_density_per_cm``  Σ_m f_m / X0_m — inverse radiation length of the
                         voxel mixture, the quantity Highland's θ0² is linear in
``d_scat_density_per_cm`` scat_density(t) - scat_density(t0)
``zeff``                 Σ w_m (Z/A)_m Zeff_m / Σ w_m (Z/A)_m, mass weights
                         w_m = f_m ρ_m (same rule as physics.materials._mix)
``d_zeff``               zeff(t) - zeff(t0)
``dvol_frac``            ½ Σ_m |f_m(t) - f_m(t0)|: volume fraction whose
                         material differs from t0
``change_since_t0``      labels(t) ≠ labels(t0) on the stored 5 % labels
``change_geometric``     dvol_frac ≥ labels.geometric_min_dvol_frac
``change_chemical``      rust_frac(t) - rust_frac(t0) > labels.chemical_min_rust_frac
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Mapping, Sequence

import numpy as np

from vega4d import BLOCK_HALF_MM, VOXEL_MM, VOXEL_N
from vega4d.physics import materials as pm
from vega4d.scenes import geometry
from vega4d.scenes.geometry import MATERIAL_IDS
from vega4d.scenes.model import Scene

#: Thresholds of the derived masks; configs/labels.yaml mirrors these.
DEFAULT_LABEL_CONFIG: dict[str, Any] = {
    "geometric_min_dvol_frac": 0.01,
    "chemical_min_rust_frac": 0.0,
    "subsample": 4,
}

GTX_KEYS = (
    "change_since_t0", "change_geometric", "change_chemical",
    "rust_frac", "steel_loss_frac", "dvol_frac",
    "scat_density_per_cm", "d_scat_density_per_cm", "zeff", "d_zeff",
)

_NAMES = tuple(sorted(MATERIAL_IDS, key=MATERIAL_IDS.get))
_IDS = np.array([MATERIAL_IDS[n] for n in _NAMES])
_MAT = [pm.get(n) for n in _NAMES]
_INV_X0 = np.array([1.0 / m.X0_cm for m in _MAT])
_RHO = np.array([m.density for m in _MAT])
_ZA = np.array([m.z_over_a for m in _MAT])
_ZEFF = np.array([m.zeff for m in _MAT])
_STEEL = _NAMES.index("STEEL")
_RUST = _NAMES.index("RUST")


def load_label_config(path=None) -> dict[str, Any]:
    """DEFAULT_LABEL_CONFIG merged with a YAML's ``labels:`` block."""
    cfg = dict(DEFAULT_LABEL_CONFIG)
    if path is not None:
        import yaml

        with open(path, "r", encoding="utf-8") as fh:
            cfg.update((yaml.safe_load(fh) or {}).get("labels", {}))
    return cfg


# --- exact disc ∩ rectangle ----------------------------------------------------

def _half(a: float, r: float) -> float:
    """Area of the disc x² + y² ≤ r² with x ≤ a."""
    a = max(-r, min(r, a))
    return r * r * (math.pi / 2.0 + math.asin(a / r)) + a * math.sqrt(max(0.0, r * r - a * a))


def _quadrant(a: float, b: float, r: float) -> float:
    """Area of the disc x² + y² ≤ r² with x ≤ a and y ≤ b."""
    if a <= -r or b <= -r:
        return 0.0
    a, b = min(a, r), min(b, r)
    if a * a + b * b >= r * r:  # corner outside the disc
        if a < 0.0 and b < 0.0:
            return 0.0
        if a >= 0.0 and b >= 0.0:
            return _half(a, r) + _half(b, r) - math.pi * r * r
        return _half(b, r) if a >= 0.0 else _half(a, r)
    return (a * b
            + 0.5 * (a * math.sqrt(r * r - a * a) + b * math.sqrt(r * r - b * b))
            + 0.5 * r * r * (math.asin(a / r) + math.asin(b / r))
            + 0.25 * math.pi * r * r)


@lru_cache(maxsize=65536)
def disc_rect_area(cx: float, cy: float, r: float,
                   x0: float, x1: float, y0: float, y1: float) -> float:
    """Exact area of the disc (centre cx, cy; radius r) inside [x0,x1]×[y0,y1]."""
    if r <= 0.0:
        return 0.0
    a0, a1, b0, b1 = x0 - cx, x1 - cx, y0 - cy, y1 - cy
    return max(0.0, _quadrant(a1, b1, r) - _quadrant(a0, b1, r)
               - _quadrant(a1, b0, r) + _quadrant(a0, b0, r))


# --- volume fractions ----------------------------------------------------------

def bar_volume_fractions(scene: Scene) -> tuple[np.ndarray, np.ndarray]:
    """Exact (steel, rust) volume fractions per voxel, each [20,20,20] float64."""
    edges = geometry.voxel_edges()
    steel = np.zeros((VOXEL_N,) * 3)
    rust = np.zeros((VOXEL_N,) * 3)
    vvox = VOXEL_MM ** 3
    for bar in scene.rebar:
        rmax = max(s.r_rust_mm for s in bar.segments)
        if rmax <= 0.0:
            continue
        ii = [i for i in range(VOXEL_N)
              if edges[i] < bar.x_mm + rmax and edges[i + 1] > bar.x_mm - rmax]
        jj = [j for j in range(VOXEL_N)
              if edges[j] < bar.y_mm + rmax and edges[j + 1] > bar.y_mm - rmax]
        for seg in bar.segments:
            z0, z1 = max(seg.z0_mm, -BLOCK_HALF_MM), min(seg.z1_mm, BLOCK_HALF_MM)
            dz = np.clip(np.minimum(edges[1:], z1) - np.maximum(edges[:-1], z0), 0.0, None)
            if not dz.any():
                continue
            for i in ii:
                for j in jj:
                    box = (edges[i], edges[i + 1], edges[j], edges[j + 1])
                    a_s = disc_rect_area(bar.x_mm, bar.y_mm, seg.r_steel_mm, *box)
                    a_r = disc_rect_area(bar.x_mm, bar.y_mm, seg.r_rust_mm, *box)
                    steel[i, j, :] += a_s * dz / vvox
                    rust[i, j, :] += max(0.0, a_r - a_s) * dz / vvox
    return steel, rust


def volume_fractions(scene: Scene, subsample: int = 4) -> np.ndarray:
    """Material volume fractions [20,20,20,n_materials] (order: MATERIAL_IDS).

    Bars exactly; the remaining volume is shared among the non-bar materials
    in the proportions found on the ``subsample``³ lattice of the same scene
    without bars (bars displace whatever is around them proportionally)."""
    steel, rust = bar_volume_fractions(scene)
    s = int(subsample)
    bare = Scene(meta=scene.meta, world=scene.world, rebar=(), defects=scene.defects)
    ids = geometry.material_ids_at(bare, geometry.subsample_points(s))
    n_axis = VOXEL_N * s
    vox = (ids.reshape(n_axis, n_axis, n_axis)
           .reshape(VOXEL_N, s, VOXEL_N, s, VOXEL_N, s)
           .transpose(0, 2, 4, 1, 3, 5).reshape(VOXEL_N, VOXEL_N, VOXEL_N, s ** 3))
    f = np.zeros((VOXEL_N, VOXEL_N, VOXEL_N, len(_NAMES)))
    rest = 1.0 - steel - rust
    for m, mid in enumerate(_IDS):
        f[..., m] = (vox == mid).mean(axis=-1) * rest
    f[..., _STEEL] += steel
    f[..., _RUST] += rust
    return f


def scattering_density(f: np.ndarray) -> np.ndarray:
    """Inverse radiation length of the voxel mixture, 1/cm."""
    return f @ _INV_X0


def effective_z(f: np.ndarray) -> np.ndarray:
    w = f * _RHO
    return (w * _ZA * _ZEFF).sum(-1) / (w * _ZA).sum(-1)


def extended_ground_truth(scenes: Sequence[Scene], labels: Sequence[np.ndarray],
                          config: Mapping[str, Any] | None = None) -> list[dict[str, np.ndarray]]:
    """One dict of ``GTX_KEYS`` arrays per state of a trajectory.

    ``labels`` are the stored 5 % labels of the same states (from the gt
    files, or from :func:`geometry.voxelize`)."""
    cfg = dict(DEFAULT_LABEL_CONFIG)
    cfg.update(config or {})
    fracs = [volume_fractions(sc, cfg["subsample"]) for sc in scenes]
    f0, lab0 = fracs[0], np.asarray(labels[0])
    scat0, z0 = scattering_density(f0), effective_z(f0)
    steel0 = f0[..., _STEEL]
    out = []
    for f, lab in zip(fracs, labels):
        scat, z = scattering_density(f), effective_z(f)
        rust = f[..., _RUST]
        with np.errstate(divide="ignore", invalid="ignore"):
            loss = np.where(steel0 > 0.0, 1.0 - f[..., _STEEL] / steel0, 0.0)
        dvol = 0.5 * np.abs(f - f0).sum(-1)
        d_rust = rust - f0[..., _RUST]
        out.append({
            "change_since_t0": (np.asarray(lab) != lab0).astype(np.uint8),
            "change_geometric": (dvol >= cfg["geometric_min_dvol_frac"]).astype(np.uint8),
            "change_chemical": (d_rust > cfg["chemical_min_rust_frac"]).astype(np.uint8),
            "rust_frac": rust.astype(np.float32),
            "steel_loss_frac": np.clip(loss, 0.0, 1.0).astype(np.float32),
            "dvol_frac": dvol.astype(np.float32),
            "scat_density_per_cm": scat.astype(np.float32),
            "d_scat_density_per_cm": (scat - scat0).astype(np.float32),
            "zeff": z.astype(np.float32),
            "d_zeff": (z - z0).astype(np.float32),
        })
    return out


def write_gtx(path, arrays: Mapping[str, np.ndarray]) -> None:
    np.savez_compressed(path, **{k: arrays[k] for k in GTX_KEYS})
