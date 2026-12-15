"""scripts/tabletop_predict.py: stopping power, geometry factor, ordering, Monte-Carlo closure."""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("tabletop_predict", ROOT / "scripts" / "tabletop_predict.py")
tp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tp      # dataclasses look the module up by name
spec.loader.exec_module(tp)


@pytest.mark.parametrize("medium,pdg_min", [(tp.IRON, 1.451), (tp.CONCRETE, 1.711), (tp.PVT, 1.956)])
def test_minimum_stopping_power_matches_pdg(medium, pdg_min):
    got = float(tp.dedx(medium, np.logspace(1.5, 3.5, 4000)).min())
    assert got == pytest.approx(pdg_min, rel=0.005)


def test_range_is_monotone_and_inverts():
    table = tp.RangeTable(tp.CONCRETE)
    assert np.all(np.diff(table.r) > 0)
    assert float(table.energy(table.range(300.0))) == pytest.approx(300.0, rel=1e-6)


def test_threshold_grows_with_plate_and_angle():
    e = [float(tp.e_min_total_gev(tp.Setup(steel_cm=s), 1.0)) for s in (0.0, 2.0, 10.0)]
    assert e[0] < e[1] < e[2]
    assert 0.2 < e[0] < 0.3 and e[2] < 0.6          # inside the generator window
    assert float(tp.e_min_total_gev(tp.Setup(steel_cm=2.0), 0.8)) > e[1]


def test_overlap_area_integrates_to_the_geometry_factor():
    # isotropic unit intensity, no threshold: Int dOmega cos(theta) A = geometry factor;
    # for a << d it tends to a^4 / d^2.
    a, d = 1.0, 50.0
    th = np.linspace(0, math.atan(a * math.sqrt(2) / d), 4000)
    ph = np.linspace(0, 2 * math.pi, 720, endpoint=False)
    s = d * np.tan(th)[:, None]
    acc = tp.overlap_area_cm2(a, s * np.cos(ph), s * np.sin(ph)).sum(axis=1) * (2 * math.pi / 720)
    g = np.sin(th) * np.cos(th) * acc
    assert float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(th))) == pytest.approx(a**4 / d**2, rel=0.01)


def test_rates_fall_with_plate_and_match_monte_carlo():
    rates = [tp.rate_per_hour(tp.Setup(20.0, steel_cm=s), n_theta=600, n_phi=360, n_e=3000)["rate_per_hour"]
             for s in (0.0, 2.0, 10.0)]
    assert rates[0] > rates[1] > rates[2]
    assert 0.005 < 1 - rates[1] / rates[0] < 0.02
    assert 0.03 < 1 - rates[2] / rates[0] < 0.08
    mc, err = tp.monte_carlo(tp.Setup(20.0, steel_cm=10.0), 300_000, seed=5)
    assert abs(mc - rates[2]) < 4 * err + 0.003 * rates[2]


def test_committed_geant4_runs_agree_with_the_model():
    files = sorted((ROOT / "docs" / "tabletop_geant4").glob("plate*.json"))
    if len(files) < 3:
        pytest.skip("no committed Geant4 tabletop results")
    g4 = tp.geant4_rates(files)
    for (a, steel), (rate, _err) in g4.items():
        model = tp.rate_per_hour(tp.Setup(a, steel_cm=steel), n_theta=600, n_phi=360, n_e=3000)["rate_per_hour"]
        assert rate == pytest.approx(model, rel=0.02), (a, steel)


def test_detection_time():
    assert tp.detection_hours(100.0, 95.0, tp.Z_ALPHA_05) == pytest.approx(1.6449**2 * 195 / 25, rel=1e-3)
    assert math.isinf(tp.detection_hours(100.0, 100.0, 1.0))
