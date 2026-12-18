"""Campaign runner: plan, streaming featurisation, resume, clean stop, probe
(prompt B (a) and the Phase A runner)."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import pytest
import yaml

from vega4d.campaign import runner as R
from vega4d.campaign.plan import load_plan, window_seed
from vega4d.campaign.stream import featurize_gz_stream, qc_event_mask
from vega4d.fastsim.cli import main as simulate
from vega4d.features.cli import main as featurize
from vega4d.features.dataset import read_trajectory_h5, within_state_aggregates
from vega4d.features.voxelize import WindowAccumulator, featurize_window
from vega4d.scenes.cli import main as genscenes

REPO = Path(__file__).resolve().parents[1]
G4_BIN = REPO / "sim" / "build" / "vega4d_sim"
needs_g4 = pytest.mark.skipif(
    not G4_BIN.exists() or shutil.which("geant4-config") is None,
    reason="sim/build/vega4d_sim or Geant4 not available")


@pytest.fixture(scope="module")
def mini(tmp_path_factory):
    root = tmp_path_factory.mktemp("camp")
    cfg = {"schema_version": "0.1.0",
           "campaign": {"name": "m", "seed": 31, "n_trajectories": 3, "steps_per_trajectory": 3,
                        "t_span_days": 3650,
                        "degradation_kinds": ["delamination", "healthy", "honeycomb_static"]},
           "windows": {"per_step": 2, "muons_per_window": 3000}}
    (root / "c.yaml").write_text(yaml.safe_dump(cfg))
    assert genscenes(["--config", str(root / "c.yaml"), "--out", str(root / "scenes")]) == 0
    return root


def _h5_equal(a: Path, b: Path, skip_attrs=("config", "qc")):
    """Every dataset bit-identical, every attr equal (wall clock aside)."""
    with h5py.File(a) as fa, h5py.File(b) as fb:
        names_a, names_b = [], []
        fa.visit(names_a.append)
        fb.visit(names_b.append)
        assert sorted(names_a) == sorted(names_b)
        for n in names_a:
            if isinstance(fa[n], h5py.Dataset) and n != "window/wall_seconds":
                x, y = fa[n][()], fb[n][()]
                assert x.dtype == y.dtype and x.shape == y.shape, n
                assert np.array_equal(x, y, equal_nan=x.dtype.kind == "f"), n
        assert set(fa.attrs) == set(fb.attrs)
        for k in fa.attrs:
            if k in skip_attrs:
                continue
            va, vb = fa.attrs[k], fb.attrs[k]
            if isinstance(va, float) and np.isnan(va):
                assert np.isnan(vb), k
            else:
                assert va == vb, k
        qa, qb = json.loads(fa.attrs["qc"]), json.loads(fb.attrs["qc"])
        assert qa == qb


# ----------------------------------------------------------------------------- stream

def test_stream_equals_whole_file_and_qc_sample_is_complete_events(mini, tmp_path):
    hits = tmp_path / "hits"
    assert simulate(["--scenes", str(mini / "scenes" / "traj_0001_t02.json"), "--out", str(hits),
                     "--muons", "6000", "--seed", "4"]) == 0
    f = hits / "hits_traj_0001_t02_w000.csv.gz"
    s1, s2, qc = featurize_window(f)
    raw = f.read_bytes()
    full = pd.read_csv(f)
    for block in (4096, 1 << 15, 1 << 25):
        acc = WindowAccumulator()
        st = featurize_gz_stream((raw[i:i + 3000] for i in range(0, len(raw), 3000)), acc,
                                 qc_path=tmp_path / f"qc{block}.csv.gz", qc_fraction=0.05,
                                 seed=9, block_bytes=block)
        a1, a2, q = acc.finalize()
        assert np.array_equal(a1, s1) and np.array_equal(a2, s2) and q == qc
        assert st.rows == len(full)
        sample = pd.read_csv(tmp_path / f"qc{block}.csv.gz")
        want = full[qc_event_mask(full["event_id"].to_numpy(), 9, 0.05)]
        assert len(sample) == len(want) > 0
        assert np.array_equal(sample["event_id"].to_numpy(), want["event_id"].to_numpy())
        frac = sample["event_id"].nunique() / full["event_id"].nunique()
        assert 0.02 < frac < 0.09
    # the sample is the same for a given seed, different for another
    assert qc_event_mask(np.arange(1000), 9, 0.05).sum() == qc_event_mask(np.arange(1000), 9, 0.05).sum()
    assert not np.array_equal(qc_event_mask(np.arange(1000), 9, 0.05),
                              qc_event_mask(np.arange(1000), 10, 0.05))


def test_stream_refuses_unordered_and_truncated_input():
    head = b"event_id,plane_id,track_id,parent_id,pdg,is_primary,x_mm,y_mm,z_mm,px_MeV,py_MeV,pz_MeV,ekin_MeV,edep_MeV,t_ns\n"
    row = lambda e: f"{e},0,1,0,13,1,0,0,800,0,0,-1000,1000,0.1,0\n".encode()  # noqa: E731
    import gzip
    with pytest.raises(ValueError, match="event order"):
        featurize_gz_stream([gzip.compress(head + row(5) + row(3))], WindowAccumulator())
    with pytest.raises(ValueError, match="truncated"):
        featurize_gz_stream([gzip.compress(head + row(1) + b"2,0,1")], WindowAccumulator())


def test_within_state_aggregates_pool_by_count():
    rng = np.random.default_rng(0)
    s1 = rng.random((2, 5, 9, 20, 20, 20)).astype(np.float32)
    s1[:, :, 8] = rng.integers(0, 4, size=(2, 5, 20, 20, 20))
    s2 = rng.random((2, 5, 40, 20, 20, 20)).astype(np.float32)
    a1, a2, levels = within_state_aggregates(s1, s2)
    assert levels == [1, 2, 4, 5] and a1.shape == (2, 4, 9, 20, 20, 20)
    assert np.array_equal(a1[:, 0, 8], s1[:, 0, 8])
    c = s1[:, :, 8].astype(np.float64)
    want = (s2[:, :4, 3].astype(np.float64) * c[:, :4]).sum(1) / np.where(c[:, :4].sum(1) > 0, c[:, :4].sum(1), 1)
    assert np.allclose(a2[:, 2, 3], want, rtol=1e-6, atol=1e-7)
    assert np.array_equal(a1[:, 3, 8], c.sum(1).astype(np.float32))


# ----------------------------------------------------------------------------- plan

def _campaign_yaml(mini, root, **extra):
    cfg = {"campaign": {"name": "t", "seed": 77}, "engine": "fastsim",
           "output": {"root": str(root)},
           "paths": {"scenes": str(mini / "scenes")},
           "blocks": [
               {"name": "deep", "trajectories": ["traj_0001"], "states": [0, "onset"],
                "windows": 3, "muons_per_window": 3000},
               {"name": "slice", "trajectories": ["traj_0001", "traj_0002", "traj_0003"],
                "states": "all", "windows": 2, "muons_per_window": 3000, "last": ["traj_0003"]},
               {"name": "like_deep", "trajectories": ["traj_0002"], "states_from": "deep",
                "windows": 3, "muons_per_window": 3000},
           ]}
    cfg.update(extra)
    p = Path(root).parent / f"{Path(root).name}.yaml"
    p.write_text(yaml.safe_dump(cfg))
    return p


def test_plan_order_seeds_and_shared_windows(mini, tmp_path):
    plan = load_plan(_campaign_yaml(mini, tmp_path / "out"))
    man = json.loads((mini / "scenes" / "campaign_manifest.json").read_text())
    onset = man["trajectories"][0]["onset_step"]
    deep, sl, like = plan.blocks
    assert [s for s, _, _ in deep.groups["traj_0001"]] == sorted({0, onset})
    assert [s for s, _, _ in like.groups["traj_0002"]] == sorted({0, onset})   # states_from
    # state-major across kinds, the `last:` trajectory after everything else
    assert sl.scene_order == ["traj_0001_t00", "traj_0002_t00", "traj_0001_t01", "traj_0002_t01",
                              "traj_0001_t02", "traj_0002_t02",
                              "traj_0003_t00", "traj_0003_t01", "traj_0003_t02"]
    # windows 0-1 of the deep scenes are shared with the slice, not simulated twice
    keys = [t.key for t in plan.tasks]
    assert len(keys) == len(set(keys)) == 2 * 3 + (9 * 2 - 2 * 2) + (2 * 3 - 2 * 2)
    assert [t.block for t in plan.tasks[:6]] == ["deep"] * 6
    # seeds: a function of (campaign seed, scene, window) only
    t = plan.tasks[0]
    assert t.seed == window_seed(77, t.scene_id, t.window) and 0 < t.seed < 2 ** 31
    assert len({x.seed for x in plan.tasks}) == len(plan.tasks)
    assert window_seed(77, "traj_0001_t00", 0) != window_seed(78, "traj_0001_t00", 0)
    again = load_plan(_campaign_yaml(mini, tmp_path / "out"))
    assert [x.seed for x in again.tasks] == [x.seed for x in plan.tasks]


def test_disk_check_refuses_under_twice_the_estimate(mini, tmp_path, monkeypatch, capsys):
    plan = load_plan(_campaign_yaml(mini, tmp_path / "out"))
    est = R.disk_estimate(plan, plan.tasks)
    assert est["total"] > len(plan.tasks) * 1e6
    monkeypatch.setattr(R.shutil, "disk_usage",
                        lambda p: type("U", (), {"free": 1.5 * est["total"]})())
    assert R.run(plan, 1, REPO) == 3
    assert "REFUSED" in capsys.readouterr().out
    assert not list((tmp_path / "out").glob("features/*/*.done"))


# ----------------------------------------------------------------------------- fast engine

def test_features_only_is_identical_to_the_hits_path(mini, tmp_path):
    """Prompt B (a): same tensors, labels and exposure attrs as simulate -> featurize."""
    hits, ds = tmp_path / "hits", tmp_path / "ds"
    assert simulate(["--scenes", str(mini / "scenes"), "--out", str(hits),
                     "--config", str(mini / "c.yaml")]) == 0
    assert featurize(["--scenes", str(mini / "scenes"), "--hits", str(hits), "--out", str(ds)]) == 0
    run = tmp_path / "run"
    assert simulate(["--engine", "fastsim", "--scenes", str(mini / "scenes"), "--out", str(run),
                     "--config", str(mini / "c.yaml"), "--features-only", "--keep-hits", "0.05",
                     "--jobs", "2"]) == 0
    for tid in ("traj_0001", "traj_0002", "traj_0003"):
        _h5_equal(ds / f"{tid}.h5", run / "datasets" / "run" / f"{tid}.h5")
    r = read_trajectory_h5(run / "datasets" / "run" / "traj_0001.h5")
    assert r["shapes"]["features_s1"] == (3, 2, 9, 20, 20, 20)        # [K, 49] per scene: 9 + 40
    assert r["shapes"]["agg/features_s2"] == (3, 2, 40, 20, 20, 20)
    assert r["window"]["n_primaries"].tolist() == [[3000, 3000]] * 3
    assert r["attrs"]["degradation_kind"] == "delamination" and r["attrs"]["has_gtx"]
    # hits are not kept, only the QC sample: complete events, about 5 %
    assert {p.parent.parent.name for p in run.rglob("hits_*_w*.csv.gz")} == {"hits_qc"}
    qc = sorted((run / "hits_qc" / "fastsim").glob("hits_*.csv.gz"))
    assert len(qc) == 18
    full = pd.read_csv(hits / qc[0].name)
    sample = pd.read_csv(qc[0])
    assert 0 < sample["event_id"].nunique() < 0.12 * full["event_id"].nunique()
    kept = full[full["event_id"].isin(sample["event_id"])]
    assert len(kept) == len(sample)
    assert json.loads(qc[0].with_name(qc[0].name.replace(".csv.gz", ".meta.json")).read_text())["qc_fraction"] == 0.05
    assert not (run / "tmp").exists()


def test_resume_runs_only_what_is_missing_and_is_deterministic(mini, tmp_path, capsys):
    y = _campaign_yaml(mini, tmp_path / "a")
    args = ["--campaign", str(y), "--features-only", "--keep-hits", "0", "--jobs", "2"]
    assert simulate(args + ["--max-windows", "5"]) == 0
    plan = load_plan(y)
    done = sorted(p.name for p in (tmp_path / "a" / "features" / "fastsim").glob("*.done"))
    assert len(done) == 5 and len(R.pending_tasks(plan)) == len(plan.tasks) - 5
    assert not (tmp_path / "a" / "datasets" / "slice").exists()        # block not complete yet
    before = {p.name: p.stat().st_mtime_ns for p in (tmp_path / "a" / "features" / "fastsim").glob("*.npz")}
    capsys.readouterr()
    assert simulate(args + ["--resume"]) == 0
    out = capsys.readouterr().out
    assert f"{len(plan.tasks)} windows in the plan, 5 done, {len(plan.tasks) - 5} to run" in out
    after = {p.name: p.stat().st_mtime_ns for p in (tmp_path / "a" / "features" / "fastsim").glob("*.npz")}
    assert all(after[k] == v for k, v in before.items())               # finished windows untouched
    assert R.pending_tasks(plan) == []
    for b in ("deep", "slice", "like_deep"):
        assert list((tmp_path / "a" / "datasets" / b).glob("*.h5"))
    deep = read_trajectory_h5(tmp_path / "a" / "datasets" / "deep" / "traj_0001.h5")
    assert deep["shapes"]["features_s1"][:2] == (2, 3) and deep["attrs"]["has_burn_in"]
    # a second, uninterrupted run gives byte-identical feature tensors and seeds
    y2 = _campaign_yaml(mini, tmp_path / "b")
    assert simulate(["--campaign", str(y2), "--features-only", "--keep-hits", "0", "--jobs", "3"]) == 0
    for p in (tmp_path / "a" / "features" / "fastsim").glob("*.npz"):
        a1, a2, ra = R.read_features(tmp_path, p)
        b1, b2, rb = R.read_features(tmp_path, tmp_path / "b" / "features" / "fastsim" / p.name)
        assert np.array_equal(a1, b1) and np.array_equal(a2, b2) and ra["qc"] == rb["qc"]
    _h5_equal(tmp_path / "a" / "datasets" / "slice" / "traj_0002.h5",
              tmp_path / "b" / "datasets" / "slice" / "traj_0002.h5")
    # the slice shares windows 0-1 with the deep pair: same tensors in both files
    with h5py.File(tmp_path / "a" / "datasets" / "deep" / "traj_0001.h5") as d, \
            h5py.File(tmp_path / "a" / "datasets" / "slice" / "traj_0001.h5") as s:
        assert np.array_equal(d["features_s1"][0, :2], s["features_s1"][0])


def test_labels_are_attached_at_assembly_not_baked(mini, tmp_path):
    y = _campaign_yaml(mini, tmp_path / "a")
    assert simulate(["--campaign", str(y), "--features-only", "--keep-hits", "0"]) == 0
    feat = next((tmp_path / "a" / "features" / "fastsim").glob("*.npz"))
    with np.load(feat) as z:
        assert set(z.files) == {"s1", "s2", "record"}                  # no label of any kind
    # change a gt file, re-assemble without simulating: the h5 follows the gt
    scenes2 = tmp_path / "scenes2"
    shutil.copytree(mini / "scenes", scenes2)
    gt = scenes2 / "traj_0002_t01_gt.npz"
    with np.load(gt) as z:
        arrays = {k: z[k].copy() for k in z.files}
    arrays["labels"][3, 4, 5] = 7
    np.savez_compressed(gt, **arrays)
    cfg = yaml.safe_load(y.read_text())
    cfg["paths"]["scenes"] = str(scenes2)
    y.write_text(yaml.safe_dump(cfg))
    stamp = feat.stat().st_mtime_ns
    assert simulate(["--campaign", str(y), "--assemble-only"]) == 0
    assert feat.stat().st_mtime_ns == stamp
    with h5py.File(tmp_path / "a" / "datasets" / "slice" / "traj_0002.h5") as h:
        assert h["labels"][1, 3, 4, 5] == 7


# ----------------------------------------------------------------------------- Geant4

def _g4_yaml(tmp_path, root, n=4000, keep=1.0, windows=2, scenes=("traj_0001_t00", "traj_0002_t11")):
    data = REPO / "data_full" / "scenes"
    cfg = {"campaign": {"name": "g", "seed": 5}, "engine": "geant4",
           "geant4": {"binary": str(G4_BIN)}, "output": {"root": str(root), "keep_hits": keep},
           "blocks": [{"name": "b", "scenes_dir": str(data), "scenes": list(scenes),
                       "windows": windows, "muons_per_window": n}]}
    p = tmp_path / f"{Path(root).name}.yaml"
    p.write_text(yaml.safe_dump(cfg))
    return p


@needs_g4
@pytest.mark.skipif(not (REPO / "data_full" / "scenes").is_dir(), reason="data_full/scenes absent")
def test_geant4_stream_equals_binary_then_featurize(tmp_path):
    y = _g4_yaml(tmp_path, tmp_path / "run")
    assert simulate(["--engine", "geant4", "--campaign", str(y), "--jobs", "2"]) == 0
    plan = load_plan(y)
    env = R.geant4_env()
    for t in plan.tasks:
        direct = tmp_path / "direct" / f"hits_{t.name}.csv.gz"
        direct.parent.mkdir(exist_ok=True)
        r = subprocess.run([str(G4_BIN), "--scene", t.scene_path, "--out", str(direct),
                            "--nmuons", str(t.n_muons), "--seed", str(t.seed)],
                           capture_output=True, env=env)
        assert r.returncode == 0
        kept = tmp_path / "run" / "hits_qc" / t.tag / direct.name
        assert kept.read_bytes() == direct.read_bytes()                # keep_hits 1.0: the engine's file
        s1, s2, qc = featurize_window(direct)
        f1, f2, rec = R.read_features(tmp_path / "run", t)
        assert np.array_equal(f1, s1) and np.array_equal(f2, s2) and rec["qc"] == qc
        assert rec["seed"] == t.seed and rec["n_primaries"] == 4000
        assert rec["run"]["production_cut_mm"] == 0.1 and rec["run"]["physics_list"] == "FTFP_BERT"
        assert rec["livetime_days"] == pytest.approx(4000 / 63722355.0, rel=1e-6)
    assert t.tag == "g4_cut0.1_em0"
    h5s = sorted((tmp_path / "run" / "datasets" / "b").glob("*.h5"))
    assert [p.name for p in h5s] == ["traj_0001.h5", "traj_0002.h5"]
    assert not (tmp_path / "run" / "tmp").exists()


@needs_g4
@pytest.mark.skipif(not (REPO / "data_full" / "scenes").is_dir(), reason="data_full/scenes absent")
def test_geant4_clean_stop_then_resume_and_probe(tmp_path):
    y = _g4_yaml(tmp_path, tmp_path / "run", n=150_000, keep=0.01, windows=3)
    cmd = [sys.executable, "-m", "vega4d.fastsim.cli", "--engine", "geant4", "--campaign", str(y),
           "--jobs", "2", "--features-only", "--resume"]
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env=env, cwd=str(REPO))
    root = tmp_path / "run"
    t0 = time.time()
    while time.time() - t0 < 120 and not list(root.glob("features/*/*.done")):
        time.sleep(0.25)
    assert list(root.glob("features/*/*.done")), "no window finished within 120 s"
    proc.send_signal(signal.SIGINT)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 130, out
    assert "stopped cleanly" in out
    done = sorted(root.glob("features/*/*.done"))
    assert 1 <= len(done) < 6
    assert not (root / "tmp").exists()                                 # no pipes, no partial files
    assert len(list(root.glob("features/*/*.npz"))) == len(done)       # no feature file without a marker
    assert not list(root.rglob("*.part")) and not list(root.rglob("*.tmp*"))
    assert len(list(root.glob("hits_qc/*/*.csv.gz"))) == len(done)
    assert subprocess.run(["pgrep", "-f", str(root)], capture_output=True).stdout == b""  # no orphan sim

    # probe: runs, reports, saves nothing
    plan = load_plan(y)
    res = R.probe(plan, 2, 6.0, REPO)
    assert res["rate_total"] > 2000 and res["pending_windows"] == 6 - len(done)
    assert np.isfinite(res["eta_seconds"]) and not res["failed"]
    assert sorted(root.glob("features/*/*.done")) == done and not (root / "tmp").exists()

    r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(REPO))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"6 windows in the plan, {len(done)} done, {6 - len(done)} to run" in r.stdout
    assert len(list(root.glob("features/*/*.done"))) == 6
    # the QC sample holds complete events, about 1 %
    s = pd.read_csv(next(root.glob("hits_qc/*/*.csv.gz")))
    assert 0.003 < s["event_id"].nunique() / 150_000 * (150_000 / 39_000) < 0.03


def test_geometry_warnings_fail_a_window_but_passed_checks_do_not(tmp_path):
    ok = tmp_path / "ok.log"
    ok.write_text("Checking overlaps for volume Bar0_Seg0_Steel:0 (G4Tubs) ... OK! \nvega4d_sim: event 100\n")
    assert R.geometry_warnings(ok) == []
    bad = tmp_path / "bad.log"
    bad.write_text("Checking overlaps for volume X:0 (G4Box) ...\n"
                   "-------- WWWW ------- G4Exception-START -------- WWWW -------\n"
                   "      Overlap is detected for volume X:0 (G4Box)\n"
                   "*** G4Exception : GeomNav1002\n")
    assert len(R.geometry_warnings(bad)) == 2


# ----------------------------------------------------------------------------- targeted generator

def test_targeted_generator_gets_its_own_tag_and_the_fast_engine_refuses_it(mini, tmp_path):
    from vega4d.campaign.plan import physics_tag

    g4 = {"cut_mm": 0.1, "em_option": 0}
    assert physics_tag("geant4", g4) == "g4_cut0.1_em0"
    assert physics_tag("geant4", dict(g4, generator="gaisser_plane")) == "g4_cut0.1_em0"
    assert physics_tag("geant4", dict(g4, generator="gaisser_targeted")) == "g4_cut0.1_em0_tgt"
    assert physics_tag("geant4", dict(g4, generator="gaisser_targeted_open")) == "g4_cut0.1_em0_tgtopen"
    with pytest.raises(ValueError, match="not supported"):
        physics_tag("geant4", dict(g4, generator="mono4gev_vertical"))
    y = _campaign_yaml(mini, tmp_path / "out", generator={"type": "gaisser_targeted"})
    assert all(t.tag == "fastsim" for t in load_plan(y).tasks)           # the tag is a Geant4 matter
    assert simulate(["--campaign", str(y), "--jobs", "1", "--features-only"]) == 1   # every window fails


@needs_g4
@pytest.mark.skipif(not (REPO / "data_full" / "scenes").is_dir(), reason="data_full/scenes absent")
def test_geant4_targeted_books_livetime_from_candidates(tmp_path):
    y = _g4_yaml(tmp_path, tmp_path / "run", n=20000, windows=1, scenes=("traj_0001_t00",))
    cfg = yaml.safe_load(y.read_text())
    cfg["generator"] = {"type": "gaisser_targeted"}
    y.write_text(yaml.safe_dump(cfg))
    assert simulate(["--engine", "geant4", "--campaign", str(y), "--jobs", "1"]) == 0
    (t,) = load_plan(y).tasks
    assert t.tag == "g4_cut0.1_em0_tgt" and dict(t.g4)["generator"] == "gaisser_targeted"
    meta = json.loads((tmp_path / "run" / "hits_qc" / t.tag / f"hits_{t.name}.meta.json").read_text())
    assert meta["schema_version"] == "0.2.0" and meta["generator"] == "gaisser_targeted"
    assert meta["n_candidates"] == 20000 and meta["generation_area_cm2"] == 36100
    assert 0.21 < meta["n_primaries"] / 20000 < 0.27                    # kept fraction 0.239
    per_day = 36100 * 0.768257559906 * 1440
    assert meta["thrown_per_day"] == pytest.approx(per_day, rel=1e-9)
    assert meta["equivalent_livetime_days"] == pytest.approx(20000 / per_day, rel=1e-9)
    _, _, rec = R.read_features(tmp_path / "run", t)
    assert rec["n_candidates"] == 20000 and rec["n_primaries"] == meta["n_primaries"]
    assert rec["livetime_days"] == pytest.approx(20000 / per_day, rel=1e-9)
    # every tracked primary crosses the enlarged footprints; most are six-plane
    assert rec["n_six_plane"] / rec["n_primaries"] > 0.55
    (h5p,) = (tmp_path / "run" / "datasets" / "b").glob("*.h5")
    with h5py.File(h5p, "r") as f:
        assert int(f["window/n_candidates"][0, 0]) == 20000
        assert int(f["window/n_primaries"][0, 0]) == meta["n_primaries"]
        assert f.attrs["generator"] == "gaisser_targeted" and f.attrs["generation_area_cm2"] == 36100
        assert f["window/livetime_days"][0, 0] == pytest.approx(20000 / per_day, rel=1e-9)
    # same seed, same candidates: the run is reproducible and resumable
    assert R.is_done(tmp_path / "run", t)
