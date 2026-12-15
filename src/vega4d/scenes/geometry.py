"""Point-in-material queries and voxelized ground truth (contract §1, §3, §4).

This is the shared geometry API: the fast transport engine (vega4d.fastsim)
steps muons by querying :func:`material_ids_at`, and ground-truth labels come
from :func:`voxelize`. Both must agree exactly with the Geant4 geometry.

Priority (contract §3, innermost wins):
    STEEL core > RUST annulus > defect prims (later prims override earlier)
    > world material.

Stable material-id mapping (``MATERIAL_IDS``): the uint8 ids below are part
of the public contract between agents — never renumber, only append.

Conventions documented here (contract ambiguities resolved):
  * Points strictly outside the block (|x|,|y| or |z| > block_half_mm) are
    ``AIR`` — transport code may query anywhere along a track.
  * ``rot_deg`` = (rx, ry, rz) degrees is applied as an extrinsic rotation
    R = Rz(rz) @ Ry(ry) @ Rx(rx) about the primitive center. Full 3-D
    rotation is implemented for BOTH box and ellipsoid (no approximation).
  * Rebar segments are half-open in z: [z0, z1); the topmost segment also
    owns z = +block_half.
  * Voxel majority ties are broken toward the LOWEST class id (np.argmax).
"""

from __future__ import annotations

import math

import numpy as np

from vega4d import BLOCK_HALF_MM, CLASS_NAMES, VOXEL_MM, VOXEL_N
from vega4d.scenes.model import Defect, Scene

# --- Stable id maps ----------------------------------------------------------

#: uint8 material ids — STABLE across schema_version 0.1.x. Never renumber.
MATERIAL_IDS: dict[str, int] = {
    "AIR": 0,
    "CONCRETE": 1,
    "CONCRETE_WET": 2,
    "STEEL": 3,
    "RUST": 4,
    "WATER": 5,
    "CONCRETE_HONEY": 6,
}
#: Inverse of MATERIAL_IDS (index -> name).
MATERIAL_NAMES: tuple[str, ...] = tuple(
    sorted(MATERIAL_IDS, key=MATERIAL_IDS.__getitem__)
)

#: Ground-truth class ids (contract §4): index into vega4d.CLASS_NAMES.
CLASS_IDS: dict[str, int] = {name: i for i, name in enumerate(CLASS_NAMES)}

#: Class assigned when a sub-point falls inside a defect prim: the defect
#: TYPE decides the class (not its fill material) — e.g. a crack filled with
#: AIR is class 'crack', a corrosion_void is class 'corrosion'.
DEFECT_TYPE_TO_CLASS: dict[str, int] = {
    "honeycomb": CLASS_IDS["honeycomb"],
    "shear": CLASS_IDS["shear"],
    "corrosion_void": CLASS_IDS["corrosion"],
    "delamination": CLASS_IDS["delamination"],
    "crack": CLASS_IDS["crack"],
    "moisture": CLASS_IDS["moisture"],
}

#: Class of a point governed by the WORLD material (no prim wins):
#: plain concrete -> 'concrete'; wet concrete / free water -> 'moisture';
#: honeycombed concrete -> 'honeycomb'; steel/rust cannot be world materials
#: but map sensibly; AIR world is defensive (treated as background concrete).
WORLD_MATERIAL_TO_CLASS: dict[str, int] = {
    "CONCRETE": CLASS_IDS["concrete"],
    "CONCRETE_WET": CLASS_IDS["moisture"],
    "WATER": CLASS_IDS["moisture"],
    "CONCRETE_HONEY": CLASS_IDS["honeycomb"],
    "STEEL": CLASS_IDS["rebar"],
    "RUST": CLASS_IDS["corrosion"],
    "AIR": CLASS_IDS["concrete"],
}


def _rotation_matrix(rot_deg: tuple[float, float, float]) -> np.ndarray | None:
    """R = Rz(rz) @ Ry(ry) @ Rx(rx) (extrinsic, degrees). None if identity."""
    rx, ry, rz = (math.radians(a) for a in rot_deg)
    if rx == 0.0 and ry == 0.0 and rz == 0.0:
        return None
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def _defect_mask(defect: Defect, pts: np.ndarray) -> np.ndarray:
    """Boolean [N] mask of points inside the (possibly rotated) primitive.

    world -> local: p_local = R^T (p - center); with row-vector points this
    is (pts - center) @ R.
    """
    rel = pts - np.asarray(defect.center_mm, dtype=np.float64)
    R = _rotation_matrix(defect.rot_deg)
    if R is not None:
        rel = rel @ R
    hx, hy, hz = defect.half_mm
    if defect.shape == "box":
        return (
            (np.abs(rel[:, 0]) <= hx)
            & (np.abs(rel[:, 1]) <= hy)
            & (np.abs(rel[:, 2]) <= hz)
        )
    # ellipsoid
    q = (rel[:, 0] / hx) ** 2 + (rel[:, 1] / hy) ** 2 + (rel[:, 2] / hz) ** 2
    return q <= 1.0


def _paint(scene: Scene, pts: np.ndarray, *, classes: bool) -> np.ndarray:
    """Core lookup shared by material and class queries (single source of
    truth for the §3 priority order). Returns uint8 [N]."""
    pts = np.ascontiguousarray(np.asarray(pts, dtype=np.float64))
    if pts.ndim != 2 or pts.shape[1] != 3:
        raise ValueError(f"pts must have shape [N,3], got {pts.shape}")
    n = pts.shape[0]
    half = scene.world.block_half_mm

    if classes:
        world_val = WORLD_MATERIAL_TO_CLASS[scene.world.material]
        outside_val = CLASS_IDS["concrete"]  # grid never leaves the block
    else:
        world_val = MATERIAL_IDS[scene.world.material]
        outside_val = MATERIAL_IDS["AIR"]

    out = np.full(n, world_val, dtype=np.uint8)
    inside = (
        (np.abs(pts[:, 0]) <= half)
        & (np.abs(pts[:, 1]) <= half)
        & (np.abs(pts[:, 2]) <= half)
    )
    out[~inside] = outside_val

    # Defect prims (later prims override earlier ones): iterate in order.
    for d in scene.defects:
        m = _defect_mask(d, pts) & inside
        if m.any():
            out[m] = DEFECT_TYPE_TO_CLASS[d.type] if classes else MATERIAL_IDS[d.material]

    # Rebar beats defects: paint RUST annulus then STEEL core last.
    rust_val = CLASS_IDS["corrosion"] if classes else MATERIAL_IDS["RUST"]
    steel_val = CLASS_IDS["rebar"] if classes else MATERIAL_IDS["STEEL"]
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    for bar in scene.rebar:
        max_r = max(s.r_rust_mm for s in bar.segments)
        if max_r <= 0.0:
            continue
        dx = x - bar.x_mm
        dy = y - bar.y_mm
        near = (np.abs(dx) <= max_r) & (np.abs(dy) <= max_r) & inside
        if not near.any():
            continue
        idx = np.flatnonzero(near)
        r2 = dx[idx] ** 2 + dy[idx] ** 2
        zz = z[idx]
        n_seg = len(bar.segments)
        for si, seg in enumerate(sorted(bar.segments, key=lambda s: s.z0_mm)):
            # half-open [z0, z1); the last segment also owns z == z1 (top face)
            in_z = (zz >= seg.z0_mm) & ((zz < seg.z1_mm) | ((si == n_seg - 1) & (zz <= seg.z1_mm)))
            rust_m = in_z & (r2 <= seg.r_rust_mm**2)
            if rust_m.any():
                sel = idx[rust_m]
                out[sel] = rust_val
                steel_m = r2[rust_m] <= seg.r_steel_mm**2
                if steel_m.any():
                    out[sel[steel_m]] = steel_val
    return out


# --- Public API ---------------------------------------------------------------


def material_ids_at(scene: Scene, pts: np.ndarray) -> np.ndarray:
    """Vectorized material lookup.

    Parameters
    ----------
    scene : Scene
    pts : ndarray [N, 3] float — (x, y, z) in mm.

    Returns
    -------
    ndarray [N] uint8 — ids per ``MATERIAL_IDS`` (stable mapping).
    """
    return _paint(scene, pts, classes=False)


def material_at(scene: Scene, x_mm: float, y_mm: float, z_mm: float) -> str:
    """Scalar material lookup; returns the material NAME (§2 table).

    Same code path as :func:`material_ids_at` (guaranteed consistency).
    """
    mid = _paint(scene, np.array([[x_mm, y_mm, z_mm]], dtype=np.float64), classes=False)[0]
    return MATERIAL_NAMES[mid]


def class_ids_at(scene: Scene, pts: np.ndarray) -> np.ndarray:
    """Vectorized §4 ground-truth class lookup (uint8 [N], ids index
    vega4d.CLASS_NAMES). Class rules: STEEL->rebar, RUST->corrosion, defect
    prims -> class of their TYPE, otherwise class of the world material."""
    return _paint(scene, pts, classes=True)


def voxel_edges() -> np.ndarray:
    """21 voxel edge coordinates (mm), identical for x, y, z (contract §1)."""
    return -BLOCK_HALF_MM + VOXEL_MM * np.arange(VOXEL_N + 1, dtype=np.float64)


def subsample_points(subsample: int = 4) -> np.ndarray:
    """All sub-cell center points, shape [VOXEL_N^3 * subsample^3, 3],
    ordered so that reshape([N,N,N,s^3,3]) maps to voxel (i,j,k):
    x = -500 + 50*i + (m+0.5)*50/s (and same for y(j), z(k))."""
    s = int(subsample)
    if s < 1:
        raise ValueError("subsample must be >= 1")
    frac = (np.arange(s, dtype=np.float64) + 0.5) * (VOXEL_MM / s)
    base = -BLOCK_HALF_MM + VOXEL_MM * np.arange(VOXEL_N, dtype=np.float64)
    coord = (base[:, None] + frac[None, :]).reshape(-1)  # [N*s] per axis
    X, Y, Z = np.meshgrid(coord, coord, coord, indexing="ij")
    pts = np.stack([X, Y, Z], axis=-1).reshape(-1, 3)
    return pts


# Priority for presence-threshold labelling: defect classes outrank structural
# steel so that a voxel containing a corroding/damaged bar flips to the defect
# class (the monitoring signal), while sound bars stay "rebar". Concrete is the
# fallback when nothing reaches the presence threshold.
PRESENCE_PRIORITY = ("delamination", "corrosion", "crack", "shear",
                     "honeycomb", "moisture", "rebar")
PRESENCE_THRESHOLD = 0.05  # fraction of sub-points (>= 4/64 at subsample=4)


def voxelize(
    scene: Scene,
    subsample: int = 4,
    presence_threshold: float = PRESENCE_THRESHOLD,
) -> tuple[np.ndarray, np.ndarray]:
    """Ground truth per contract §4 (presence-threshold rule, GT-v2).

    Each 50 mm voxel is probed at ``subsample``³ sub-cell centers.

    Labelling rule (matches paper-1 "geometric intersection" semantics):
    a voxel is labelled with the highest-PRIORITY non-concrete class whose
    sub-point fraction is >= ``presence_threshold``; if no non-concrete class
    reaches the threshold the voxel is ``concrete``. A pure majority vote was
    rejected because thin structures (15 mm bars ~7 % of a voxel, 18 mm
    delamination layers ~36 % of one voxel slab) would otherwise never be
    labelled at 50 mm voxel pitch.

    Returns
    -------
    labels : uint8 [20,20,20] — presence-threshold class per the rule above.
    frac_degraded : float32 [20,20,20] — fraction of sub-points whose class
        is NOT in {concrete, rebar} (i.e. not sound concrete or sound/partly
        corroded-core steel — the RUST annulus counts as degraded).
    """
    s = int(subsample)
    pts = subsample_points(s)
    cls = class_ids_at(scene, pts)

    n_axis = VOXEL_N * s
    cls_grid = cls.reshape(n_axis, n_axis, n_axis)
    # regroup to [Ni, s, Nj, s, Nk, s] -> [Ni, Nj, Nk, s^3]
    cls_vox = (
        cls_grid.reshape(VOXEL_N, s, VOXEL_N, s, VOXEL_N, s)
        .transpose(0, 2, 4, 1, 3, 5)
        .reshape(VOXEL_N, VOXEL_N, VOXEL_N, s**3)
    )
    n_classes = len(CLASS_NAMES)
    counts = np.zeros((VOXEL_N, VOXEL_N, VOXEL_N, n_classes), dtype=np.int32)
    for c in range(n_classes):
        counts[..., c] = (cls_vox == c).sum(axis=-1)

    frac = counts.astype(np.float64) / float(s**3)
    labels = np.full((VOXEL_N, VOXEL_N, VOXEL_N), CLASS_IDS["concrete"],
                     dtype=np.uint8)
    # Walk priority from lowest to highest so higher-priority classes
    # overwrite lower-priority ones.
    for name in reversed(PRESENCE_PRIORITY):
        cid = CLASS_IDS[name]
        labels[frac[..., cid] >= presence_threshold] = cid

    sound = (cls_vox == CLASS_IDS["concrete"]) | (cls_vox == CLASS_IDS["rebar"])
    frac_degraded = (1.0 - sound.mean(axis=-1)).astype(np.float32)
    return labels, frac_degraded
