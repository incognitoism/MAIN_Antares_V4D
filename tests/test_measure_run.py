"""scripts/measure_run.py on a hand-built window with known answers, and
scripts/estimate_campaign.py --acceptance."""
from __future__ import annotations

import gzip
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HEADER = ("event_id,plane_id,track_id,parent_id,pdg,is_primary,x_mm,y_mm,z_mm,"
          "px_MeV,py_MeV,pz_MeV,ekin_MeV,edep_MeV,t_ns")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _row(event, plane, track=1, pdg=13, primary=1):
    return f"{event},{plane},{track},{0 if primary else 1},{pdg},{primary},0,0,0,0,0,-1000,1000,0.02,1"


@pytest.fixture()
def window(tmp_path):
    rows = []
    for ev in (0, 1, 2):                       # three six-plane primaries
        rows += [_row(ev, p) for p in range(6)]
    for ev in (3, 4):                          # two upper-only primaries
        rows += [_row(ev, p) for p in range(3)]
    rows += [_row(5, 0), _row(5, 1)]           # clipped the upper station: neither category
    rows += [_row(0, 3, track=2, pdg=11, primary=0), _row(0, 4, track=2, pdg=11, primary=0),
             _row(1, 3, track=2, pdg=22, primary=0), _row(2, 5, track=3, pdg=11, primary=0)]
    hits = tmp_path / "hits_x_w000.csv.gz"
    with gzip.open(hits, "wt") as fh:
        fh.write(HEADER + "\n" + "\n".join(rows) + "\n")
    meta = tmp_path / "hits_x_w000.meta.json"
    meta.write_text(json.dumps({"n_primaries": 100, "seed": 7, "engine": "fastsim",
                                "scene_id": "x", "equivalent_livetime_days": 0.5,
                                "stats": {"n_absorbed": 4}}))
    return hits, meta


def test_measure_counts(window):
    m = _load("measure_run").measure(*window, wall_seconds=4.0)
    assert m["n_six_plane"] == 3 and m["six_plane_fraction"] == pytest.approx(0.03)
    assert m["n_upper_only"] == 2 and m["upper_only_fraction"] == pytest.approx(0.02)
    assert m["n_any_plane"] == 6
    assert m["n_absorbed"] == 4 and m["absorbed_fraction"] == pytest.approx(0.04)
    assert m["muons_per_sec"] == pytest.approx(25.0)
    # distinct secondary tracks, not hits: e- twice (events 0 and 2), gamma once
    assert m["n_secondary_tracks"] == 3 and m["n_secondary_hits"] == 4
    assert m["secondaries_per_1e4"] == {"e-": pytest.approx(200.0), "gamma": pytest.approx(100.0)}
    assert m["primary_hits_per_plane"][0] == pytest.approx(0.06)
    assert m["primary_hits_per_plane"][5] == pytest.approx(0.03)
    assert m["equivalent_livetime_days"] == 0.5


def test_cli_prints_every_quantity(window):
    hits, meta = window
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "measure_run.py"), str(hits), str(meta)],
                         capture_output=True, text=True, check=True).stdout
    for needle in ("muons/s per core", "six-plane fraction", "upper-only fraction",
                   "absorbed fraction", "secondaries per 1e4", "mean primary hits per plane",
                   "equivalent livetime", "not recorded"):
        assert needle in out, needle


def test_estimator_acceptance_flag():
    def run(*extra):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "estimate_campaign.py"),
                               "--trajectories", "6", "--steps", "12", "--windows", "10",
                               "--muons", "500000", *extra],
                              capture_output=True, text=True, check=True).stdout
    est = _load("estimate_campaign")
    from vega4d.physics import flux
    assert est.FLUX_CM2_MIN == pytest.approx(flux.flux_window_per_cm2_min(), rel=1e-9)
    assert est.THROWN_PER_DAY == pytest.approx(flux.thrown_per_day(est.SOURCE_AREA_CM2), rel=1e-9)
    assert "49,000 six-plane crossings" in run()
    out = run("--acceptance", "0.08")
    assert "40,000 six-plane crossings" in out and "--acceptance" in out
    bad = subprocess.run([sys.executable, str(ROOT / "scripts" / "estimate_campaign.py"),
                          "--acceptance", "1.5"], capture_output=True, text=True)
    assert bad.returncode != 0
