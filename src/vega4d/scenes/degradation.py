"""Degradation kinetics (contract §7). Defaults live in configs/degradation.yaml.

Physical models and literature:

* Two-phase service-life model (initiation then propagation):
  K. Tuutti, *Corrosion of Steel in Concrete*, CBI Research Report 4.82,
  Swedish Cement and Concrete Research Institute, Stockholm, 1982.
* Chloride ingress as 1-D Fickian diffusion with erfc profile,
  C(x,t) = Cs * erfc(x / (2*sqrt(D*t))):
  M. Collepardi, A. Marcialis, R. Turriziani, "Penetration of chloride ions
  into cement pastes and concretes", J. Am. Ceram. Soc. 55 (1972) 534-535.
  Initiation when C reaches the critical content Ccrit ~ 0.4 % wt cement.
* Faraday's law section loss: a corrosion current density of 1 uA/cm^2
  removes ~11.6 um of steel radius per year:
  C. Andrade, C. Alonso, "On-site measurements of corrosion rate of
  reinforcements", Constr. Build. Mater. 15 (2001) 141-145. Typical
  i_corr in [0.1, 10] uA/cm^2.
* Rust occupies 2-4x the volume of the consumed steel (hydrated oxides);
  expansion drives cover cracking/delamination:
  Y. Liu, R.E. Weyers, "Modeling the time-to-corrosion cracking in chloride
  contaminated reinforced concrete structures", ACI Mater. J. 95 (1998)
  675-681.
* Capillary moisture uptake advances ~ sqrt(t) (sharp-front sorptivity):
  C. Hall, "Water sorptivity of mortars and concretes: a review",
  Mag. Concr. Res. 41 (1989) 51-61. We reuse the erfc-front form for the
  moisture ingress depth for consistency with the chloride model.

All functions are scalar (floats in / float out), deterministic and
side-effect free. Units: mm, days unless stated; D in m^2/s.
"""

from __future__ import annotations

import math

from scipy.special import erfc, erfcinv

SECONDS_PER_DAY = 86400.0
DAYS_PER_YEAR = 365.25

#: Faraday-law radius loss rate: mm of radius per year per (uA/cm^2)
#: (11.6 um/yr per uA/cm^2, Andrade & Alonso 2001).
FARADAY_MM_PER_YR_PER_UA_CM2 = 11.6e-3


def chloride_concentration(x_mm: float, t_days: float, D_m2_s: float, Cs: float) -> float:
    """Chloride content C(x,t) = Cs*erfc(x/(2*sqrt(D*t))) (% wt cement).

    Collepardi et al. 1972 (Fick's 2nd law, constant surface content Cs,
    semi-infinite medium). x measured inward from the exposed face.
    """
    if t_days <= 0.0:
        return Cs if x_mm <= 0.0 else 0.0
    x_m = x_mm * 1e-3
    t_s = t_days * SECONDS_PER_DAY
    return float(Cs * erfc(x_m / (2.0 * math.sqrt(D_m2_s * t_s))))


def chloride_front_depth(t_days: float, D_m2_s: float, Cs: float, Ccrit: float) -> float:
    """Depth (mm) at which C(x,t) = Ccrit; grows proportional to sqrt(t).

    x_front = 2*sqrt(D*t) * erfcinv(Ccrit/Cs). Returns 0 if t<=0, +inf if
    Ccrit <= 0, and 0 if Ccrit >= Cs (the front never detaches from the
    surface... i.e. the critical level is met only at x=0 or never; we
    return 0 for Ccrit >= Cs).
    """
    if t_days <= 0.0:
        return 0.0
    if Ccrit <= 0.0:
        return math.inf
    ratio = Ccrit / Cs
    if ratio >= 1.0:
        return 0.0
    t_s = t_days * SECONDS_PER_DAY
    x_m = 2.0 * math.sqrt(D_m2_s * t_s) * float(erfcinv(ratio))
    return x_m * 1e3


def initiation_time_days(cover_mm: float, D_m2_s: float, Cs: float, Ccrit: float) -> float:
    """Tuutti (1982) initiation time: first t with C(cover, t) >= Ccrit.

    Inverts the erfc front: t = (cover / (2*sqrt(D)*erfcinv(Ccrit/Cs)))^2.
    Returns +inf if Ccrit >= Cs (never initiates), 0 if cover <= 0.
    """
    if cover_mm <= 0.0:
        return 0.0
    ratio = Ccrit / Cs
    if ratio >= 1.0:
        return math.inf
    if ratio <= 0.0:
        return 0.0
    k = 2.0 * math.sqrt(D_m2_s) * float(erfcinv(ratio))  # m / sqrt(s)
    t_s = (cover_mm * 1e-3 / k) ** 2
    return t_s / SECONDS_PER_DAY


def effective_chloride_D(D_ref_m2_s: float, moisture_saturation: float, dry_factor: float = 0.2) -> float:
    """Moisture-scaled diffusivity (contract §7 'moisture-scaled').

    Chloride diffusion needs pore water; we scale linearly between
    ``dry_factor * D_ref`` at saturation 0 and ``D_ref`` at saturation 1
    (simple documented engineering approximation).
    """
    s = min(1.0, max(0.0, moisture_saturation))
    return D_ref_m2_s * (dry_factor + (1.0 - dry_factor) * s)


def steel_radius_at(t_days: float, r0_mm: float, t_init_days: float, icorr_uA_cm2: float) -> float:
    """Steel core radius after uniform Faraday-law loss (Andrade & Alonso).

    r_s(t) = r0                                   for t <= t_init
           = max(0, r0 - rate*(t - t_init))       for t >  t_init
    with rate = 11.6 um/yr per uA/cm^2 * i_corr.
    """
    if t_days <= t_init_days or icorr_uA_cm2 <= 0.0:
        return r0_mm
    rate_mm_per_day = FARADAY_MM_PER_YR_PER_UA_CM2 * icorr_uA_cm2 / DAYS_PER_YEAR
    return max(0.0, r0_mm - rate_mm_per_day * (t_days - t_init_days))


def rust_radius_from_volume_balance(r0_mm: float, r_steel_mm: float, rv: float) -> float:
    """Outer rust radius from exact per-unit-length volume balance (§7).

    pi*(r_rust^2 - r_s^2) = (rv - 1) * pi*(r0^2 - r_s^2), rv in [2, 4]
    (Liu & Weyers 1998), hence
    r_rust = sqrt(r_s^2 + (rv - 1)*(r0^2 - r_s^2)).
    Pristine bar (r_s == r0) gives r_rust == r0.
    """
    if r_steel_mm > r0_mm:
        raise ValueError(f"r_steel_mm ({r_steel_mm}) must be <= r0_mm ({r0_mm})")
    if rv < 1.0:
        raise ValueError(f"rust expansion ratio rv must be >= 1, got {rv}")
    return math.sqrt(r_steel_mm**2 + (rv - 1.0) * (r0_mm**2 - r_steel_mm**2))


def rust_thickness_at(t_days: float, r0_mm: float, t_init_days: float,
                      icorr_uA_cm2: float, rv: float) -> float:
    """Rust annulus thickness r_rust - r_steel at time t (mm)."""
    rs = steel_radius_at(t_days, r0_mm, t_init_days, icorr_uA_cm2)
    return rust_radius_from_volume_balance(r0_mm, rs, rv) - rs


def delamination_onset_time_days(
    r0_mm: float,
    t_init_days: float,
    icorr_uA_cm2: float,
    rv: float,
    thickness_threshold_mm: float = 0.05,
) -> float:
    """First time the rust annulus thickness exceeds the hoop-stress proxy
    threshold (contract §7 'delamination onset').

    The critical expansive-rust layer needed to crack the cover is of order
    10-100 um (Liu & Weyers 1998); default 0.05 mm. Solved by bisection on
    the monotone thickness(t) (returns +inf if corrosion never initiates or
    i_corr <= 0).
    """
    if math.isinf(t_init_days) or icorr_uA_cm2 <= 0.0 or rv <= 1.0:
        return math.inf
    lo = t_init_days
    hi = t_init_days + 200.0 * DAYS_PER_YEAR
    if rust_thickness_at(hi, r0_mm, t_init_days, icorr_uA_cm2, rv) < thickness_threshold_mm:
        return math.inf
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if rust_thickness_at(mid, r0_mm, t_init_days, icorr_uA_cm2, rv) >= thickness_threshold_mm:
            hi = mid
        else:
            lo = mid
    return hi


def logistic_growth(t_days: float, t_onset_days: float, k_per_day: float,
                    L_max: float, L0: float) -> float:
    """Logistic growth law used for delamination lateral extent and crack
    half-length (contract §7 'lateral logistic growth', 'linear->logistic').

    L(t) = L_max / (1 + ((L_max - L0)/L0) * exp(-k*(t - t_onset))) for
    t >= t_onset, else 0. Starts at L0, initially ~exponential/linear,
    saturates at L_max. Verhulst logistic; the early-time regime is
    approximately linear with slope k*L0*(1 - L0/L_max).
    """
    if t_days < t_onset_days:
        return 0.0
    if L0 <= 0.0 or L0 >= L_max:
        raise ValueError("logistic_growth requires 0 < L0 < L_max")
    a = (L_max - L0) / L0
    return L_max / (1.0 + a * math.exp(-k_per_day * (t_days - t_onset_days)))


def crack_half_length(t_days: float, t_start_days: float, k_per_day: float,
                      L_max_mm: float, L0_mm: float) -> float:
    """Crack half-length growth (linear early phase then logistic
    saturation, contract §7). Thin alias of :func:`logistic_growth`."""
    return logistic_growth(t_days, t_start_days, k_per_day, L_max_mm, L0_mm)


def moisture_front_depth(t_days: float, D_m2_s: float, threshold: float = 0.5) -> float:
    """Moisture ingress depth (mm) from an exposed face at time t.

    Sharp-front sorptivity behaviour advances as sqrt(t) (Hall 1989); we use
    the same erfc form as chloride with relative saturation
    S(x,t) = erfc(x/(2*sqrt(D*t))) and report the depth where S = threshold:
    x = 2*sqrt(D*t)*erfcinv(threshold).
    """
    if t_days <= 0.0:
        return 0.0
    if not (0.0 < threshold < 1.0):
        raise ValueError("threshold must be in (0, 1)")
    t_s = t_days * SECONDS_PER_DAY
    return 2.0 * math.sqrt(D_m2_s * t_s) * float(erfcinv(threshold)) * 1e3


def moisture_time_to_depth_days(depth_mm: float, D_m2_s: float, threshold: float = 0.5) -> float:
    """Inverse of :func:`moisture_front_depth`: days for the front to reach
    ``depth_mm``."""
    if depth_mm <= 0.0:
        return 0.0
    k = 2.0 * math.sqrt(D_m2_s) * float(erfcinv(threshold))  # m / sqrt(s)
    return (depth_mm * 1e-3 / k) ** 2 / SECONDS_PER_DAY


# ----------------------------------------------------------------------------- exposure class

#: EN 206 chloride exposure classes from the surface chloride content the
#: trajectory was generated with (% by weight of cement). The class boundaries
#: are a PLACEHOLDER set on 2026-12-15, to be replaced by the civil
#: co-author's: EN 206 defines the classes by environment (XD: chlorides other
#: than sea water; XS: sea water; 1 = moderate / airborne, 2 = wet or
#: submerged, 3 = cyclic wet-dry / tidal-splash), not by a chloride number.
EXPOSURE_CLASS_CS_BOUNDS_PCT = (1.0, 1.5)        # < 1.0: class 1; < 1.5: class 2; else 3
EXPOSURE_NO_CHLORIDE = "no_chloride"


def exposure_class(kinetics, source: str = "deicing",
                   bounds_pct=EXPOSURE_CLASS_CS_BOUNDS_PCT) -> str:
    """EN 206 class label of a trajectory from its chloride parameters.

    ``kinetics``: the trajectory's kinetics record. Trajectories generated
    without a surface chloride content (crack, moisture, honeycomb, healthy)
    get ``"no_chloride"``: the model applies no chloride load to them.
    ``source``: ``"deicing"`` -> XD family, ``"marine"`` -> XS family.
    """
    cs = (kinetics or {}).get("Cs_pct")
    if cs is None:
        return EXPOSURE_NO_CHLORIDE
    if source not in ("deicing", "marine"):
        raise ValueError("source must be 'deicing' or 'marine'")
    family = "XD" if source == "deicing" else "XS"
    lo, hi = bounds_pct
    return f"{family}{1 if float(cs) < lo else 2 if float(cs) < hi else 3}"
