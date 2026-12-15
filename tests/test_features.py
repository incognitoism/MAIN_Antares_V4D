"""Tests for vega4d.features: PoCA, voxelisation, feature tensors, HDF5 dataset."""

import json

import h5py
import numpy as np
import pandas as pd
import pytest

from vega4d import BLOCK_HALF_MM
from vega4d.fastsim import engine
from vega4d.fastsim.transport import HIT_COLUMNS
from vega4d.features import dataset, poca, tracks, voxelize
from vega4d.features.cli import main as featurize_main


# -----------------------------------------------------------------------------
# PoCA
# -----------------------------------------------------------------------------

class TestPoca:
    def test_skew_lines_exact(self):
        # L1: x-axis; L2: parallel to y through (0,5,7). Closest points are
        # (0,0,0) and (0,0,7): PoCA (0,0,3.5), DOCA 7.
        res = poca.poca_lines([[0, 0, 0]], [[1, 0, 0]], [[0, 5, 7]], [[0, 1, 0]])
        np.testing.assert_allclose(res["poca"][0], [0.0, 0.0, 3.5], atol=1e-12)
        assert res["doca"][0] == pytest.approx(7.0)
        assert not res["parallel"][0]

    def test_intersecting_lines(self):
        # lines crossing exactly at (25, 25, -25)
        res = poca.poca_lines(
            [[25, 25, 0]], [[0, 0, 1]], [[27.5, 25, 0]], [[0.1, 0, 1]]
        )
        np.testing.assert_allclose(res["poca"][0], [25.0, 25.0, -25.0], atol=1e-9)
        assert res["doca"][0] == pytest.approx(0.0, abs=1e-9)

    def test_unnormalised_directions(self):
        r1 = poca.poca_lines([[0, 0, 0]], [[1, 0, 0]], [[0, 5, 7]], [[0, 1, 0]])
        r2 = poca.poca_lines([[0, 0, 0]], [[7, 0, 0]], [[0, 5, 7]], [[0, -3, 0]])
        np.testing.assert_allclose(r1["poca"], r2["poca"], atol=1e-12)

    def test_parallel_degenerate_midpoint_at_z0(self):
        res = poca.poca_lines(
            [[1, 2, -3]], [[0, 0, 2]], [[-1, -2, 5]], [[0, 0, -1]]
        )
        assert res["parallel"][0]
        np.testing.assert_allclose(res["poca"][0], [0.0, 0.0, 0.0], atol=1e-12)
        assert res["doca"][0] == pytest.approx(np.sqrt(20.0))


# -----------------------------------------------------------------------------
# voxel mapping (contract section 1 edges)
# -----------------------------------------------------------------------------

class TestVoxelIndices:
    def test_edge_mapping(self):
        pts = np.array(
            [
                [-500.0, -500.0, -500.0],   # lowest corner -> (0,0,0)
                [499.9, 499.9, 499.9],      # -> (19,19,19)
                [500.0, 0.0, 0.0],          # x == +500 is OUTSIDE
                [-500.0001, 0.0, 0.0],      # just below -500 is OUTSIDE
                [0.0, 0.0, 0.0],            # centre -> (10,10,10)
                [-0.0001, -0.0001, -0.0001] # just below centre -> (9,9,9)
            ]
        )
        flat, inside = voxelize.voxel_indices(pts)
        assert inside.tolist() == [True, True, False, False, True, True]
        assert flat[0] == 0
        assert flat[1] == 19 * 400 + 19 * 20 + 19
        assert flat[4] == 10 * 400 + 10 * 20 + 10
        assert flat[5] == 9 * 400 + 9 * 20 + 9


# -----------------------------------------------------------------------------
# synthetic-hits featurisation (exact numbers)
# -----------------------------------------------------------------------------

def _primary_row(ev, plane, x, y, z, ekin):
    return dict(
        event_id=ev, plane_id=plane, track_id=1, parent_id=0, pdg=13,
        is_primary=1, x_mm=x, y_mm=y, z_mm=z, px_MeV=0.0, py_MeV=0.0,
        pz_MeV=-1000.0, ekin_MeV=ekin, edep_MeV=0.02, t_ns=float(plane),
    )


def _secondary_row(ev, plane, pdg, x, y, edep, t):
    z = {3: -600.0, 4: -700.0, 5: -800.0}[plane]
    return dict(
        event_id=ev, plane_id=plane, track_id=2, parent_id=1, pdg=pdg,
        is_primary=0, x_mm=x, y_mm=y, z_mm=z, px_MeV=0.0, py_MeV=0.0,
        pz_MeV=-10.0, ekin_MeV=2 * edep, edep_MeV=edep, t_ns=t,
    )


def _synthetic_hits() -> pd.DataFrame:
    rows = []
    # event 0: kink at (25, 25, -25): vertical in-line at x=y=25, out-line
    # slope bx=0.1 => plane hits x(z) = 25 + 0.1 (z + 25)
    for plane, z in ((0, 800.0), (1, 700.0), (2, 600.0)):
        rows.append(_primary_row(0, plane, 25.0, 25.0, z, 3900.0))
    for plane, z in ((3, -600.0), (4, -700.0), (5, -800.0)):
        rows.append(_primary_row(0, plane, 25.0 + 0.1 * (z + 25.0), 25.0, z, 3600.0))
    # event 0 secondaries: two on plane 3, one on plane 4
    rows.append(_secondary_row(0, 3, 11, 10.0, 0.0, 5.0, 30.0))
    rows.append(_secondary_row(0, 3, 22, 30.0, 0.0, 7.0, 32.0))
    rows.append(_secondary_row(0, 4, -11, 0.0, 0.0, 2.0, 33.0))
    # event 1: perfectly straight vertical at (-100, -100): degenerate parallel
    for plane, z in ((0, 800.0), (1, 700.0), (2, 600.0), (3, -600.0), (4, -700.0), (5, -800.0)):
        rows.append(_primary_row(1, plane, -100.0, -100.0, z, 4000.0))
    # event 2: missing plane 5 -> must be dropped
    for plane, z in ((0, 800.0), (1, 700.0), (2, 600.0), (3, -600.0), (4, -700.0)):
        rows.append(_primary_row(2, plane, 0.0, 0.0, z, 4000.0))
    df = pd.DataFrame(rows)
    return df[HIT_COLUMNS]


class TestFeaturizeWindow:
    def test_shapes_dtypes_and_counts(self):
        s1, s2, qc = voxelize.featurize_window(_synthetic_hits())
        assert s1.shape == (9, 20, 20, 20) and s1.dtype == np.float32
        assert s2.shape == (40, 20, 20, 20) and s2.dtype == np.float32
        assert qc["n_events_seen"] == 3
        assert qc["n_dropped_missing_planes"] == 1
        assert qc["n_parallel"] == 1
        assert qc["n_accepted"] == 2
        # stream-1 channel 8 raw count sums to the accepted events
        assert float(s1[8].sum()) == qc["n_accepted"]

    def test_stream1_exact_values(self):
        s1, _, _ = voxelize.featurize_window(_synthetic_hits())
        # event 0 voxel: poca (25, 25, -25) -> (i,j,k) = (10, 10, 9)
        v = (10, 10, 9)
        assert s1[8][v] == 1.0
        assert s1[0][v] == pytest.approx(np.arctan(0.1))   # theta_x
        assert s1[1][v] == pytest.approx(0.0, abs=1e-12)   # theta_y
        assert s1[2][v] == pytest.approx(np.arctan(0.1), rel=1e-3)  # theta_total
        # dx at z=0: out intercept 27.5 - in intercept 25.0
        assert s1[3][v] == pytest.approx(2.5)
        assert s1[5][v] == pytest.approx(300.0)  # delta ekin
        assert s1[7][v] == pytest.approx(0.12)   # 6 x 0.02
        assert s1[6][v] >= 1.0                   # path/chord ratio
        # event 1 voxel: parallel midpoint (-100, -100, 0) -> (8, 8, 10)
        w = (8, 8, 10)
        assert s1[8][w] == 1.0
        assert s1[2][w] == pytest.approx(0.0, abs=1e-12)
        assert s1[6][w] == pytest.approx(1.0)

    def test_stream2_exact_values(self):
        # default detector response (contract section 8): photons do not count
        _, s2, qc = voxelize.featurize_window(_synthetic_hits())
        v = (10, 10, 9)  # event 0's voxel
        base3, base4 = 6 * 3, 6 * 4
        assert s2[base3 + 0][v] == 1.0            # plane 3 e- count
        assert s2[base3 + 1][v] == 0.0            # plane 3 gamma count: not detected
        assert s2[base3 + 2][v] == 0.0            # plane 3 e+ count
        assert s2[base3 + 3][v] == pytest.approx(5.0)   # plane 3 edep sum, e- only
        assert s2[base3 + 4][v] == 0.0            # single detected hit -> 0 spread
        assert s2[base3 + 5][v] == 0.0
        assert s2[base4 + 2][v] == 1.0            # plane 4 e+ count
        assert s2[base4 + 3][v] == pytest.approx(2.0)
        assert s2[base4 + 4][v] == 0.0            # single hit -> 0 spread
        assert s2[37][v] == pytest.approx(-1.0)   # all secondaries below block
        assert s2[38][v] == pytest.approx(7.0 / 0.12)
        assert s2[39][v] == pytest.approx(2.0)
        # event 1 has no secondaries: its voxel stays zero in stream 2
        assert float(np.abs(s2[:, 8, 8, 10]).sum()) == 0.0
        assert qc["n_secondary_rows"] == 3 and qc["n_secondary_detected"] == 2
        assert qc["n_sec_photon"] == 1 and qc["n_sec_photon_detected"] == 0

    def test_stream2_with_every_photon_converting(self):
        _, s2, qc = voxelize.featurize_window(_synthetic_hits(), photon_conversion_prob=1.0)
        v = (10, 10, 9)
        base3 = 6 * 3
        assert s2[base3 + 1][v] == 1.0            # plane 3 gamma count
        assert s2[base3 + 3][v] == pytest.approx(12.0)  # plane 3 edep sum
        assert s2[base3 + 4][v] == pytest.approx(10.0)  # sigma_xy (x: 10,30)
        assert s2[base3 + 5][v] == pytest.approx(1.0)   # sigma_t (t: 30,32)
        assert s2[38][v] == pytest.approx(14.0 / 0.12)
        assert s2[39][v] == pytest.approx(3.0)
        assert qc["n_sec_photon_detected"] == 1

    def test_detector_response_rule(self):
        df = _synthetic_hits()
        extra = []
        for pdg, ekin in ((12, 30.0), (-14, 30.0), (2112, 50.0), (2212, 40.0), (-211, 0.4),
                          (1000020040, 8.0)):
            r = _secondary_row(0, 5, pdg, 0.0, 0.0, 1.0, 34.0)
            r["ekin_MeV"] = ekin
            r["track_id"] = 10 + len(extra)
            extra.append(r)
        df = pd.concat([df, pd.DataFrame(extra)[HIT_COLUMNS]], ignore_index=True)
        sec, c = voxelize.detected_secondaries(df)
        # kept: e- (10 MeV), e+ (4 MeV), proton, alpha; dropped: photon, 2 neutrinos,
        # neutron, the 0.4 MeV pion
        assert sorted(sec["pdg"]) == [-11, 11, 2212, 1000020040]
        assert c == {"n_secondary_rows": 9, "n_secondary_detected": 4, "n_sec_neutrino": 2,
                     "n_sec_photon": 1, "n_sec_photon_detected": 0,
                     "n_sec_neutral_other": 1, "n_sec_charged_below_threshold": 1}
        # threshold scan: 0.5 MeV lets nothing more in here, 5 MeV drops the e+ (4 MeV)
        assert voxelize.detected_secondaries(df, 0.3)[1]["n_secondary_detected"] == 5
        assert voxelize.detected_secondaries(df, 5.0)[1]["n_secondary_detected"] == 3
        # neutrinos never count, whatever the knobs
        sec_all, _ = voxelize.detected_secondaries(df, 0.0, 1.0)
        assert not set(sec_all["pdg"].abs()) & {12, 14, 16}
        assert 2112 not in set(sec_all["pdg"])

    def test_photon_conversion_draw_is_reproducible_and_near_p(self):
        n = 20000
        df = pd.DataFrame({
            "event_id": np.arange(n), "plane_id": 3, "track_id": 2, "parent_id": 1, "pdg": 22,
            "is_primary": 0, "x_mm": 0.0, "y_mm": 0.0, "z_mm": -600.0, "px_MeV": 0.0,
            "py_MeV": 0.0, "pz_MeV": -5.0, "ekin_MeV": 5.0, "edep_MeV": 0.0, "t_ns": 1.0})
        a, ca = voxelize.detected_secondaries(df, 1.0, 0.1)
        b, _ = voxelize.detected_secondaries(df.sample(frac=1.0, random_state=1), 1.0, 0.1)
        assert sorted(a["event_id"]) == sorted(b["event_id"])
        assert abs(ca["n_sec_photon_detected"] / n - 0.1) < 0.01


# -----------------------------------------------------------------------------
# dataset discovery + end-to-end mini-run
# -----------------------------------------------------------------------------

def _write_scene(scenes_dir, traj, step):
    sid = f"{traj}_t{step:02d}"
    scene = {
        "schema_version": "0.1.0",
        "meta": {
            "trajectory_id": traj, "scene_id": sid, "t_days": 365.0 * step,
            "step_index": step, "seed": 1, "degradation_kind": "corrosion",
            "notes": "test fixture",
        },
        "world": {"block_half_mm": 500.0, "material": "CONCRETE",
                  "moisture_saturation": 0.0, "chloride_front_mm": 0.0},
        "rebar": [],
        "defects": [],
    }
    (scenes_dir / f"{sid}.json").write_text(json.dumps(scene, indent=1))
    labels = np.zeros((20, 20, 20), dtype=np.uint8)
    change = np.zeros((20, 20, 20), dtype=np.uint8)
    frac = np.zeros((20, 20, 20), dtype=np.float32)
    if step == 0:
        labels[0, 0, 0] = 5
    else:
        frac[1, 1, 1] = 0.25
        change[1, 1, 1] = 1
    np.savez(
        scenes_dir / f"{sid}_gt.npz",
        labels=labels, change_from_prev=change, frac_degraded=frac,
    )
    return sid


class MockSceneLike:
    """Synthetic Scene-like object: only material_at, like Agent B's Scene."""

    def material_at(self, x: float, y: float, z: float) -> str:
        return "CONCRETE" if abs(z) <= BLOCK_HALF_MM else "AIR"


@pytest.fixture(scope="module")
def mini_campaign(tmp_path_factory):
    """2-step trajectory, 1 window each, 500 muons via the scalar mock scene."""
    root = tmp_path_factory.mktemp("mini")
    scenes_dir = root / "scenes"
    hits_dir = root / "hits"
    out_dir = root / "datasets"
    scenes_dir.mkdir()
    sids = [_write_scene(scenes_dir, "traj_0001", s) for s in (0, 1)]
    (scenes_dir / "campaign_manifest.json").write_text(json.dumps({
        "schema_version": "0.1.0",
        "trajectories": [{
            "trajectory_id": "traj_0001",
            "scenes": [{"scene_id": s, "step_index": i} for i, s in enumerate(sids)],
        }],
    }))
    mock = MockSceneLike()
    for sid in sids:
        engine.simulate_scene(
            scenes_dir / f"{sid}.json",
            hits_dir,
            n_muons=500,
            n_windows=1,
            seed=4242,
            generator="gaisser_plane",
            material_fn=mock.material_at,  # scalar-name adapter path
        )
    return root, scenes_dir, hits_dir, out_dir


class TestDatasetEndToEnd:
    def test_discovery_from_manifest(self, mini_campaign):
        _, scenes_dir, hits_dir, _ = mini_campaign
        camp = dataset.discover_campaign(scenes_dir, hits_dir)
        assert list(camp) == ["traj_0001"]
        steps = camp["traj_0001"]
        assert [s.step_index for s in steps] == [0, 1]
        assert all(len(s.windows) == 1 for s in steps)
        assert all(s.gt_path is not None for s in steps)

    def test_discovery_fallback_scene_meta(self, mini_campaign, tmp_path):
        _, scenes_dir, hits_dir, _ = mini_campaign
        # copy scene jsons without the manifest -> meta-block fallback
        alt = tmp_path / "scenes_nomanifest"
        alt.mkdir()
        for p in scenes_dir.glob("*.json"):
            if p.name != "campaign_manifest.json":
                (alt / p.name).write_text(p.read_text())
        camp = dataset.discover_campaign(alt, hits_dir)
        assert [s.scene_id for s in camp["traj_0001"]] == [
            "traj_0001_t00", "traj_0001_t01",
        ]

    def test_discovery_fallback_hit_filenames(self, mini_campaign, tmp_path):
        _, _, hits_dir, _ = mini_campaign
        empty_scenes = tmp_path / "empty_scenes"
        empty_scenes.mkdir()
        camp = dataset.discover_campaign(empty_scenes, hits_dir)
        assert [s.scene_id for s in camp["traj_0001"]] == [
            "traj_0001_t00", "traj_0001_t01",
        ]

    def test_featurize_cli_builds_h5(self, mini_campaign):
        root, scenes_dir, hits_dir, out_dir = mini_campaign
        cfg = root / "campaign.yaml"
        cfg.write_text("campaign:\n  name: mini\n  seed: 4242\n")
        rc = featurize_main([
            "--scenes", str(scenes_dir), "--hits", str(hits_dir),
            "--out", str(out_dir), "--config", str(cfg),
        ])
        assert rc == 0
        h5_path = out_dir / "traj_0001.h5"
        assert h5_path.exists()

        with h5py.File(h5_path, "r") as h5:
            s1 = h5["features_s1"]
            s2 = h5["features_s2"]
            assert s1.shape == (2, 1, 9, 20, 20, 20) and s1.dtype == np.float32
            assert s2.shape == (2, 1, 40, 20, 20, 20) and s2.dtype == np.float32
            assert s1.compression == "gzip" and s2.compression == "gzip"
            assert h5["labels"].shape == (2, 20, 20, 20)
            assert h5["labels"].dtype == np.uint8
            assert h5["labels"][0, 0, 0, 0] == 5
            assert h5["change"][1, 1, 1, 1] == 1
            assert h5["frac"][1, 1, 1, 1] == pytest.approx(0.25)
            assert h5.attrs["schema_version"] == "0.1.0"
            assert h5.attrs["engine"] == "fastsim"
            assert h5.attrs["trajectory_id"] == "traj_0001"
            cfg_snap = json.loads(h5.attrs["config"])
            assert cfg_snap["campaign"]["seed"] == 4242
            seeds = json.loads(h5.attrs["seeds"])
            assert seeds["traj_0001_t00_w000"] == 4242
            qc = json.loads(h5.attrs["qc"])
            counts = np.asarray(s1)[:, :, 8]
            # some events must survive the 6-plane + PoCA-in-block cuts, and the
            # count channel must tally exactly with the QC bookkeeping
            total = counts.sum()
            assert total > 0
            assert total == sum(v["n_accepted"] for v in qc.values())
            # layout 2 (prompt A step 3): exposure and state metadata
            assert h5.attrs["h5_layout_version"] == 2
            assert h5.attrs["secondary_ekin_min_mev"] == 1.0
            assert h5.attrs["photon_conversion_prob"] == 0.0
            assert h5["window/n_primaries"].shape == (2, 1)
            assert h5["window/seed"][0, 0] == 4242
            assert h5["window/n_six_plane"][0, 0] == qc["traj_0001_t00_w000"]["n_fitted"]
            assert list(h5["state/step_index"][:]) == [0, 1]

    def test_window_count_mismatch_raises(self, mini_campaign, tmp_path):
        _, scenes_dir, hits_dir, _ = mini_campaign
        broken = tmp_path / "hits_broken"
        broken.mkdir()
        for p in hits_dir.glob("hits_*"):
            (broken / p.name).write_bytes(p.read_bytes())
        # add an extra window for step 0 only
        src = broken / "hits_traj_0001_t00_w000.csv.gz"
        (broken / "hits_traj_0001_t00_w001.csv.gz").write_bytes(src.read_bytes())
        camp = dataset.discover_campaign(scenes_dir, broken)
        with pytest.raises(ValueError, match="inconsistent window counts"):
            dataset.build_trajectory_h5("traj_0001", camp["traj_0001"], tmp_path)


# -----------------------------------------------------------------------------
# layout 2: exposure, state and trajectory metadata (prompt A step 3)
# -----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def real_mini(tmp_path_factory):
    """genscenes -> fast engine -> featurize on 2 trajectories x 3 states x 2 windows."""
    import yaml
    from vega4d.fastsim.cli import main as simulate
    from vega4d.scenes.cli import main as genscenes

    root = tmp_path_factory.mktemp("real_mini")
    cfg = {"schema_version": "0.1.0",
           "campaign": {"name": "m", "seed": 3, "n_trajectories": 2, "steps_per_trajectory": 3,
                        "t_span_days": 3650, "degradation_kinds": ["corrosion", "healthy"]},
           "windows": {"per_step": 2, "muons_per_window": 3000},
           "features": {"secondary_ekin_min_mev": 2.0}}
    (root / "c.yaml").write_text(yaml.safe_dump(cfg))
    s, h, d = root / "scenes", root / "hits", root / "ds"
    assert genscenes(["--config", str(root / "c.yaml"), "--out", str(s)]) == 0
    assert simulate(["--scenes", str(s), "--out", str(h), "--config", str(root / "c.yaml")]) == 0
    assert featurize_main(["--scenes", str(s), "--hits", str(h), "--out", str(d),
                           "--config", str(root / "c.yaml")]) == 0
    return root, s, h, d


class TestLayout2Metadata:
    def test_round_trip(self, real_mini):
        root, s, h, d = real_mini
        r = dataset.read_trajectory_h5(d / "traj_0001.h5")
        a, w, st = r["attrs"], r["window"], r["state"]
        man = json.loads((s / "campaign_manifest.json").read_text())["trajectories"][0]
        assert a["degradation_kind"] == "corrosion" and a["trajectory_id"] == "traj_0001"
        assert a["kinetics"] == man["kinetics"] and a["kinetics"]["icorr_uA_cm2"] > 0
        assert a["world_material"] == "CONCRETE"
        assert a["onset_days"] == man["onset_days"]
        assert a["t_onset_days"] == man["t_onset_days"]
        assert a["onset_step"] == (-1 if man["onset_step"] is None else man["onset_step"])
        assert a["engine"] == "fastsim" and a["site_normalisation"] == 1.0
        assert a["flux_window_per_cm2_min"] == pytest.approx(0.76826, rel=1e-4)
        assert a["thrown_per_day"] == pytest.approx(6.372e7, rel=1e-3)
        assert a["secondary_ekin_min_mev"] == 2.0     # from the config's features: block
        assert a["has_gtx"] is True
        assert st["t_days"].tolist() == [0.0, 1825.0, 3650.0]
        assert st["step_index"].tolist() == [0, 1, 2]
        assert st["scene_id"].tolist() == [f"traj_0001_t0{i}" for i in range(3)]
        assert w["n_primaries"].tolist() == [[3000, 3000]] * 3
        assert np.allclose(w["livetime_days"], 3000 / a["thrown_per_day"], rtol=1e-9)
        assert st["livetime_days"] == pytest.approx(w["livetime_days"].sum(axis=1))
        # the fast engine's sidecar seed is the campaign seed; its stream is
        # (seed, crc32(scene_id), window), so state and window complete the key
        assert set(w["seed"].ravel().tolist()) == {3}
        assert all(n == {} for n in w["nuisance"].ravel())
        assert (w["n_six_plane"] > 0).all() and (w["n_six_plane"] >= w["n_accepted"]).all()
        with h5py.File(d / "traj_0001.h5") as f:
            assert np.array_equal(f["features_s1"][:, :, 8].sum(axis=(2, 3, 4)), w["n_accepted"])
            for k in dataset.GTX_DATASETS:
                assert f[k].shape == (3, 20, 20, 20)
            assert not f["change_since_t0"][0].any()
        healthy = dataset.read_trajectory_h5(d / "traj_0002.h5")["attrs"]
        assert np.isnan(healthy["t_onset_days"]) and healthy["onset_step"] == -1

    def test_partial_trajectory_and_trajectories_without_hits(self, real_mini, tmp_path):
        root, s, h, _ = real_mini
        part = tmp_path / "hits"
        part.mkdir()
        for p in h.glob("hits_traj_0001_t0[02]_w*"):
            (part / p.name).write_bytes(p.read_bytes())
        paths = dataset.build_all(s, part, tmp_path / "ds")
        assert [p.name for p in paths] == ["traj_0001.h5"]      # traj_0002 has no hits
        r = dataset.read_trajectory_h5(paths[0])
        assert r["state"]["step_index"].tolist() == [0, 2]
        assert r["shapes"]["features_s1"][:2] == (2, 2)

    def test_mixed_run_settings_are_refused(self, real_mini, tmp_path):
        root, s, h, _ = real_mini
        mixed = tmp_path / "hits"
        mixed.mkdir()
        for p in h.glob("hits_traj_0001_*"):
            (mixed / p.name).write_bytes(p.read_bytes())
        m = mixed / "hits_traj_0001_t01_w001.meta.json"
        meta = json.loads(m.read_text())
        meta["engine"] = "geant4"
        m.write_text(json.dumps(meta))
        with pytest.raises(ValueError, match="disagree on 'engine'"):
            dataset.build_all(s, mixed, tmp_path / "ds")

    def test_cli_response_override(self, real_mini, tmp_path):
        root, s, h, _ = real_mini
        assert featurize_main(["--scenes", str(s), "--hits", str(h), "--out", str(tmp_path),
                               "--secondary-ekin-min-mev", "0.5",
                               "--photon-conversion-prob", "0.25"]) == 0
        a = dataset.read_trajectory_h5(tmp_path / "traj_0001.h5")["attrs"]
        assert a["secondary_ekin_min_mev"] == 0.5 and a["photon_conversion_prob"] == 0.25
