"""Degradation kinetics sanity (contract §7)."""

import math

import numpy as np
import pytest

from vega4d.scenes import degradation as dk

D = 5.0e-12   # m^2/s
CS = 1.5      # % wt cement
CCRIT = 0.4   # % wt cement
R0 = 15.0     # mm


def test_chloride_front_grows_as_sqrt_t():
    t1, t4 = 500.0, 2000.0  # factor 4 in time
    f1 = dk.chloride_front_depth(t1, D, CS, CCRIT)
    f4 = dk.chloride_front_depth(t4, D, CS, CCRIT)
    assert f1 > 0
    assert f4 == pytest.approx(2.0 * f1, rel=1e-9)
    # monotone increasing on a grid
    fronts = [dk.chloride_front_depth(t, D, CS, CCRIT) for t in np.linspace(1, 4000, 40)]
    assert all(b > a for a, b in zip(fronts, fronts[1:]))
    assert dk.chloride_front_depth(0.0, D, CS, CCRIT) == 0.0
    assert dk.chloride_front_depth(100.0, D, CS, Ccrit := 2.0) == 0.0  # Ccrit >= Cs


def test_initiation_time_inverts_front():
    cover = 35.0
    t_init = dk.initiation_time_days(cover, D, CS, CCRIT)
    assert 0 < t_init < math.inf
    assert dk.chloride_front_depth(t_init, D, CS, CCRIT) == pytest.approx(cover, rel=1e-9)
    # concentration at the cover equals Ccrit at initiation (Collepardi erfc)
    assert dk.chloride_concentration(cover, t_init, D, CS) == pytest.approx(CCRIT, rel=1e-9)
    assert dk.initiation_time_days(cover, D, 0.3, CCRIT) == math.inf  # Cs < Ccrit


def test_steel_radius_faraday_rate():
    t_init = 100.0
    # before/at initiation: pristine
    assert dk.steel_radius_at(50.0, R0, t_init, 5.0) == R0
    assert dk.steel_radius_at(t_init, R0, t_init, 5.0) == R0
    # 1 uA/cm^2 for exactly one year after initiation: 11.6 um radius loss
    r = dk.steel_radius_at(t_init + 365.25, R0, t_init, 1.0)
    assert R0 - r == pytest.approx(11.6e-3, rel=1e-12)
    # never negative
    assert dk.steel_radius_at(t_init + 1e9, R0, t_init, 10.0) == 0.0


def test_rust_volume_balance_exact():
    rv = 3.0
    rs = 13.0
    rr = dk.rust_radius_from_volume_balance(R0, rs, rv)
    lhs = math.pi * (rr**2 - rs**2)          # rust annulus area
    rhs = (rv - 1.0) * math.pi * (R0**2 - rs**2)  # expanded consumed steel
    assert lhs == pytest.approx(rhs, rel=1e-12)
    # pristine bar: no annulus
    assert dk.rust_radius_from_volume_balance(R0, R0, rv) == pytest.approx(R0)
    with pytest.raises(ValueError):
        dk.rust_radius_from_volume_balance(R0, R0 + 1.0, rv)
    with pytest.raises(ValueError):
        dk.rust_radius_from_volume_balance(R0, 10.0, 0.5)


def test_rust_growth_monotone_after_initiation():
    t_init, icorr, rv = 500.0, 5.0, 3.0
    ts = np.linspace(t_init + 1, t_init + 3650, 50)
    rs = [dk.steel_radius_at(t, R0, t_init, icorr) for t in ts]
    rr = [dk.rust_radius_from_volume_balance(R0, r, rv) for r in rs]
    th = [dk.rust_thickness_at(t, R0, t_init, icorr, rv) for t in ts]
    assert all(b < a for a, b in zip(rs, rs[1:]))       # steel shrinks
    assert all(b > a for a, b in zip(rr, rr[1:]))       # rust outer radius grows (rv > 2)
    assert all(b > a for a, b in zip(th, th[1:]))       # annulus thickens
    assert all(r >= s for r, s in zip(rr, rs))          # r_rust >= r_steel always


def test_delamination_onset():
    t_init, icorr, rv, thr = 365.0, 2.0, 3.0, 0.05
    onset = dk.delamination_onset_time_days(R0, t_init, icorr, rv, thr)
    assert onset > t_init
    assert dk.rust_thickness_at(onset, R0, t_init, icorr, rv) == pytest.approx(thr, rel=1e-6)
    assert dk.rust_thickness_at(onset - 30, R0, t_init, icorr, rv) < thr
    assert dk.delamination_onset_time_days(R0, math.inf, icorr, rv, thr) == math.inf
    assert dk.delamination_onset_time_days(R0, t_init, 0.0, rv, thr) == math.inf


def test_logistic_growth_properties():
    onset, k, L_max, L0 = 100.0, 0.005, 400.0, 20.0
    assert dk.logistic_growth(50.0, onset, k, L_max, L0) == 0.0
    assert dk.logistic_growth(onset, onset, k, L_max, L0) == pytest.approx(L0)
    ts = np.linspace(onset, onset + 5000, 60)
    ls = [dk.logistic_growth(t, onset, k, L_max, L0) for t in ts]
    assert all(b > a for a, b in zip(ls, ls[1:]))
    assert ls[-1] < L_max
    assert dk.logistic_growth(onset + 1e7, onset, k, L_max, L0) == pytest.approx(L_max)
    assert dk.crack_half_length(200.0, onset, k, L_max, L0) == dk.logistic_growth(
        200.0, onset, k, L_max, L0)


def test_moisture_front_sqrt_t_and_threshold():
    Dm = 2.0e-10
    f1 = dk.moisture_front_depth(400.0, Dm)
    f4 = dk.moisture_front_depth(1600.0, Dm)
    assert f4 == pytest.approx(2.0 * f1, rel=1e-9)
    assert dk.moisture_front_depth(0.0, Dm) == 0.0
    # shallower threshold -> deeper front
    assert dk.moisture_front_depth(400.0, Dm, 0.2) > dk.moisture_front_depth(400.0, Dm, 0.8)
    with pytest.raises(ValueError):
        dk.moisture_front_depth(400.0, Dm, 1.5)


def test_effective_chloride_D_moisture_scaling():
    Dref = 1.0e-12
    assert dk.effective_chloride_D(Dref, 0.0) == pytest.approx(0.2 * Dref)
    assert dk.effective_chloride_D(Dref, 1.0) == pytest.approx(Dref)
    assert dk.effective_chloride_D(Dref, 0.5) == pytest.approx(0.6 * Dref)
