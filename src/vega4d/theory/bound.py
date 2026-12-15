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

Cancellation, stated precisely. Let the observed variance be
sigma_obs^2 = k^2 (Lambda_static + ell * delta_lambda_v) + s, with
Lambda_static the path-integrated density of everything that does not change
(concrete, cage, a static honeycomb) and s any static additive term (detector
resolution, misalignment). Then

* in the MEAN the static terms cancel exactly: the between-epoch difference
  E[theta^2]_1 - E[theta^2]_0 = k^2 * ell * delta_lambda_v contains neither
  Lambda_static nor s;
* in the VARIANCE they do not cancel: each epoch's estimate has standard
  deviation Lambda_total / (ell sqrt(N)) with Lambda_total = Lambda_static +
  s/k^2 + (the change itself), so the noise of the difference is set by the
  TOTAL density on the path. A voxel under the cage is harder than one in
  plain concrete although the cage never changes.

The functions below therefore take the static path-integrated density as an
explicit input (``Lambda_path``; ``lambda_column`` builds it from a voxel
column of the ground truth) and add the dynamic change to it in the variance
of the later epoch (``d_Lambda``).

Multiplicity. The false-alarm level is family-wise: z_alpha = Phi^-1(1 -
alpha/m) (Bonferroni; Sidak available) over m = n_voxels * n_frames tests,
default alpha = 0.05 and m = 8,000 * 11, z = 4.87. The test is ONE-SIDED: the
sign of the change is fixed by the degradation kind (air and rust lower the
scattering density, moisture raises it), and the detectors' alternative is
directional in the same way. ``sided="two"`` gives 5.00 for a detector that
alarms on either sign.

Exposure. Crossings per voxel column per day = thrown-per-day of the source
plane (``vega4d.physics.flux``, the integral of the generated spectrum over
the generated window) * six-plane acceptance / 400 columns. The acceptance is
an explicit parameter; its default is the Geant4 measurement.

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

from scipy.stats import norm

from .. import SOURCE_HALF_MM, VOXEL_MM, VOXEL_N
from ..physics.flux import thrown_per_day
from ..physics.materials import MATERIALS

#: Family-wise false-alarm level and family size (voxels x frames after t0).
ALPHA_DEFAULT = 0.05
N_VOXELS = VOXEL_N ** 3
N_FRAMES_DEFAULT = 11
N_TESTS_DEFAULT = N_VOXELS * N_FRAMES_DEFAULT

#: Six-plane acceptance (fraction of thrown primaries with a hit on all six
#: planes). Geant4 11.3.2, FTFP_BERT, 0.1 mm cut: 9.29-9.37 % measured on
#: 2e5-primary runs (docs/GEANT4_SETTINGS.md). The fast engine gives 9.77 %.
ACCEPTANCE_GEANT4 = 0.093
ACCEPTANCE_FASTSIM = 0.0977

#: Source plane of the generator (contract section 5), cm^2.
SOURCE_AREA_CM2 = (2.0 * SOURCE_HALF_MM / 10.0) ** 2
N_COLUMNS = VOXEL_N ** 2


def z_alpha(alpha: float = ALPHA_DEFAULT, m: int = N_TESTS_DEFAULT,
            sided: str = "one", method: str = "bonferroni") -> float:
    """Critical z of a family-wise test over ``m`` hypotheses.

    Bonferroni: Phi^-1(1 - alpha/m); Sidak: Phi^-1((1 - alpha)^(1/m)).
    ``sided="two"`` halves the per-test level. z_alpha(0.05, 88000) = 4.87."""
    if not 0.0 < alpha < 1.0 or m < 1:
        raise ValueError("need 0 < alpha < 1 and m >= 1")
    if method == "bonferroni":
        per_test = alpha / m
    elif method == "sidak":
        per_test = -math.expm1(math.log1p(-alpha) / m)
    else:
        raise ValueError(f"unknown method {method!r}")
    if sided == "two":
        per_test /= 2.0
    elif sided != "one":
        raise ValueError("sided must be 'one' or 'two'")
    return float(norm.isf(per_test))


Z_ALPHA_DEFAULT = z_alpha()   # 4.87: 5 % family-wise over 8,000 voxels x 11 frames, one-sided
Z_BETA_DEFAULT = 1.2816       # 90 % detection power


# -----------------------------------------------------------------------------
# material shortcuts
# -----------------------------------------------------------------------------

def lam(material: str) -> float:
    """Scattering density lambda = 1/X0 of a contract material, in 1/mm."""
    return 1.0 / (MATERIALS[material].X0_cm * 10.0)


def lambda_concrete_column(height_mm: float = 1000.0) -> float:
    """Path-integrated Lambda of a pure-concrete vertical column (dimensionless)."""
    return lam("CONCRETE") * height_mm


def lambda_column(scat_density_per_cm, voxel_mm: float = VOXEL_MM) -> float:
    """Path-integrated Lambda of a vertical voxel column from its per-voxel
    scattering densities in 1/cm (``scat_density_per_cm[i, j, :]`` of the
    extended ground truth, contract section 4a). This is the static density
    the bound takes as input: 8.66 for plain concrete, more under the cage."""
    return float(np.sum(np.asarray(scat_density_per_cm, dtype=float)) / 10.0 * voxel_mm)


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


def sigma_delta_lambda(
    n_per_epoch: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
    d_Lambda: float = 0.0,
) -> float:
    """Standard deviation of the between-epoch difference of two per-voxel
    estimates, 1/mm. ``Lambda_path`` is the STATIC path-integrated density
    (both epochs); ``d_Lambda`` the dynamic change of the path integral in the
    later epoch (ell * delta_lambda for one changed voxel). The variance uses
    the total density of each epoch; nothing static cancels here."""
    if Lambda_path is None:
        Lambda_path = lambda_concrete_column()
    lam0, lam1 = Lambda_path, Lambda_path + d_Lambda
    if lam1 <= 0.0:
        raise ValueError("static + dynamic path-integrated density must be positive")
    if n_per_epoch <= 0:
        return math.inf
    return math.sqrt(lam0 ** 2 + lam1 ** 2) / (ell_mm * math.sqrt(n_per_epoch))


def min_detectable_dlambda(
    n_per_epoch: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
    z_alpha: float = Z_ALPHA_DEFAULT,
    z_beta: float = Z_BETA_DEFAULT,
    sign: int = 0,
) -> float:
    """Smallest between-epoch |delta lambda_v| detectable at the given test
    levels, with ``n_per_epoch`` muons through the voxel in each epoch. 1/mm.

    ``Lambda_path``: static path-integrated density (default: a plain
    concrete column). ``sign`` = 0 evaluates the variance at the static
    density in both epochs; -1 or +1 solves self-consistently for a deficit or
    an excess, whose own contribution changes the later epoch's variance (a
    deficit is slightly easier, an excess slightly harder)."""
    if Lambda_path is None:
        Lambda_path = lambda_concrete_column()
    sig0 = sigma_delta_lambda(n_per_epoch, ell_mm, Lambda_path)
    d = (z_alpha + z_beta) * sig0
    if sign == 0 or not math.isfinite(d):
        return d
    # threshold z_alpha * sigma under the null; power from sigma under the alternative
    for _ in range(50):
        sig1 = sigma_delta_lambda(n_per_epoch, ell_mm, Lambda_path,
                                  max(sign * d * ell_mm, -0.999 * Lambda_path))
        d_new = z_alpha * sig0 + z_beta * sig1
        if abs(d_new - d) <= 1e-14 * d:
            break
        d = d_new
    return d


def zscore_change(
    delta_lambda_eff: float,
    n_per_epoch: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
) -> float:
    """Expected two-sample z-score of a per-voxel change ``delta_lambda_eff``
    (variance at the static density in both epochs)."""
    return abs(delta_lambda_eff) / sigma_delta_lambda(n_per_epoch, ell_mm, Lambda_path)


def crossings_per_column_per_day(
    acceptance: float = ACCEPTANCE_GEANT4,
    site_normalisation: float = 1.0,
) -> float:
    """Six-plane muons per voxel column per day of exposure.

    thrown_per_day(source plane) * acceptance / 400 columns: 14,815 at the
    Geant4 acceptance 0.093, 15,564 at the fast engine's 0.0977. The thrown
    rate is imported from ``physics.flux`` (window integral of the generated
    spectrum, 6.37e7 per day for the 57,600 cm^2 plane); nothing is retyped
    here. It is the mean over the 400 columns."""
    return (thrown_per_day(SOURCE_AREA_CM2, site_normalisation=site_normalisation)
            * acceptance / N_COLUMNS)


def muons_per_voxel_column(
    window_days: float,
    acceptance: float = ACCEPTANCE_GEANT4,
    site_normalisation: float = 1.0,
) -> float:
    """Expected six-plane muon count through one voxel column per observation
    window of ``window_days`` of exposure."""
    return crossings_per_column_per_day(acceptance, site_normalisation) * window_days


# -----------------------------------------------------------------------------
# sequential laws (continuous exposure at a constant rate)
# -----------------------------------------------------------------------------

def _sigma_per_crossing(ell_mm: float, Lambda_path: float | None) -> float:
    if Lambda_path is None:
        Lambda_path = lambda_concrete_column()
    return Lambda_path / ell_mm


def min_detectable_step(
    T_days: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
    z_alpha: float = Z_ALPHA_DEFAULT,
    z_beta: float = Z_BETA_DEFAULT,
    acceptance: float = ACCEPTANCE_GEANT4,
    site_normalisation: float = 1.0,
) -> float:
    """Smallest accumulated change detectable from a record of total length
    ``T_days`` split into two halves (before / after): scales as T^(-1/2)."""
    n_half = muons_per_voxel_column(T_days / 2.0, acceptance, site_normalisation)
    return (z_alpha + z_beta) * math.sqrt(2.0) * _sigma_per_crossing(ell_mm, Lambda_path) \
        / math.sqrt(n_half)


def min_detectable_rate(
    T_days: float,
    ell_mm: float = VOXEL_MM,
    Lambda_path: float | None = None,
    z_alpha: float = Z_ALPHA_DEFAULT,
    z_beta: float = Z_BETA_DEFAULT,
    acceptance: float = ACCEPTANCE_GEANT4,
    site_normalisation: float = 1.0,
) -> float:
    """Smallest constant degradation RATE d(lambda_v)/dt detectable from a
    record of length ``T_days`` of continuous exposure, 1/mm/day.

    Least-squares slope of lambda_v(t) with crossings arriving at a constant
    rate r per day: Var(slope) = sigma_1^2 * 12 / (r T^3), sigma_1 the
    per-crossing standard deviation Lambda/ell. Scales as T^(-3/2): doubling
    the record resolves a rate 2.83 times smaller."""
    r = crossings_per_column_per_day(acceptance, site_normalisation)
    return (z_alpha + z_beta) * _sigma_per_crossing(ell_mm, Lambda_path) \
        * math.sqrt(12.0 / (r * T_days ** 3))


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
    bar_share: float = 1.0,
) -> float:
    """Effective per-voxel delta-lambda of a corroding bar segment vs the
    sound bar, mean-field over a voxel the bar crosses axially.

    Volume bookkeeping per unit bar length (areas in mm^2): sound state has
    steel pi r0^2; corroded state has steel pi r_s^2, rust annulus
    pi (r_r^2 - r_s^2) which fills former steel (r_s..r0) and displaces
    concrete (r0..r_r)::

        dLambdaVol/L = (A_s - A0) lam_S + A_r lam_R - (A_s + A_r - A0) lam_C

    Divided by the voxel cross-section to give the flux-averaged voxel value.
    ``bar_share`` is the fraction of the bar's cross-section inside the voxel
    column: 1 for a bar centred in a column; 0.25 in the Vega-4D geometry,
    where every bar axis lies on a voxel corner and its signal is split over
    four columns.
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
    return bar_share * dvol / (voxel_mm**2)


# -----------------------------------------------------------------------------
# detection delay
# -----------------------------------------------------------------------------

def detection_delay_days(
    delta_lambda_of_t: Callable[[float], float],
    window_days: float,
    acceptance: float = ACCEPTANCE_GEANT4,
    site_normalisation: float = 1.0,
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
    declared mid-window). This is the bound's own clock (continuous exposure,
    windows of any length); on the scene campaign's grid a delay is further
    quantised to one frame, 331.8 days (``vega4d.timegrid``).
    ``window_days`` is days of exposure per window; the
    change's sign is not used (|delta| against a one-sided threshold: the
    direction is taken as known, see the module docstring)."""
    n = muons_per_voxel_column(window_days, acceptance, site_normalisation)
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
    bar_share: float = 1.0,
    **bound_kwargs,
) -> float:
    """Detection delay for Faraday-law corrosion of one bar (scattering
    channel, CRLB-optimal detector). Uses the same kinetics as the scene
    generator (11.6 um/yr radius loss per uA/cm^2; rust volume ratio rv)."""
    from ..scenes.degradation import rust_radius_from_volume_balance, steel_radius_at

    def dlam(t_days: float) -> float:
        rs = steel_radius_at(t_days, r0_mm, t_init_days, icorr_uA_cm2)
        rr = rust_radius_from_volume_balance(r0_mm, rs, rv)
        return delta_lambda_rust(r0_mm, rs, rr, bar_share=bar_share)

    return detection_delay_days(dlam, window_days, **bound_kwargs)
