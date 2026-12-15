"""Sea-level cosmic muon flux: Gaisser (1990) with the Guan et al. (2015) modification.

Differential flux (muons per cm^2 s sr GeV) of the classic Gaisser
parameterization [1]:

    dN/(dE dOmega) = 0.14 E^-2.7 [ 1/(1 + 1.1 E cos(theta)/115 GeV)
                                 + 0.054/(1 + 1.1 E cos(theta)/850 GeV) ]

which is accurate for E >~ 100/cos(theta) GeV. Guan, Chu, Yao & Sun [2] extend
it to low energies and large zenith angles with

  * an effective zenith angle cos(theta*) that accounts for the Earth's
    curvature (their eq. 4, constants P1..P5), and
  * the substitution E -> E (1 + 3.64 GeV / (E cos(theta*)^1.29))
    inside the power law (their eq. 3).

This modified spectrum is what `flux_pdf` / `sample_energy_zenith` implement;
it is the contract section 5 `gaisser_plane` generator spectrum.

Livetime normalisation (changed 2026-12-15): livetime is booked from the
integral of the GENERATED spectrum over the GENERATED window,

    flux_window = Int_{theta <= zen_max} dOmega cos(theta) Int_{e_min}^{e_max} Phi dE

which is 0.7683 muons cm^-2 min^-1 for the contract window (E_total 0.2-500
GeV, zenith <= 70 deg): `flux_window_per_cm2_min`. So
livetime = n_primaries / (source_area_cm2 * flux_window * site_normalisation),
and the 2.4 m x 2.4 m source plane throws 6.37e7 primaries per day
(`thrown_per_day`).

Earlier versions booked against the PDG round number 1 muon cm^-2 min^-1 and
stated that the window holds "~95 %" of it. That was wrong: this
parameterisation integrates to 0.77 inside the window, so every livetime was
understated by 23 % (8.29e7 thrown per day was assumed).

`site_normalisation` (default 1.0) is a SEPARATE factor: the ratio of the true
muon flux at a site (altitude, latitude, solar cycle, overburden) to this
parameterisation. It is a systematic, not something the generator knows; a
baseline counting-rate measurement fixes it (docs/TABLETOP_PREDICTION.md).

References
----------
[1] T.K. Gaisser, "Cosmic Rays and Particle Physics", Cambridge (1990), ch. 6.
[2] M. Guan, M.-C. Chu, J. Cao, K.-B. Luk, C. Yang, "A parametrization of the
    cosmic-ray muon flux at sea-level", arXiv:1509.06176 (2015).
[3] Particle Data Group, Review of Particle Physics, "Cosmic rays" chapter.
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "cos_theta_star",
    "flux_gaisser_guan",
    "flux_pdf",
    "sample_energy_zenith",
    "sample_charge_pdg",
    "equivalent_livetime_days",
    "flux_window_per_cm2_min",
    "thrown_per_day",
    "E_RANGE_GEV",
    "ZEN_MAX_DEG",
    "MUON_CHARGE_RATIO",
]

#: Generator window (contract section 5): total energy [GeV] and maximum zenith [deg].
E_RANGE_GEV = (0.2, 500.0)
ZEN_MAX_DEG = 70.0

#: mu+ / mu- charge ratio (contract section 5).
MUON_CHARGE_RATIO = 1.27

# Guan et al. 2015, eq. 4 constants.
_P1 = 0.102573
_P2 = -0.068287
_P3 = 0.958633
_P4 = 0.0407253
_P5 = 0.817285


def cos_theta_star(cos_theta):
    """Effective cos(zenith) of Guan et al. 2015 eq. 4 (Earth-curvature fix)."""
    c = np.asarray(cos_theta, dtype=float)
    num = c**2 + _P1**2 + _P2 * c**_P3 + _P4 * c**_P5
    den = 1.0 + _P1**2 + _P2 + _P4
    return np.sqrt(num / den)


def flux_gaisser_guan(e_gev, cos_theta):
    """Differential muon flux [cm^-2 s^-1 sr^-1 GeV^-1].

    Gaisser 1990 power law with the Guan et al. 2015 low-energy/large-zenith
    modification (module docstring). Valid to sub-GeV energies.
    """
    e = np.asarray(e_gev, dtype=float)
    cs = cos_theta_star(cos_theta)
    e_eff = e * (1.0 + 3.64 / (e * cs**1.29))
    return (
        0.14
        * e_eff**-2.7
        * (1.0 / (1.0 + 1.1 * e * cs / 115.0) + 0.054 / (1.0 + 1.1 * e * cs / 850.0))
    )


def flux_pdf(e_gev, theta_rad):
    """Unnormalised sampling density over (E, theta) for a horizontal plane.

    p(E, theta) ~ Phi(E, cos theta) * cos(theta) * sin(theta):
    cos(theta) projects the directional flux onto the horizontal source plane,
    sin(theta) is the solid-angle Jacobian (azimuth integrated out).
    """
    th = np.asarray(theta_rad, dtype=float)
    return flux_gaisser_guan(e_gev, np.cos(th)) * np.cos(th) * np.sin(th)


_envelope_cache: dict[tuple, float] = {}


def _envelope_max(e_range_gev: tuple[float, float], zen_max_rad: float) -> float:
    """max over (E, theta) of flux_pdf * E  (target/proposal ratio bound).

    The proposal density is log-uniform in E (q_E ~ 1/E) and uniform in theta,
    so the acceptance ratio is proportional to flux_pdf * E. The bound is found
    on a dense grid and padded by 20 %.
    """
    key = (round(e_range_gev[0], 9), round(e_range_gev[1], 9), round(zen_max_rad, 9))
    if key not in _envelope_cache:
        e = np.geomspace(e_range_gev[0], e_range_gev[1], 512)
        th = np.linspace(1e-6, zen_max_rad, 256)
        ee, tt = np.meshgrid(e, th, indexing="ij")
        _envelope_cache[key] = 1.2 * float(np.max(flux_pdf(ee, tt) * ee))
    return _envelope_cache[key]


def sample_energy_zenith(
    rng: np.random.Generator,
    n: int,
    e_range_gev: tuple[float, float] = (0.2, 500.0),
    zen_max_deg: float = 70.0,
    max_batches: int = 1000,
):
    """Vectorised rejection sampling of (energy, zenith) from the modified Gaisser flux.

    Proposal: E log-uniform on ``e_range_gev`` [GeV], theta uniform on
    [0, zen_max_deg]; accept with probability flux_pdf * E / envelope.

    Returns
    -------
    (e_gev, theta_rad) : two float64 arrays of length ``n``.
    """
    if n <= 0:
        return np.empty(0), np.empty(0)
    e_lo, e_hi = float(e_range_gev[0]), float(e_range_gev[1])
    if not (0.0 < e_lo < e_hi):
        raise ValueError(f"bad energy range {e_range_gev}")
    zen_max = np.deg2rad(float(zen_max_deg))
    m = _envelope_max((e_lo, e_hi), zen_max)
    log_ratio = np.log(e_hi / e_lo)

    out_e = np.empty(n)
    out_th = np.empty(n)
    got = 0
    # Initial batch sized by a conservative 10 % acceptance guess; adapts after.
    batch = max(4 * n, 1024)
    for _ in range(max_batches):
        e = e_lo * np.exp(rng.random(batch) * log_ratio)
        th = rng.random(batch) * zen_max
        u = rng.random(batch)
        acc = u * m < flux_pdf(e, th) * e
        k = int(np.count_nonzero(acc))
        take = min(k, n - got)
        if take:
            out_e[got : got + take] = e[acc][:take]
            out_th[got : got + take] = th[acc][:take]
            got += take
        if got >= n:
            return out_e, out_th
        eff = max(k / batch, 1e-3)
        batch = int(min(max((n - got) / eff * 1.5, 1024), 2_000_000))
    raise RuntimeError("rejection sampling failed to converge (check flux ranges)")


def sample_charge_pdg(rng: np.random.Generator, n: int, ratio: float = MUON_CHARGE_RATIO):
    """PDG codes with the cosmic charge ratio: mu+ (pdg -13) : mu- (pdg 13) = ratio.

    Note PDG numbering: 13 is the mu^- (particle), -13 the mu^+.
    """
    p_plus = ratio / (1.0 + ratio)
    return np.where(rng.random(n) < p_plus, -13, 13).astype(np.int64)


_window_cache: dict[tuple, float] = {}

# Composite-Simpson grid shared with the C++ twin (MuonSampler::windowFluxPerCm2Min).
_N_THETA = 400      # intervals in theta
_N_LOGE = 4000      # intervals in ln E


def _simpson_weights(n_intervals: int) -> np.ndarray:
    w = np.ones(n_intervals + 1)
    w[1:-1:2] = 4.0
    w[2:-1:2] = 2.0
    return w / 3.0


def flux_window_per_cm2_min(
    e_range_gev: tuple[float, float] = E_RANGE_GEV, zen_max_deg: float = ZEN_MAX_DEG
) -> float:
    """Muons per cm^2 of HORIZONTAL area per minute inside the generator window.

    Int dOmega cos(theta) Int Phi(E, theta) dE with `flux_gaisser_guan`, the
    very function the sampler draws from; 0.7683 for the contract window.
    """
    key = (float(e_range_gev[0]), float(e_range_gev[1]), float(zen_max_deg))
    if key not in _window_cache:
        e_lo, e_hi, zen = key
        if not (0.0 < e_lo < e_hi) or not (0.0 < zen <= 90.0):
            raise ValueError(f"bad generator window {key}")
        th = np.linspace(0.0, np.deg2rad(zen), _N_THETA + 1)
        u = np.linspace(np.log(e_lo), np.log(e_hi), _N_LOGE + 1)
        e = np.exp(u)
        # dE = E du; d(Omega) cos(theta) = 2 pi sin(theta) cos(theta) d(theta)
        f = flux_gaisser_guan(e[None, :], np.cos(th)[:, None]) * e[None, :]
        inner = f @ _simpson_weights(_N_LOGE) * (u[1] - u[0])
        g = 2.0 * np.pi * np.sin(th) * np.cos(th) * inner
        _window_cache[key] = float(g @ _simpson_weights(_N_THETA) * (th[1] - th[0]) * 60.0)
    return _window_cache[key]


def thrown_per_day(
    source_area_cm2: float,
    e_range_gev: tuple[float, float] = E_RANGE_GEV,
    zen_max_deg: float = ZEN_MAX_DEG,
    site_normalisation: float = 1.0,
) -> float:
    """Primaries per day through a horizontal source plane of the given area."""
    if source_area_cm2 <= 0:
        raise ValueError("source_area_cm2 must be positive")
    if site_normalisation <= 0:
        raise ValueError("site_normalisation must be positive")
    return (source_area_cm2 * flux_window_per_cm2_min(e_range_gev, zen_max_deg)
            * site_normalisation * 1440.0)


def equivalent_livetime_days(
    n_primaries: int,
    source_area_cm2: float,
    flux_cm2_min: float | None = None,
    *,
    e_range_gev: tuple[float, float] = E_RANGE_GEV,
    zen_max_deg: float = ZEN_MAX_DEG,
    site_normalisation: float = 1.0,
) -> float:
    """Exposure implied by ``n_primaries`` thrown on a horizontal source plane.

    Booked against the integral of the generated spectrum over the generated
    window (`flux_window_per_cm2_min`), times ``site_normalisation``. Pass
    ``flux_cm2_min`` only to override that integral with a measured value.
    """
    if source_area_cm2 <= 0:
        raise ValueError("source_area_cm2 must be positive")
    if flux_cm2_min is None:
        flux_cm2_min = flux_window_per_cm2_min(e_range_gev, zen_max_deg)
    if flux_cm2_min <= 0 or site_normalisation <= 0:
        raise ValueError("flux and site_normalisation must be positive")
    minutes = n_primaries / (source_area_cm2 * flux_cm2_min * site_normalisation)
    return minutes / (60.0 * 24.0)
