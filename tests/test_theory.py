"""Detectability bound: algebraic properties + Monte-Carlo closure."""
import math

import numpy as np
import pytest

from vega4d.theory import (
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
    assert zscore_change(thr, n) == pytest.approx(3.0 + 1.2816, rel=1e-9)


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
    assert zscore_change(abs(delta_lambda_layer(18.0, "AIR")), n) > 3.0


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
