"""material_at priority, rotations, vectorized consistency, voxelize (§3, §4)."""

import numpy as np
import pytest

from vega4d import CLASS_NAMES
from vega4d.scenes import (
    Bar,
    Defect,
    MATERIAL_IDS,
    Scene,
    SceneMeta,
    Segment,
    World,
    material_at,
    material_ids_at,
    voxelize,
)
from vega4d.scenes.geometry import CLASS_IDS, MATERIAL_NAMES, class_ids_at

META = SceneMeta("traj_0000", "traj_0000_t00", 0.0, 0, 7, "healthy")


def scene_with(rebar=(), defects=()):
    return Scene(meta=META, world=World(), rebar=tuple(rebar), defects=tuple(defects))


# --- priority (contract §3: STEEL > RUST > later prim > earlier prim > world) ---


def test_material_priority_chain():
    bar = Bar(0, 0.0, 0.0, (Segment(-500, 0, 10.0, 14.0), Segment(0, 500, 15.0, 15.0)))
    defects = (
        Defect(0, "moisture", "box", "CONCRETE_WET", (100, 0, 0), (50, 50, 50)),
        Defect(1, "corrosion_void", "ellipsoid", "AIR", (100, 0, 0), (20, 20, 20)),
        Defect(2, "shear", "box", "WATER", (0, 0, -100), (30, 30, 30)),  # covers the bar
    )
    s = scene_with([bar], defects)
    assert material_at(s, 0, 0, -100) == "STEEL"        # core beats covering defect
    assert material_at(s, 0, 12, -100) == "RUST"        # annulus (10 < r=12 <= 14)
    assert material_at(s, 0, 20, -100) == "WATER"       # outside annulus -> defect
    assert material_at(s, 0, 12, 100) == "STEEL"        # upper segment r_steel=15
    assert material_at(s, 100, 0, 0) == "AIR"           # later prim overrides earlier
    assert material_at(s, 100, 40, 0) == "CONCRETE_WET" # in box, outside ellipsoid
    assert material_at(s, 300, 300, 300) == "CONCRETE"  # world
    assert material_at(s, 0, 0, 600) == "AIR"           # outside block
    assert s.material_at(0, 0, -100) == "STEEL"         # Scene method delegates


def test_segment_switching_along_z_and_top_edge():
    bar = Bar(0, 0.0, 0.0, (Segment(-500, 100, 5.0, 8.0), Segment(100, 500, 15.0, 15.0)))
    s = scene_with([bar])
    assert material_at(s, 6, 0, 99.9) == "RUST"
    assert material_at(s, 6, 0, 100.0) == "STEEL"   # half-open [z0, z1)
    assert material_at(s, 6, 0, 500.0) == "STEEL"   # top face owned by last segment


def test_box_rotation_about_z_and_x():
    # long-x box rotated +90 deg about z -> long axis along y
    dz = Defect(0, "crack", "box", "AIR", (0, 0, 0), (100, 10, 10), (0, 0, 90))
    s = scene_with(defects=[dz])
    assert material_at(s, 0, 80, 0) == "AIR"
    assert material_at(s, 80, 0, 0) == "CONCRETE"
    # long-z box rotated +90 deg about x -> long axis along y
    dx = Defect(0, "crack", "box", "AIR", (0, 0, 0), (10, 10, 100), (90, 0, 0))
    s2 = scene_with(defects=[dx])
    assert material_at(s2, 0, 80, 0) == "AIR"
    assert material_at(s2, 0, 0, 80) == "CONCRETE"


def test_ellipsoid_membership_and_rotation():
    e = Defect(0, "honeycomb", "ellipsoid", "CONCRETE_HONEY", (200, 200, 200), (100, 50, 50))
    s = scene_with(defects=[e])
    assert material_at(s, 290, 200, 200) == "CONCRETE_HONEY"
    assert material_at(s, 200, 260, 200) == "CONCRETE"  # (60/50)^2 > 1
    er = Defect(0, "honeycomb", "ellipsoid", "CONCRETE_HONEY", (0, 0, 0),
                (100, 20, 20), (0, 0, 90))
    s2 = scene_with(defects=[er])
    assert material_at(s2, 0, 90, 0) == "CONCRETE_HONEY"
    assert material_at(s2, 90, 0, 0) == "CONCRETE"


def test_vectorized_matches_scalar_and_id_map():
    rng = np.random.default_rng(3)
    bar = Bar(0, -450.0, -450.0, (Segment(-500, 500, 12.0, 18.0),))
    s = scene_with([bar], [Defect(0, "moisture", "box", "CONCRETE_WET",
                                  (300, 0, 0), (150, 400, 400), (0, 0, 30))])
    pts = rng.uniform(-650, 650, size=(500, 3))
    ids = material_ids_at(s, pts)
    assert ids.dtype == np.uint8
    for p, i in zip(pts[:100], ids[:100]):
        assert MATERIAL_NAMES[i] == material_at(s, *p)
    # stable id map (contract: never renumber)
    assert MATERIAL_IDS == {"AIR": 0, "CONCRETE": 1, "CONCRETE_WET": 2,
                            "STEEL": 3, "RUST": 4, "WATER": 5, "CONCRETE_HONEY": 6}


# --- voxelize (contract §4) ------------------------------------------------------


def test_voxelize_rebar_count_hand_built():
    """49 fat bars (r=25 mm) centered on voxel centers -> exactly one
    majority-rebar voxel column per bar: 49 x 20 = 980 voxels.

    NOTE (geometric fact, documented): the NOMINAL cage (r=15 mm bars whose
    centers lie exactly on voxel corners) yields ZERO majority-rebar voxels
    under the §4 majority rule — each corner voxel holds only a quarter-disc,
    ~7% of its area. Hence this test uses a hand-built scene designed to make
    the expected count exact.
    """
    centers = [-425.0, -275.0, -125.0, 25.0, 175.0, 325.0, 475.0]
    bars = []
    for ix, x in enumerate(centers):
        for iy, y in enumerate(centers):
            bars.append(Bar(ix * 7 + iy, x, y, (Segment(-500, 500, 25.0, 25.0),)))
    s = scene_with(bars)
    labels, frac = voxelize(s, subsample=4)
    assert labels.shape == (20, 20, 20) and labels.dtype == np.uint8
    assert frac.shape == (20, 20, 20) and frac.dtype == np.float32
    rebar_id = CLASS_IDS["rebar"]
    assert int((labels == rebar_id).sum()) == 49 * 20
    # each bar column is at the expected (i, j): centers -> voxel indices
    idx = [int((c + 500) // 50) for c in centers]
    for i in idx:
        for j in idx:
            assert (labels[i, j, :] == rebar_id).all()
    # steel and concrete are 'sound': nothing degraded in this scene
    assert float(frac.max()) == 0.0


def test_voxelize_nominal_cage_presence_rule():
    """GT-v2 presence rule: nominal cage bars (r=15 mm) sit on voxel corners;
    each corner voxel holds a quarter-disc ~7.07 % >= threshold 5 %
    (4/64 sub-points = 6.25 %), so every bar labels its 4 adjacent voxel
    columns: 49 bars x 4 columns x 20 layers = 3920 rebar voxels."""
    from vega4d.scenes import default_rebar_cage

    s = scene_with(default_rebar_cage())
    labels, frac = voxelize(s, subsample=4)
    n_rebar = int((labels == CLASS_IDS["rebar"]).sum())
    assert n_rebar == 49 * 4 * 20
    assert (labels[labels != CLASS_IDS["rebar"]] == CLASS_IDS["concrete"]).all()
    assert float(frac.max()) == 0.0


def test_voxelize_delamination_slab_exact():
    """Slab exactly tiling voxel layer k=12 over |x|,|y| <= 400 mm ->
    16 x 16 x 1 = 256 delamination voxels; frac_degraded = 1 inside."""
    slab = Defect(0, "delamination", "box", "AIR", (0, 0, 125.0), (400, 400, 25.0))
    s = scene_with(defects=[slab])
    labels, frac = voxelize(s, subsample=4)
    dl = CLASS_IDS["delamination"]
    assert int((labels == dl).sum()) == 16 * 16
    assert (labels[2:18, 2:18, 12] == dl).all()
    assert labels[10, 10, 11] == CLASS_IDS["concrete"]
    assert labels[10, 10, 13] == CLASS_IDS["concrete"]
    assert frac[10, 10, 12] == pytest.approx(1.0)
    assert frac[10, 10, 0] == 0.0


def test_voxelize_class_semantics():
    """Class comes from defect TYPE (not fill material); RUST -> corrosion;
    CONCRETE_WET -> moisture; thin defects raise frac_degraded even when the
    majority label stays concrete."""
    bar = Bar(0, 25.0, 25.0, (Segment(-500, 500, 10.0, 24.0),))  # thick rust annulus
    crack = Defect(0, "crack", "box", "AIR", (-275.0, -275.0, 0.0), (25.0, 25.0, 500.0))
    wet = Defect(1, "moisture", "box", "CONCRETE_WET", (0, 0, -475.0), (500, 500, 25.0))
    s = scene_with([bar], [crack, wet])
    labels, frac = voxelize(s, subsample=4)
    # rust-dominated voxel: annulus area fraction wins -> corrosion class
    assert labels[10, 10, 5] == CLASS_IDS["corrosion"]
    # crack column fills voxel (4, 4, :) exactly -> crack class (from TYPE)
    assert labels[4, 4, 3] == CLASS_IDS["crack"]
    # wet slab tiles voxel layer k=0 -> moisture class
    assert labels[15, 3, 0] == CLASS_IDS["moisture"]
    # per sub-cell xy quartet: 4 steel, 8 rust, 4 concrete -> frac = 0.5 exact
    assert frac[10, 10, 5] == pytest.approx(0.5)
    assert CLASS_NAMES[CLASS_IDS["moisture"]] == "moisture"
