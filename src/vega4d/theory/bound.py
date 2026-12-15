"""Fisher-information detectability bounds for muographic change detection.

Contribution C2 of the iteration-2 paper: how small a degradation-induced
change in scattering density is detectable, as a function of muon count,
observation-window length, voxel size and depth-integrated overburden.

Model
-----
Per muon, each projected scattering angle is Gaussian (Highland/Lynch-Dahl,
core approximation)::

    theta ~ N(0, sigma^2),   sigma^2 = k(p)^2 * Lambda,
    k(p)  = 13.6 MeV / (beta * c * p) * B,   B = Highland log bracket,
    Lambda = integral of lambda(s) ds along the path,   lambda = 1/X0.

Fisher information of one projected angle w.r.t. the voxel value lambda_v
(path length ``ell`` inside the voxel)::

    d sigma^2 / d lambda_v = k^2 * ell
    I_theta(lambda_v) = (d sigma^2/d lambda_v)^2 / (2 sigma^4) = ell^2 / (2 Lambda^2)

**Momentum cancels.** With two independent projections per muon and N muons
crossing the voxel::

    I_N = N * ell^2 / Lambda^2      =>      CRLB:  sigma(lambda_v) >= Lambda / (ell * sqrt(N))

Change detection between two epochs of N muons each (two-sample, known-null)::

    sigma(delta_lambda) = sqrt(2) * Lambda / (ell * sqrt(N))
    delta_lambda_min    = (z_alpha + z_beta) * sigma(delta_lambda)

Differential cancellation (why monitoring beats imaging): any *static*
additive contribution s to the observed variance (detector misalignment,
resolution, spectrum bias entering as sigma_obs^2 = k^2 Lambda + s) drops out
of the between-epoch difference of mean-square angles to first order, since
Delta E[theta^2] = k^2 * ell * delta_lambda_v is independent of s.

Assumptions (validated empirically in :mod:`vega4d.theory.validate`):
Gaussian MCS core (no Moliere tail), per-muon momentum known to the estimator
(unknown-p degradation is measured as the empirical ratio kappa =
Var_emp/CRLB), straight voxel crossings, mean-field voxel contrast (sub-voxel
placement variance ignored).

References: Highland NIM 129 (1975) 497; Lynch & Dahl NIM B58 (1991) 6;
Schultz et al., IEEE TIP 16 (2007) 1985 (Gaussian MST likelihood);
Cramer-Rao bound, standard.
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np

from .. import VOXEL_MM
from ..physics.materials import MATERIALS

Z_ALPHA_DEFAULT = 3.0     # one-sided false-alarm level ~1.3e-3 per voxel-window
Z_BETA_DEFAULT = 1.2816   # 90 % detection power


# -----------------------------------------------------------------------------
# material shortcuts
# -----------------------------------------------------------------------------

def lam(material: str) -> float:
    """Scattering density lambda = 1/X0 of a contract material, in 1/mm."""
    return 1.0 / (MATERIALS[material].X0_cm * 10.0)


def lambda_concrete_column(height_mm: float = 1000.0) -> float:
    """Path-integrated Lambda of a pure-concrete vertical column (dimensionless)."""
    return lam("CONCRETE") * height_mm


# -----------------------------------------------------------------------------
# core bound
# -----------------------------------------------------------------------------

def crlb_sigma_lambda(n_muons: float, ell_mm: float, Lambda_path: float) -> float:
    """CRLB standard deviation of a per-voxel lambda estimate, 1/mm.

    ``ell_mm``: muon path length inside the voxel (voxel edge for vertical
    tracks). ``Lambda_path``: total path-integrated lambda of the full
    trajectory (the overburden term — deeper voxels under more material are
    harder). Momentum-independent; see module docstring.
    """
    if n_muons <= 0:
        return math.inf
    return Lambda_path / (ell_mm * math.sqrt(n_muons))


def min_detectable_dlambda(
    n_per_epoch: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
    z_alpha: float = Z_ALPHA_DEFAULT,
    z_beta: float = Z_BETA_DEFAULT,
) -> float:
    """Smallest between-epoch |delta lambda_v| detectable at the given test
    levels, with ``n_per_epoch`` muons through the voxel in each epoch. 1/mm."""
    if Lambda_path is None:
        Lambda_path = lambda_concrete_column()
    return (z_alpha + z_beta) * math.sqrt(2.0) * crlb_sigma_lambda(
        n_per_epoch, ell_mm, Lambda_path
    )


def zscore_change(
    delta_lambda_eff: float,
    n_per_epoch: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
) -> float:
    """Expected two-sample z-score of a per-voxel change ``delta_lambda_eff``."""
    if Lambda_path is None:
        Lambda_path = lambda_concrete_column()
    sig = math.sqrt(2.0) * crlb_sigma_lambda(n_per_epoch, ell_mm, Lambda_path)
    return abs(delta_lambda_eff) / sig


def muons_per_voxel_column(
    window_days: float,
    flux_per_cm2_min: float = 1.0,
    voxel_mm: float = VOXEL_MM,
    acceptance: float = 0.09,
) -> float:
    """Expected muon count through one voxel column per observation window.

    ``acceptance`` is the fraction of generated primaries yielding usable
    6-plane tracks; the Vega-4D demo measured 0.089-0.104 with the
    Gaisser-Guan spectrum (it is a *system* property: geometry + spectrum).
    """
    area_cm2 = (voxel_mm / 10.0) ** 2
    return flux_per_cm2_min * area_cm2 * window_days * 1440.0 * acceptance


# -----------------------------------------------------------------------------
# degradation-mode effective contrasts (mean-field, per-voxel)
# -----------------------------------------------------------------------------

def delta_lambda_layer(
    thickness_mm: float,
    material: str = "AIR",
    footprint_frac: float = 1.0,
    voxel_mm: float = VOXEL_MM,
) -> float:
    """Effective per-voxel delta-lambda of a thin horizontal layer replacing
    concrete (delamination = AIR, moisture = CONCRETE_WET, ...), averaged over
    vertical flux through the voxel. Negative for air (scattering deficit)."""
    return (lam(material) - lam("CONCRETE")) * (thickness_mm / voxel_mm) * footprint_frac


def delta_lambda_rust(
    r0_mm: float,
    r_steel_mm: float,
    r_rust_mm: float,
    voxel_mm: float = VOXEL_MM,
) -> float:
    """Effective per-voxel delta-lambda of a corroding bar segment vs the
    sound bar, mean-field over a voxel the bar crosses axially.

    Volume bookkeeping per unit bar length (areas in mm^2): sound state has
    steel pi r0^2; corroded state has steel pi r_s^2, rust annulus
    pi (r_r^2 - r_s^2) which fills former steel (r_s..r0) and displaces
    concrete (r0..r_r)::

        dLambdaVol/L = (A_s - A0) lam_S + A_r lam_R - (A_s + A_r - A0) lam_C

    Divided by the voxel cross-section to give the flux-averaged voxel value.
    Net sign is typically NEGATIVE: rust (X0 ~ 5.1 cm, rho 3.5) scatters far
    less than the steel it consumes (X0 ~ 1.76 cm) — corrosion is a
    scattering *deficit*, like a soft void. This is the physics reason
    scattering alone struggles with early corrosion and the shower channel
    (Z-sensitive) is hypothesised to help.
    """
    A0 = math.pi * r0_mm**2
    As = math.pi * r_steel_mm**2
    Ar = math.pi * max(r_rust_mm**2 - r_steel_mm**2, 0.0)
    dvol = (As - A0) * lam("STEEL") + Ar * lam("RUST") - (As + Ar - A0) * lam("CONCRETE")
    return dvol / (voxel_mm**2)


# -----------------------------------------------------------------------------
# detection delay
# -----------------------------------------------------------------------------

def detection_delay_days(
    delta_lambda_of_t: Callable[[float], float],
    window_days: float,
    flux_per_cm2_min: float = 1.0,
    acceptance: float = 0.09,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
    z_alpha: float = Z_ALPHA_DEFAULT,
    z_beta: float = Z_BETA_DEFAULT,
    t_max_days: float = 7300.0,
) -> float:
    """First structure-time (days) at which the cumulative change since the
    baseline epoch is detectable, comparing the window ending at time t
    against a baseline window of equal length. Returns inf if never within
    ``t_max_days``. Time is quantised to whole windows (a change cannot be
    declared mid-window)."""
    n = muons_per_voxel_column(window_days, flux_per_cm2_min, ell_mm, acceptance)
    thresh = min_detectable_dlambda(n, ell_mm, Lambda_path, z_alpha, z_beta)
    k = 1
    while k * window_days <= t_max_days:
        t = k * window_days
        if abs(delta_lambda_of_t(t)) >= thresh:
            return t
        k += 1
    return math.inf


def rust_detection_delay_days(
    icorr_uA_cm2: float,
    window_days: float,
    r0_mm: float = 15.0,
    rv: float = 3.0,
    t_init_days: float = 0.0,
    **bound_kwargs,
) -> float:
    """Detection delay for Faraday-law corrosion of one bar (scattering
    channel, CRLB-optimal detector). Uses the same kinetics as the scene
    generator (11.6 um/yr radius loss per uA/cm^2; rust volume ratio rv)."""
    from ..scenes.degradation import rust_radius_from_volume_balance, steel_radius_at

    def dlam(t_days: float) -> float:
        rs = steel_radius_at(t_days, r0_mm, t_init_days, icorr_uA_cm2)
        rr = rust_radius_from_volume_balance(r0_mm, rs, rv)
        return delta_lambda_rust(r0_mm, rs, rr)

    return detection_delay_days(dlam, window_days, **bound_kwargs)
