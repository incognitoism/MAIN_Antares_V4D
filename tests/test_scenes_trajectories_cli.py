"""Trajectory generation, determinism, GT change maps, CLI end-to-end."""

import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from vega4d import SCHEMA_VERSION
from vega4d.scenes import (
    DEFAULT_PARAMS,
    TRAJECTORY_KINDS,
    generate_trajectory,
    load_degradation_defaults,
    load_scene,
    scene_json_bytes,
    trajectory_ground_truth,
    write_trajectory,
)
from vega4d.scenes.cli import main as genscenes_main, trajectory_seeds
from vega4d.scenes.geometry import CLASS_IDS

REPO = Path(__file__).resolve().parents[1]


# --- generation & meta ----------------------------------------------------------


@pytest.mark.parametrize("kind", TRAJECTORY_KINDS)
def test_every_kind_generates_valid_scenes(kind):
    T, span = 4, 3650.0
    scenes = generate_trajectory(kind, seed=99, T=T, t_span_days=span,
                                 params={"trajectory_id": "traj_0042"})
    assert len(scenes) == T
    for i, s in enumerate(scenes):
        assert s.meta.trajectory_id == "traj_0042"
        assert s.meta.scene_id == f"traj_0042_t{i:02d}"
        assert s.meta.step_index == i
        assert s.meta.seed == 99
        assert s.meta.degradation_kind == kind
        assert s.meta.t_days == pytest.approx(span * i / (T - 1))
        assert s.schema_version == SCHEMA_VERSION
        assert len(s.rebar) == 49  # full cage always present
    assert scenes[0].meta.t_days == 0.0
    assert scenes[-1].meta.t_days == pytest.approx(span)


def test_corrosion_trajectory_physics():
    scenes = generate_trajectory("corrosion", seed=5, T=6, t_span_days=3650.0)
    # t=0 is pristine
    for b in scenes[0].rebar:
        assert all(s.r_steel_mm == s.r_rust_mm == 15.0 for s in b.segments)
    # find affected bars in the last step: split segments with rust annulus
    last = scenes[-1]
    affected = [b for b in last.rebar if any(s.r_rust_mm > s.r_steel_mm for s in b.segments)]
    assert affected, "corrosion trajectory must corrode at least one bar by t_span"
    # outer-row bars only (nearest an exposed face): |x| or |y| == 450
    for b in affected:
        assert max(abs(b.x_mm), abs(b.y_mm)) == 450.0
    # steel radius monotonically non-increasing over time in the corroding band
    bar_id = affected[0].bar_id
    min_rs = []
    for s in scenes:
        bar = next(b for b in s.rebar if b.bar_id == bar_id)
        min_rs.append(min(seg.r_steel_mm for seg in bar.segments))
    assert all(b <= a for a, b in zip(min_rs, min_rs[1:]))
    assert min_rs[-1] < 15.0
    # chloride front monotone increasing
    fronts = [s.world.chloride_front_mm for s in scenes]
    assert all(b >= a for a, b in zip(fronts, fronts[1:]))


def test_moisture_trajectory_grows_and_honeycomb_static():
    scenes = generate_trajectory("moisture", seed=11, T=4, t_span_days=3650.0)
    assert scenes[0].defects == ()  # dry at t=0
    vols = []
    for s in scenes[1:]:
        assert len(s.defects) == 1 and s.defects[0].type == "moisture"
        h = s.defects[0].half_mm
        vols.append(h[0] * h[1] * h[2])
    assert all(b > a for a, b in zip(vols, vols[1:]))
    hc = generate_trajectory("honeycomb_static", seed=12, T=3, t_span_days=3650.0)
    for s in hc:
        honeys = [d for d in s.defects if d.type == "honeycomb"]
        assert len(honeys) == 1
        assert honeys[0].material == "CONCRETE_HONEY"
        assert honeys[0].center_mm == hc[0].defects[-1].center_mm  # static
        assert honeys[0].half_mm == hc[0].defects[-1].half_mm


def test_honeycomb_static_is_strictly_static():
    """Prompt A step 5: no time-varying process of any kind, for any seed."""
    import numpy as np
    from vega4d.scenes.cli import trajectory_seeds
    from vega4d.scenes.labels import extended_ground_truth
    from vega4d.scenes.trajectories import trajectory_ground_truth

    seeds = trajectory_seeds(42600907, 300)
    for i in range(4, 300, 6)[:12]:           # honeycomb_static slots of the full campaign
        info = {}
        sc = generate_trajectory("honeycomb_static", seeds[i], kinetics_out=info)
        assert all(s.defects == sc[0].defects and s.rebar == sc[0].rebar
                   and s.world == sc[0].world for s in sc)
        assert len(sc[0].defects) == 1 and sc[0].defects[0].type == "honeycomb"
        assert info["t_onset_days"] is None and info["onset_days"] == {}
    gt = list(trajectory_ground_truth(sc))
    assert not any(g[2].any() for g in gt)                       # change_from_prev
    gtx = extended_ground_truth(sc, [g[1] for g in gt])
    for g in gtx:
        for k in ("change_since_t0", "change_geometric", "change_chemical", "dvol_frac",
                  "d_scat_density_per_cm", "d_zeff"):
            assert not g[k].any(), k
    assert (gt[0][1] == 1).sum() > 0                             # the defect is there
    with pytest.raises(ValueError, match="strictly static"):
        generate_trajectory("honeycomb_static", 1,
                            params={"honeycomb": {"secondary_moisture_prob": 0.5}})


# --- determinism -----------------------------------------------------------------


def test_same_seed_identical_json_bytes_and_gt(tmp_path):
    a = generate_trajectory("corrosion", seed=123, T=3, t_span_days=3650.0)
    b = generate_trajectory("corrosion", seed=123, T=3, t_span_days=3650.0)
    for sa, sb in zip(a, b):
        assert scene_json_bytes(sa) == scene_json_bytes(sb)
    c = generate_trajectory("corrosion", seed=124, T=3, t_span_days=3650.0)
    assert any(scene_json_bytes(x) != scene_json_bytes(y) for x, y in zip(a, c))

    ea = write_trajectory(a, tmp_path / "runA", subsample=2)
    eb = write_trajectory(b, tmp_path / "runB", subsample=2)
    assert [e["scene_file"] for e in ea] == [e["scene_file"] for e in eb]
    for e in ea:
        fa = (tmp_path / "runA" / e["scene_file"]).read_bytes()
        fb = (tmp_path / "runB" / e["scene_file"]).read_bytes()
        assert fa == fb
        ga = np.load(tmp_path / "runA" / e["gt_file"])
        gb = np.load(tmp_path / "runB" / e["gt_file"])
        for key in ("labels", "change_from_prev", "frac_degraded"):
            np.testing.assert_array_equal(ga[key], gb[key])


# --- ground truth / change maps ---------------------------------------------------


def test_change_from_prev_across_three_steps():
    scenes = generate_trajectory("moisture", seed=21, T=3, t_span_days=3650.0)
    steps = list(trajectory_ground_truth(scenes, subsample=2))
    (s0, l0, c0, f0), (s1, l1, c1, f1), (s2, l2, c2, f2) = steps
    assert c0.sum() == 0  # zeros at step 0 (contract §4)
    np.testing.assert_array_equal(c1, (l1 != l0).astype(np.uint8))
    np.testing.assert_array_equal(c2, (l2 != l1).astype(np.uint8))
    assert c1.sum() > 0 or c2.sum() > 0  # the wet front flips voxels
    # moisture voxels appear and grow
    m = CLASS_IDS["moisture"]
    assert (l2 == m).sum() >= (l1 == m).sum() > 0
    for lab in (l0, l1, l2):
        assert lab.dtype == np.uint8 and lab.shape == (20, 20, 20)
    for fr in (f0, f1, f2):
        assert fr.dtype == np.float32


def test_round_trip_of_generated_scene(tmp_path):
    scenes = generate_trajectory("delamination", seed=31, T=4, t_span_days=3650.0)
    for s in scenes:
        p = tmp_path / f"{s.meta.scene_id}.json"
        from vega4d.scenes import save_scene

        save_scene(s, p)
        assert load_scene(p) == s


# --- defaults / config sync -------------------------------------------------------


def test_degradation_yaml_mirrors_embedded_defaults():
    merged = load_degradation_defaults(REPO / "configs" / "degradation.yaml")
    assert merged == DEFAULT_PARAMS


# --- CLI end-to-end ---------------------------------------------------------------


def test_cli_end_to_end_tiny_campaign(tmp_path):
    cfg = {
        "schema_version": SCHEMA_VERSION,
        "campaign": {
            "name": "tiny",
            "seed": 7,
            "n_trajectories": 2,
            "steps_per_trajectory": 3,
            "t_span_days": 3650,
            "degradation_kinds": ["moisture", "corrosion"],
        },
        "paths": {"scenes": str(tmp_path / "ignored")},
    }
    cfg_path = tmp_path / "campaign.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    out = tmp_path / "scenes"

    rc = genscenes_main(["--config", str(cfg_path), "--out", str(out), "--subsample", "2"])
    assert rc == 0

    scene_files = sorted(out.glob("traj_*_t*.json"))
    gt_files = sorted(out.glob("*_gt.npz"))
    assert len(scene_files) == 2 * 3
    assert len(gt_files) == 2 * 3

    manifest = json.loads((out / "campaign_manifest.json").read_text())
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["campaign"]["seed"] == 7
    assert len(manifest["trajectories"]) == 2
    kinds = [t["degradation_kind"] for t in manifest["trajectories"]]
    assert kinds == ["moisture", "corrosion"]  # cycling through the list
    assert [t["seed"] for t in manifest["trajectories"]] == trajectory_seeds(7, 2)
    assert manifest["config_snapshot"]["campaign"]["name"] == "tiny"

    for traj in manifest["trajectories"]:
        assert len(traj["scenes"]) == 3
        for k, entry in enumerate(traj["scenes"]):
            assert entry["step_index"] == k
            scene = load_scene(out / entry["scene_file"])  # validates schema
            assert scene.meta.trajectory_id == traj["trajectory_id"]
            assert scene.meta.seed == traj["seed"]
            gt = np.load(out / entry["gt_file"])
            assert set(gt.files) == {"labels", "change_from_prev", "frac_degraded"}
            assert gt["labels"].shape == (20, 20, 20) and gt["labels"].dtype == np.uint8
            assert gt["change_from_prev"].dtype == np.uint8
            assert gt["frac_degraded"].dtype == np.float32
            if k == 0:
                assert gt["change_from_prev"].sum() == 0

    # demo campaign config in the repo parses and matches this CLI's schema
    demo = yaml.safe_load((REPO / "configs" / "campaign_demo.yaml").read_text())
    assert set(demo["campaign"]) >= {"seed", "n_trajectories", "steps_per_trajectory",
                                     "t_span_days", "degradation_kinds"}
