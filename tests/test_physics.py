"""Unit tests for vega4d.physics (materials, Highland MCS, Gaisser-Guan flux)."""

import numpy as np
import pytest

from vega4d.physics import flux, highland, materials


# -----------------------------------------------------------------------------
# materials (contract section 2 cross-checks)
# -----------------------------------------------------------------------------

class TestMaterials:
    def test_contract_x0_concrete(self):
        # contract note: CONCRETE X0 ~ 11.55 cm
        assert materials.get("CONCRETE").X0_cm == pytest.approx(11.55, rel=0.02)

    def test_contract_x0_steel(self):
        # contract note: STEEL X0 = 1.757 cm
        assert materials.get("STEEL").X0_cm == pytest.approx(1.757, rel=0.02)

    def test_pdg_anchor_x0_gcm2(self):
        assert materials.get("STEEL").X0_gcm2 == pytest.approx(13.84, rel=1e-6)
        assert materials.get("WATER").X0_gcm2 == pytest.approx(36.08, rel=0.02)
        assert materials.get("AIR").X0_gcm2 == pytest.approx(36.62, rel=0.02)
        assert materials.get("CONCRETE").X0_gcm2 == pytest.approx(26.57, rel=1e-6)

    def test_contract_densities(self):
        expected = {
            "AIR": 0.001205, "CONCRETE": 2.30, "CONCRETE_WET": 2.40,
            "STEEL": 7.87, "RUST": 3.50, "WATER": 1.00, "CONCRETE_HONEY": 1.38,
        }
        for name, rho in expected.items():
            assert materials.get(name).density == pytest.approx(rho)

    def test_zeff_values(self):
        assert materials.get("CONCRETE").Zeff == pytest.approx(11.1, rel=0.02)
        assert materials.get("STEEL").Zeff == pytest.approx(26.0)
        # rust (Fe-O-H) must land between water-ish and iron
        assert 10.0 < materials.get("RUST").Zeff < 26.0

    def test_bragg_additivity_rust(self):
        # hand-computed: 1/X0 = .6285/13.84 + .3602/34.24 + .0113/63.04
        inv = 0.6285 / 13.84 + 0.3602 / 34.24 + 0.0113 / 63.04
        assert materials.get("RUST").X0_gcm2 == pytest.approx(1.0 / inv, rel=1e-9)

    def test_mip_dedx_ranges(self):
        # PDG minimum-ionisation mass stopping powers (MeV cm^2/g). Plain Bragg
        # additivity overestimates H-rich compounds slightly (no binding
        # correction): water comes out 2.06 vs the PDG 1.992 (+3.4 %), fine for
        # mean-energy-loss transport.
        for name in materials.MATERIAL_NAMES:
            dedx = materials.get(name).dedx_MeV_cm2_g
            assert 1.4 < dedx < 2.1, f"{name}: {dedx}"
        assert materials.get("WATER").dedx_MeV_cm2_g == pytest.approx(1.992, rel=0.04)
        assert materials.get("STEEL").dedx_MeV_cm2_g == pytest.approx(1.451, rel=0.02)
        assert materials.get("CONCRETE").dedx_MeV_cm2_g == pytest.approx(1.711, rel=0.02)

    def test_property_arrays_and_table(self):
        arrs = materials.property_arrays()
        n = len(materials.MATERIAL_NAMES)
        assert all(len(v) == n for v in arrs.values())
        aid = materials.DEFAULT_MATERIAL_IDS["AIR"]
        assert arrs["is_air"][aid] and arrs["is_air"].sum() == 1
        table = materials.format_table()
        for name in materials.MATERIAL_NAMES:
            assert name in table

    def test_unknown_material_raises(self):
        with pytest.raises(KeyError):
            materials.get("UNOBTAINIUM")


# -----------------------------------------------------------------------------
# Highland / Lynch-Dahl
# -----------------------------------------------------------------------------

class TestHighland:
    def test_reference_value(self):
        # beta=1, p=1000 MeV, x/X0=1 -> 13.6 mrad exactly (log term vanishes)
        assert highland.sigma_theta(1000.0, 1.0, 1.0) == pytest.approx(0.0136, rel=1e-9)

    def test_zero_and_tiny_thickness_guards(self):
        assert highland.sigma_theta(1000.0, 1.0, 0.0) == 0.0
        tiny = highland.sigma_theta(1000.0, 1.0, 1e-12)
        assert np.isfinite(tiny) and tiny >= 0.0

    def test_monotonic_in_thickness(self):
        x = np.geomspace(1e-3, 50, 64)
        sig = highland.sigma_theta(4000.0, 0.999, x)
        assert np.all(np.diff(sig) > 0)

    def test_momentum_scaling(self):
        s1 = highland.sigma_theta(1000.0, 1.0, 2.0)
        s2 = highland.sigma_theta(2000.0, 1.0, 2.0)
        assert s1 / s2 == pytest.approx(2.0, rel=1e-12)

    def test_space_vs_projected(self):
        s = highland.sigma_theta(3000.0, 0.999, 5.0)
        assert highland.sigma_theta_space(3000.0, 0.999, 5.0) == pytest.approx(
            np.sqrt(2) * s
        )
        assert highland.space_to_projected(
            highland.projected_to_space(0.01)
        ) == pytest.approx(0.01)

    def test_log_override_for_stepping(self):
        # bracket evaluated at the full path must exceed the substep bracket
        sub = highland.sigma_theta(4000.0, 1.0, 0.0866)
        full_log = highland.sigma_theta(4000.0, 1.0, 0.0866, x_over_X0_log=8.66)
        assert full_log > sub


# -----------------------------------------------------------------------------
# Gaisser 1990 + Guan et al. 2015 flux
# -----------------------------------------------------------------------------

class TestFlux:
    def test_cos_theta_star_limits(self):
        assert flux.cos_theta_star(1.0) == pytest.approx(1.0, abs=1e-12)
        # horizontal: strictly positive (Earth-curvature regularisation)
        assert 0.0 < flux.cos_theta_star(0.0) < 0.2

    def test_vertical_100gev_magnitude(self):
        # classic Gaisser check point: ~3e-7 /cm^2/s/sr/GeV at 100 GeV vertical
        val = flux.flux_gaisser_guan(100.0, 1.0)
        assert 1e-7 < val < 1e-6

    def test_high_energy_powerlaw(self):
        r = flux.flux_gaisser_guan(200.0, 1.0) / flux.flux_gaisser_guan(400.0, 1.0)
        # steeper than E^-2.7 alone due to the cos-theta suppression term
        assert 2**2.7 < r < 2**4

    def test_zenith_behaviour_both_regimes(self):
        c60 = np.cos(np.deg2rad(60))
        # low energy: inclined flux suppressed (thicker atmosphere, muon decay
        # encoded by the Guan low-energy term)
        assert flux.flux_gaisser_guan(1.0, 1.0) > flux.flux_gaisser_guan(1.0, c60)
        # high energy: the classic sec(theta) enhancement — inclined pions decay
        # before interacting, so the 100+ GeV flux GROWS with zenith
        assert flux.flux_gaisser_guan(300.0, c60) > flux.flux_gaisser_guan(300.0, 1.0)

    def test_sampler_bounds_and_shape(self):
        rng = np.random.default_rng(42)
        e, th = flux.sample_energy_zenith(rng, 5000, (0.2, 500.0), 70.0)
        assert e.shape == (5000,) and th.shape == (5000,)
        assert e.min() >= 0.2 and e.max() <= 500.0
        assert th.min() >= 0.0 and th.max() <= np.deg2rad(70.0) + 1e-12
        # sea-level median muon energy is a few GeV
        assert 0.5 < np.median(e) < 8.0
        # cos-weighting favours the vertical: mean zenith well below the 35 deg
        # uniform-in-theta expectation is too strong a claim; check < 45 deg
        assert np.mean(th) < np.deg2rad(45.0)

    def test_sampler_deterministic(self):
        e1, t1 = flux.sample_energy_zenith(np.random.default_rng(7), 100)
        e2, t2 = flux.sample_energy_zenith(np.random.default_rng(7), 100)
        np.testing.assert_array_equal(e1, e2)
        np.testing.assert_array_equal(t1, t2)

    def test_charge_ratio(self):
        rng = np.random.default_rng(1)
        pdg = flux.sample_charge_pdg(rng, 200_000)
        assert set(np.unique(pdg)) == {-13, 13}
        frac_plus = np.mean(pdg == -13)
        assert frac_plus == pytest.approx(1.27 / 2.27, abs=0.01)

    def test_window_flux_is_the_integral_of_the_generators_own_spectrum(self):
        # Independent Gauss-Legendre quadrature of flux_gaisser_guan (the function
        # the sampler draws from) over the contract window.
        x, w = np.polynomial.legendre.leggauss(200)
        zen = np.deg2rad(flux.ZEN_MAX_DEG)
        th, wt = 0.5 * zen * (x + 1), 0.5 * zen * w
        total = 0.0
        for lo, hi in ((0.2, 1.0), (1.0, 10.0), (10.0, 100.0), (100.0, 500.0)):
            half = 0.5 * (np.log(hi) - np.log(lo))
            e = np.exp(half * (x + 1) + np.log(lo))
            f = flux.flux_gaisser_guan(e[None, :], np.cos(th)[:, None]) * e[None, :]
            total += float((2 * np.pi * np.sin(th) * np.cos(th) * wt) @ (f @ (half * w)))
        assert flux.E_RANGE_GEV == (0.2, 500.0)
        assert flux.flux_window_per_cm2_min() == pytest.approx(total * 60.0, rel=1e-8)
        assert flux.flux_window_per_cm2_min() == pytest.approx(0.76826, abs=1e-5)
        # not the PDG round number, and not "about 95 %" of it
        assert flux.flux_window_per_cm2_min() < 0.8
        # a narrower window holds less
        assert flux.flux_window_per_cm2_min((1.0, 500.0), 70.0) < flux.flux_window_per_cm2_min()

    def test_sampler_window_fraction_matches_the_integral(self):
        # fraction of sampled muons above 1 GeV == ratio of the two window integrals
        rng = np.random.default_rng(11)
        e, _ = flux.sample_energy_zenith(rng, 200_000)
        expect = flux.flux_window_per_cm2_min((1.0, 500.0)) / flux.flux_window_per_cm2_min()
        assert np.mean(e >= 1.0) == pytest.approx(expect, abs=0.005)

    def test_equivalent_livetime(self):
        area = (2 * 1200 / 10.0) ** 2  # contract source plane, cm^2
        per_day = flux.thrown_per_day(area)
        assert per_day == pytest.approx(6.372e7, rel=1e-3)
        assert flux.equivalent_livetime_days(int(per_day), area) == pytest.approx(1.0, rel=1e-6)
        # explicit override, and the separate site normalisation
        assert flux.equivalent_livetime_days(int(area), area, 1.0) == pytest.approx(1.0 / 1440)
        assert flux.equivalent_livetime_days(1000, area, site_normalisation=1.1) == pytest.approx(
            flux.equivalent_livetime_days(1000, area) / 1.1)
        with pytest.raises(ValueError):
            flux.equivalent_livetime_days(10, 0.0)
