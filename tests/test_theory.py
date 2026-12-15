"""Detectability bound: algebraic properties + Monte-Carlo closure."""
import math

import numpy as np
import pytest

from vega4d.theory import (
    ACCEPTANCE_FASTSIM,
    ACCEPTANCE_GEANT4,
    Z_ALPHA_DEFAULT,
    Z_BETA_DEFAULT,
    crossings_per_column_per_day,
    lambda_column,
    min_detectable_rate,
    min_detectable_step,
    sigma_delta_lambda,
    z_alpha,
    crlb_sigma_lambda,
    delta_lambda_layer,
    delta_lambda_rust,
    detection_delay_days,
    lam,
    lambda_concrete_column,
    min_detectable_dlambda,
    muons_per_voxel_column,
    rust_detection_delay_days,
    zscore_change,
)
from vega4d.theory.validate import closure_experiment


# --- algebra -------------------------------------------------------------------

def test_crlb_scaling():
    s = crlb_sigma_lambda(10000, 50.0, 8.66)
    assert crlb_sigma_lambda(40000, 50.0, 8.66) == pytest.approx(s / 2.0)   # 1/sqrt(N)
    assert crlb_sigma_lambda(10000, 100.0, 8.66) == pytest.approx(s / 2.0)  # 1/ell
    assert crlb_sigma_lambda(10000, 50.0, 17.32) == pytest.approx(2.0 * s)  # ~Lambda
    assert crlb_sigma_lambda(0, 50.0, 8.66) == math.inf


def test_momentum_independence_api():
    # the bound takes no momentum argument at all -- the cancellation is exact
    # in the model; nothing to configure, only N, ell, Lambda.
    import inspect
    params = inspect.signature(crlb_sigma_lambda).parameters
    assert set(params) == {"n_muons", "ell_mm", "Lambda_path"}


def test_layer_contrasts():
    d_air = delta_lambda_layer(18.0, "AIR")
    assert d_air < 0  # scattering deficit
    assert d_air == pytest.approx(-(lam("CONCRETE") - lam("AIR")) * 18.0 / 50.0)
    assert abs(delta_lambda_layer(18.0, "CONCRETE_WET")) < abs(d_air)  # weak contrast


def test_rust_contrast_sign_and_balance():
    # no corrosion -> exactly zero
    assert delta_lambda_rust(15.0, 15.0, 15.0) == pytest.approx(0.0)
    # corroded state consistent with the scene generator's volume balance
    from vega4d.scenes.degradation import rust_radius_from_volume_balance
    rs = 14.5
    rr = rust_radius_from_volume_balance(15.0, rs, 3.0)
    d = delta_lambda_rust(15.0, rs, rr)
    # rust replaces steel: net scattering DEFICIT (negative), small magnitude
    assert d < 0
    assert abs(d) < abs(delta_lambda_layer(18.0, "AIR"))
    # more corrosion -> larger magnitude
    rs2 = 14.0
    rr2 = rust_radius_from_volume_balance(15.0, rs2, 3.0)
    assert abs(delta_lambda_rust(15.0, rs2, rr2)) > abs(d)


def test_zscore_and_threshold_consistency():
    n = muons_per_voxel_column(window_days=7.0)
    thr = min_detectable_dlambda(n)
    assert zscore_change(thr, n) == pytest.approx(Z_ALPHA_DEFAULT + Z_BETA_DEFAULT, rel=1e-9)


def test_detection_delay_monotonicity():
    fast = rust_detection_delay_days(10.0, window_days=30.0)
    slow = rust_detection_delay_days(1.0, window_days=30.0)
    assert fast <= slow
    # longer windows -> lower threshold; delay in *days* should not get worse
    # by more than one window of quantisation
    d30 = rust_detection_delay_days(5.0, window_days=30.0)
    d90 = rust_detection_delay_days(5.0, window_days=90.0)
    assert d90 <= d30 + 90.0
    # a delamination-scale layer is detectable, and a detectable delay exists
    n = muons_per_voxel_column(30.0)
    assert zscore_change(abs(delta_lambda_layer(18.0, "AIR")), n) > Z_ALPHA_DEFAULT + Z_BETA_DEFAULT


# --- prompt A step 4: family-wise level, exposure constant, static density ------

def test_z_alpha_is_family_wise():
    assert z_alpha(0.05, 88_000) == pytest.approx(4.87, abs=0.005)
    assert Z_ALPHA_DEFAULT == z_alpha() == z_alpha(0.05, 8000 * 11, "one", "bonferroni")
    from scipy.stats import norm
    assert norm.sf(z_alpha(0.05, 88_000)) * 88_000 == pytest.approx(0.05)   # Bonferroni, one-sided
    assert z_alpha(0.05, 88_000, sided="two") == pytest.approx(5.00, abs=0.005)
    assert z_alpha(0.05, 88_000, method="sidak") < z_alpha(0.05, 88_000)    # Sidak is slightly looser
    assert z_alpha(0.05, 1) == pytest.approx(1.6449, abs=1e-4)
    assert z_alpha(0.05, 8000) < z_alpha(0.05, 88_000) < z_alpha(0.01, 88_000)
    with pytest.raises(ValueError):
        z_alpha(0.05, 10, sided="both")


def test_crossings_per_column_per_day_from_the_fixed_flux():
    from vega4d.physics import flux
    from vega4d.theory import bound

    thrown = flux.thrown_per_day(57600.0)
    assert thrown == pytest.approx(6.37e7, rel=2e-3)
    assert bound.SOURCE_AREA_CM2 == 57600.0
    # one constant, imported: the bound is exactly flux x acceptance / 400 columns
    assert crossings_per_column_per_day() == pytest.approx(thrown * 0.093 / 400, rel=1e-12)
    assert ACCEPTANCE_GEANT4 == 0.093 and ACCEPTANCE_FASTSIM == 0.0977
    assert crossings_per_column_per_day() == pytest.approx(14_800, rel=0.01)
    assert crossings_per_column_per_day(ACCEPTANCE_FASTSIM) == pytest.approx(15_560, rel=0.01)
    assert crossings_per_column_per_day(site_normalisation=0.9) == pytest.approx(
        0.9 * crossings_per_column_per_day())
    assert muons_per_voxel_column(30.0) == pytest.approx(30.0 * crossings_per_column_per_day())
    import inspect
    assert "flux_per_cm2_min" not in inspect.signature(muons_per_voxel_column).parameters
    assert "flux_per_cm2_min" not in inspect.signature(detection_delay_days).parameters


def test_bound_degrades_monotonically_with_static_density():
    n = muons_per_voxel_column(30.0)
    lams = [lambda_concrete_column() * f for f in (0.5, 1.0, 1.4, 2.0, 3.0)]
    thr = [min_detectable_dlambda(n, Lambda_path=L) for L in lams]
    assert all(b > a for a, b in zip(thr, thr[1:]))
    assert thr[3] == pytest.approx(2.0 * thr[1])           # linear in the static density
    # a column through the cage carries more static density than plain concrete
    bar_column = np.full(20, 1.0 / 11.55)
    bar_column[:] += (1.0 / 1.759 - 1.0 / 11.55) * (np.pi * 15.0 ** 2 / 4) / 50.0 ** 2
    assert lambda_column(np.full(20, 1.0 / 11.55)) == pytest.approx(lambda_concrete_column(), rel=2e-3)
    assert lambda_column(bar_column) > 1.3 * lambda_concrete_column()
    assert min_detectable_dlambda(n, Lambda_path=lambda_column(bar_column)) > 1.3 * thr[1]


def test_variance_uses_total_density_not_only_static():
    n, L = 1.0e5, lambda_concrete_column()
    s0 = sigma_delta_lambda(n, 50.0, L)
    assert s0 == pytest.approx(math.sqrt(2.0) * crlb_sigma_lambda(n, 50.0, L))
    assert sigma_delta_lambda(n, 50.0, L, d_Lambda=+1.0) > s0 > sigma_delta_lambda(n, 50.0, L, d_Lambda=-1.0)
    # self-consistent thresholds: a deficit is slightly easier, an excess slightly harder
    lo, mid, hi = (min_detectable_dlambda(n, Lambda_path=L, sign=sg) for sg in (-1, 0, +1))
    assert lo < mid < hi and hi / lo < 1.05
    assert lo == pytest.approx(
        Z_ALPHA_DEFAULT * s0 + Z_BETA_DEFAULT * sigma_delta_lambda(n, 50.0, L, d_Lambda=-50.0 * lo),
        rel=1e-9)


def test_rate_law_and_step_law_slopes():
    for T in (90.0, 365.0, 1500.0):
        assert math.log2(min_detectable_rate(2 * T) / min_detectable_rate(T)) == pytest.approx(-1.5)
        assert math.log2(min_detectable_step(2 * T) / min_detectable_step(T)) == pytest.approx(-0.5)
    # the step law is the two-epoch bound with half the record in each epoch
    assert min_detectable_step(60.0) == pytest.approx(
        min_detectable_dlambda(muons_per_voxel_column(30.0)))
    # more static density, larger minimum rate
    assert min_detectable_rate(365.0, Lambda_path=12.0) > min_detectable_rate(365.0)


def test_rust_contrast_bar_share():
    from vega4d.scenes.degradation import rust_radius_from_volume_balance
    rr = rust_radius_from_volume_balance(15.0, 14.5, 3.0)
    assert delta_lambda_rust(15.0, 14.5, rr, bar_share=0.25) == pytest.approx(
        0.25 * delta_lambda_rust(15.0, 14.5, rr))


# --- Monte-Carlo closure (fast engine, mono 4 GeV) -------------------------------

@pytest.fixture(scope="module")
def closure():
    return closure_experiment(n_muons=24000, seed=11)


def test_estimator_bias_small(closure):
    assert abs(closure["bias_frac"]) < 0.10  # within 10 % of truth


def test_estimator_efficiency_near_crlb(closure):
    # kappa = 1 saturates the bound; the moment estimator loses a bit
    assert 0.8 < closure["kappa"] < 1.8


def test_null_zscore_sane(closure):
    assert abs(closure["z_null"]) < 3.5


def test_injected_change_detected_and_calibrated(closure):
    assert abs(closure["z_emp"]) > 2.5  # detected
    # empirical z within a factor ~2 of the CRLB prediction (kappa-degraded)
    assert 0.4 < abs(closure["z_emp"]) / closure["z_pred_crlb"] < 1.6
    # sign: honeycomb slab reduces lambda
    assert closure["delta_lambda_hat"] < 0
    assert closure["delta_lambda_true"] < 0
    # magnitude within 40 %
    assert closure["delta_lambda_hat"] == pytest.approx(
        closure["delta_lambda_true"], rel=0.4
    )
