"""Extended ground truth (CONTRACTS §4a; prompt A step 2)."""
from pathlib import Path

import numpy as np
import pytest
import yaml

from vega4d.scenes import degradation as dk
from vega4d.scenes import geometry
from vega4d.scenes import labels as lab
from vega4d.scenes.cli import main as genscenes
from vega4d.scenes.relabel import main as relabel
from vega4d.scenes.relabel import same_within
from vega4d.scenes.trajectories import generate_trajectory, trajectory_ground_truth

REPO = Path(__file__).resolve().parents[1]


def _traj(kind, seed=11):
    info = {}
    sc = generate_trajectory(kind, seed, kinetics_out=info)
    labels = [g[1] for g in trajectory_ground_truth(sc)]
    return sc, labels, lab.extended_ground_truth(sc, labels), info


def test_disc_rect_area_against_a_grid():
    rng = np.random.default_rng(3)
    g = np.linspace(-60.0, 60.0, 1501)
    X, Y = np.meshgrid(g, g)
    for _ in range(12):
        cx, cy = rng.uniform(-30, 30, 2)
        r = rng.uniform(5, 45)
        x0, y0 = rng.uniform(-55, 0, 2)
        x1, y1 = rng.uniform(0, 55, 2)
        m = ((X - cx) ** 2 + (Y - cy) ** 2 <= r * r) & (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
        assert lab.disc_rect_area(cx, cy, r, x0, x1, y0, y1) == pytest.approx(
            m.sum() * (g[1] - g[0]) ** 2, abs=12.0)
    assert lab.disc_rect_area(0, 0, 10, -50, 50, -50, 50) == pytest.approx(np.pi * 100)
    assert lab.disc_rect_area(0, 0, 10, 0, 50, 0, 50) == pytest.approx(np.pi * 25)
    assert lab.disc_rect_area(0, 0, 10, 20, 50, -50, 50) == 0.0


def test_volume_fractions_sum_to_one_and_hold_the_cage():
    sc, _, _, _ = _traj("healthy")
    f = lab.volume_fractions(sc[0])
    assert np.allclose(f.sum(-1), 1.0)
    steel = f[..., geometry.MATERIAL_IDS["STEEL"]].sum() * 50.0 ** 3
    assert steel == pytest.approx(49 * np.pi * 15.0 ** 2 * 1000.0, rel=1e-12)


def test_change_since_t0_is_labels_against_t0_not_an_or_of_steps():
    sc, labels, gtx, _ = _traj("moisture")
    for lbl, g in zip(labels, gtx):
        assert np.array_equal(g["change_since_t0"], (lbl != labels[0]).astype(np.uint8))
    assert gtx[0]["change_since_t0"].sum() == 0 and gtx[-1]["change_since_t0"].sum() > 0


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_corrosion_chemical_mask_starts_at_the_kinetics_onset(seed):
    sc, labels, gtx, info = _traj("corrosion", seed)
    t_init = info["onset_days"]["corrosion_initiation"]
    assert info["t_onset_days"] == t_init
    chem = [int(g["change_chemical"].sum()) for g in gtx]
    first = next(i for i, n in enumerate(chem) if n)
    assert first == info["onset_step"]
    assert sc[first].meta.t_days > t_init >= sc[first - 1].meta.t_days
    # the 5 % lattice label is kept as it was: it never sees the annulus
    assert all(g["change_since_t0"].sum() == 0 for g in gtx)
    last = gtx[-1]
    assert last["rust_frac"].max() > 0 and last["steel_loss_frac"].max() > 0
    assert last["d_zeff"].min() < 0  # iron replaced by hydrated oxide and displaced concrete
    assert np.array_equal(last["change_chemical"] > 0, last["rust_frac"] > 0)


def test_rust_fraction_matches_the_annulus_volume():
    sc, labels, gtx, info = _traj("corrosion", 2)
    k = info["kinetics"]
    t = sc[-1].meta.t_days
    rs = dk.steel_radius_at(t, 15.0, k["t_init_days"], k["icorr_uA_cm2"])
    rr = dk.rust_radius_from_volume_balance(15.0, rs, k["rv"])
    z0, z1 = k["band_z_mm"]
    want = k["n_bars"] * np.pi * (rr ** 2 - rs ** 2) * (z1 - z0)
    assert gtx[-1]["rust_frac"].astype(np.float64).sum() * 50.0 ** 3 == pytest.approx(want, rel=1e-5)


def test_healthy_has_all_zero_labels_of_every_type():
    sc, labels, gtx, info = _traj("healthy")
    assert info["t_onset_days"] is None and info["onset_step"] is None
    for g in gtx:
        for k in ("change_since_t0", "change_geometric", "change_chemical", "rust_frac",
                  "steel_loss_frac", "dvol_frac", "d_scat_density_per_cm", "d_zeff"):
            assert not g[k].any(), k


def test_onsets_per_kind():
    for kind, key in (("delamination", "delamination"), ("crack", "crack"),
                      ("moisture", "moisture")):
        sc, labels, gtx, info = _traj(kind)
        assert info["t_onset_days"] == info["onset_days"][key]
        geo = [int(g["change_geometric"].sum()) for g in gtx]
        first = next((i for i, n in enumerate(geo) if n), None)
        assert first is None or first >= info["onset_step"]
    _, _, _, info = _traj("delamination")
    assert info["onset_days"]["corrosion_initiation"] < info["onset_days"]["delamination"]


def test_scattering_density_of_plain_concrete_and_of_a_delamination():
    sc, labels, gtx, _ = _traj("delamination")
    from vega4d.physics import materials as pm
    assert gtx[0]["scat_density_per_cm"][11, 11, 10] == pytest.approx(1 / pm.get("CONCRETE").X0_cm, rel=1e-6)
    assert gtx[-1]["d_scat_density_per_cm"].min() < -0.01  # air replaces concrete


def test_label_yaml_mirrors_defaults():
    cfg = yaml.safe_load((REPO / "configs" / "labels.yaml").read_text())["labels"]
    assert cfg == lab.DEFAULT_LABEL_CONFIG
    assert lab.load_label_config(REPO / "configs" / "labels.yaml") == lab.DEFAULT_LABEL_CONFIG


def test_genscenes_writes_gtx_and_relabel_reproduces_it(tmp_path):
    cfg = {"schema_version": "0.1.0",
           "campaign": {"name": "t", "seed": 5, "n_trajectories": 3, "steps_per_trajectory": 4,
                        "t_span_days": 3650, "degradation_kinds": ["corrosion", "crack", "healthy"]}}
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(cfg))
    scenes = tmp_path / "scenes"
    assert genscenes(["--config", str(tmp_path / "c.yaml"), "--out", str(scenes)]) == 0
    import json
    man = json.loads((scenes / "campaign_manifest.json").read_text())
    tr = man["trajectories"][0]
    assert {"kinetics", "onset_days", "onset_steps", "t_onset_days", "onset_step"} <= tr.keys()
    assert tr["scenes"][0]["gtx_file"] == "traj_0001_t00_gtx.npz"
    before = {p.name: p.read_bytes() for p in scenes.iterdir() if p.is_file()}
    out = tmp_path / "ext"
    assert relabel(["--scenes", str(scenes), "--out", str(out)]) == 0
    assert {p.name: p.read_bytes() for p in scenes.iterdir() if p.is_file()} == before
    for e in tr["scenes"]:
        with np.load(scenes / e["gtx_file"]) as a, np.load(out / e["gtx_file"]) as b:
            assert set(a.files) == set(lab.GTX_KEYS) == set(b.files)
            for k in a.files:
                assert np.array_equal(a[k], b[k]), k
    lm = json.loads((out / "labels_manifest.json").read_text())
    assert lm["trajectories"][0]["t_onset_days"] == tr["t_onset_days"]
    # a scene the generator does not reproduce is refused
    p = scenes / "traj_0002_t03.json"
    d = json.loads(p.read_text()); d["defects"][0]["half_mm"][0] += 1.0
    p.write_text(json.dumps(d))
    assert relabel(["--scenes", str(scenes), "--out", str(tmp_path / "ext2")]) == 2


def test_same_within():
    assert same_within({"a": [1.0, "x"]}, {"a": [1.0 + 1e-13, "x"]})
    assert not same_within({"a": [1.0]}, {"a": [1.001]})
    assert not same_within({"a": 1}, {"b": 1})
