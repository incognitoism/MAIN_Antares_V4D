"""Geometry closure: the Geant4 solids and the Python ground truth are the same object.

For 40 scenes spanning the six degradation kinds, `sim/tools/geom_dump` builds
the detector with the application's own DetectorConstruction (rebar, defects
carved around bars and later defects, defects clipped at the block faces) and
asks the Geant4 navigator which volume owns every ground-truth sub-sample
point (20^3 voxels x 4^3 points = 512,000 per scene). The answers are turned
into classes with the Python class tables and into voxel labels with the
Python presence rule, then compared with

  * `vega4d.scenes.geometry.class_ids_at` at every sub-point, and
  * the `labels` array stored in `<scene>_gt.npz`.

Pass = identical. If this test fails, the labels and the simulation disagree
and nothing downstream is valid: stop and fix the geometry, do not relax it.

Needs Geant4 (`geant4-config` on PATH) and `data_full/scenes`; skipped otherwise.
The clip applied to defects that reach a block face is an inset of
DetectorConstruction::kClipEpsMm = 0.02 mm; the nearest sub-sample point to a
face is 6.25 mm inside it, so the inset cannot move a label.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from vega4d import VOXEL_N
from vega4d.scenes import geometry as G
from vega4d.scenes import io

ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / "data_full" / "scenes"
BUILD = ROOT / "sim" / "build-tests" / "geom_dump"
SUB = 4

MOISTURE_PILOT = [f"traj_{t:04d}_t{s:02d}" for t in (4, 10) for s in range(12)]   # pilot slice
OTHERS = [
    "traj_0261_t10",                                              # crack, formerly rejected by C++
    "traj_0001_t11", "traj_0199_t11",                             # corrosion (0199: thickest rust)
    "traj_0002_t06", "traj_0002_t11", "traj_0008_t11",            # delamination
    "traj_0003_t11", "traj_0009_t11",                             # crack
    "traj_0015_t11", "traj_0033_t11", "traj_0039_t11",            # crack, rotated and at a face
    "traj_0005_t11", "traj_0023_t11", "traj_0029_t11",            # honeycomb
    "traj_0006_t00", "traj_0006_t11",                             # healthy
]
# Every honeycomb_static trajectory was regenerated on 2026-12-15 (prompt A step 5,
# strictly static): one state of each of the 50 (they are identical in time),
# alternating first and last, must close against the C++ solids as well.
HONEYCOMB_REGENERATED = [f"traj_{t:04d}_t{(0 if n % 2 else 11):02d}"
                         for n, t in enumerate(range(5, 301, 6))]
SCENE_IDS = MOISTURE_PILOT + OTHERS + [s for s in HONEYCOMB_REGENERATED if s not in OTHERS]
assert len(SCENE_IDS) == len(set(SCENE_IDS)) == 88


@pytest.fixture(scope="module")
def geom_dump() -> Path:
    if shutil.which("geant4-config") is None or shutil.which("cmake") is None:
        pytest.skip("Geant4 (geant4-config) or cmake not available")
    if not SCENES.is_dir():
        pytest.skip("data_full/scenes not present")
    src = ROOT / "sim" / "tools" / "geom_dump"
    for cmd in (["cmake", "-S", str(src), "-B", str(BUILD), "-DCMAKE_BUILD_TYPE=Release"],
                ["cmake", "--build", str(BUILD), "-j", "4"]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        assert r.returncode == 0, f"{' '.join(cmd)} failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    return BUILD / "vega4d_geom_dump"


def cpp_classes(binary: Path, scene_id: str, tmp_path: Path) -> tuple[np.ndarray, "io.Scene"]:
    scene_path = SCENES / f"{scene_id}.json"
    out = tmp_path / f"{scene_id}.i16"
    r = subprocess.run([str(binary), str(scene_path), str(out), str(SUB)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    code = np.fromfile(out, dtype="<i2")
    assert code.size == (VOXEL_N * SUB) ** 3
    scene = io.load_scene(scene_path)
    cls = np.full(code.shape, 255, dtype=np.uint8)
    cls[code == -1] = G.WORLD_MATERIAL_TO_CLASS[scene.world.material]
    cls[code == -2] = G.CLASS_IDS["rebar"]
    cls[code == -3] = G.CLASS_IDS["corrosion"]
    for d in scene.defects:
        cls[code == d.defect_id] = G.DEFECT_TYPE_TO_CLASS[d.type]
    assert not (cls == 255).any(), f"{scene_id}: unmapped volume codes {np.unique(code[cls == 255])}"
    return cls, scene


def labels_from_classes(cls: np.ndarray) -> np.ndarray:
    """The contract section 4 presence rule, applied to per-sub-point classes."""
    vox = (cls.reshape(VOXEL_N, SUB, VOXEL_N, SUB, VOXEL_N, SUB)
           .transpose(0, 2, 4, 1, 3, 5).reshape(VOXEL_N, VOXEL_N, VOXEL_N, SUB**3))
    labels = np.full((VOXEL_N,) * 3, G.CLASS_IDS["concrete"], dtype=np.uint8)
    for name in reversed(G.PRESENCE_PRIORITY):
        cid = G.CLASS_IDS[name]
        labels[(vox == cid).mean(axis=-1) >= G.PRESENCE_THRESHOLD] = cid
    return labels


@pytest.mark.parametrize("scene_id", SCENE_IDS)
def test_geant4_solids_match_python_ground_truth(geom_dump, scene_id, tmp_path):
    cls, scene = cpp_classes(geom_dump, scene_id, tmp_path)
    py = G.class_ids_at(scene, G.subsample_points(SUB))
    n_pts = int((py != cls).sum())
    assert n_pts == 0, f"{scene_id}: {n_pts} of {cls.size} sub-points differ between Geant4 and Python"
    gt = np.load(SCENES / f"{scene_id}_gt.npz")["labels"]
    n_vox = int((labels_from_classes(cls) != gt).sum())
    assert n_vox == 0, f"{scene_id}: {n_vox} of {gt.size} voxel labels differ from the stored ground truth"


def test_comparison_is_not_vacuous(geom_dump, tmp_path):
    """The dump of one step must NOT reproduce another step's ground truth."""
    cls, _ = cpp_classes(geom_dump, "traj_0004_t11", tmp_path)
    other = np.load(SCENES / "traj_0004_t01_gt.npz")["labels"]
    assert int((labels_from_classes(cls) != other).sum()) > 100


def test_selection_spans_all_six_kinds():
    import json
    if not SCENES.is_dir():
        pytest.skip("data_full/scenes not present")
    manifest = json.loads((SCENES / "campaign_manifest.json").read_text())
    kind = {s["scene_id"]: t["degradation_kind"] for t in manifest["trajectories"] for s in t["scenes"]}
    assert {kind[s] for s in SCENE_IDS} == {"corrosion", "delamination", "crack", "moisture",
                                            "honeycomb_static", "healthy"}
    pilot_moisture = [s["scene_id"] for t in
                      [t for t in manifest["trajectories"] if t["degradation_kind"] == "moisture"][:2]
                      for s in t["scenes"]]
    assert set(pilot_moisture) <= set(SCENE_IDS)
    honey = {t["trajectory_id"] for t in manifest["trajectories"]
             if t["degradation_kind"] == "honeycomb_static"}
    assert {s[:9] for s in HONEYCOMB_REGENERATED} == honey
