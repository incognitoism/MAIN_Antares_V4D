"""Multiple Coulomb scattering: Highland / Lynch-Dahl width.

The projected (plane) scattering-angle width for a particle of momentum ``p``,
velocity ``beta`` and unit charge crossing ``x/X0`` radiation lengths:

    sigma_theta = (13.6 MeV / (beta * c * p)) * sqrt(x/X0) * [1 + 0.038 ln(x/X0)]

References
----------
* V.L. Highland, "Some practical remarks on multiple scattering",
  Nucl. Instrum. Methods 129 (1975) 497 (original 14.1 MeV/17.5 % form).
* G.R. Lynch & O.I. Dahl, "Approximations to multiple Coulomb scattering",
  Nucl. Instrum. Methods B58 (1991) 6 (13.6 MeV / 0.038 refit, 11 % accuracy
  for 1e-3 < x/X0 < 100).
* Particle Data Group, Review of Particle Physics, "Passage of particles
  through matter", multiple-scattering section (eq. 34.16 in recent editions).

Conventions
-----------
* ``sigma_theta`` is the *projected* (plane) angle width theta_0. The space
  (polar 3-D) angle has width sqrt(2) * theta_0 because the two projected
  angles are independent: theta_space^2 ~ theta_x^2 + theta_y^2.
* The logarithmic bracket is formally valid for 1e-3 < x/X0 < 100. When a path
  is subdivided into substeps, evaluating the bracket per substep
  underestimates the composed width (the formula is not additive in
  quadrature); callers that step should pass the cumulative traversed
  ``x_over_X0_log`` so the bracket tracks the full path — this is the standard
  subdivision fix motivated by Lynch & Dahl and is what fastsim.transport does.
* Guards: x/X0 <= 0 returns 0; the bracket argument is clipped to
  [1e-4, 1e3] and the bracket floored at 0 so tiny steps can never produce a
  negative width.
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "HIGHLAND_MEV",
    "HIGHLAND_LOG_COEFF",
    "sigma_theta",
    "sigma_theta_space",
    "projected_to_space",
    "space_to_projected",
]

HIGHLAND_MEV = 13.6  # MeV (Lynch-Dahl refit constant)
HIGHLAND_LOG_COEFF = 0.038

_LOG_CLIP_LO = 1e-4
_LOG_CLIP_HI = 1e3


def sigma_theta(p_MeV, beta, x_over_X0, x_over_X0_log=None):
    """Projected (plane) Highland width theta_0 in radians.

    Parameters
    ----------
    p_MeV : array_like
        Momentum in MeV/c.
    beta : array_like
        v/c.
    x_over_X0 : array_like
        Thickness of this step in radiation lengths (drives the sqrt term).
    x_over_X0_log : array_like, optional
        Thickness in radiation lengths used inside the logarithmic bracket.
        Default: same as ``x_over_X0``. Steppers should pass the cumulative
        path here (see module docstring).

    Returns
    -------
    ndarray or float — sigma of the *projected* scattering angle [rad].
    """
    p = np.asarray(p_MeV, dtype=float)
    b = np.asarray(beta, dtype=float)
    x = np.maximum(np.asarray(x_over_X0, dtype=float), 0.0)
    xlog = x if x_over_X0_log is None else np.asarray(x_over_X0_log, dtype=float)
    bracket = 1.0 + HIGHLAND_LOG_COEFF * np.log(
        np.clip(xlog, _LOG_CLIP_LO, _LOG_CLIP_HI)
    )
    bracket = np.maximum(bracket, 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        sig = (HIGHLAND_MEV / (b * p)) * np.sqrt(x) * bracket
    return np.where(x > 0.0, sig, 0.0) if np.ndim(sig) else (sig if x > 0 else 0.0)


def sigma_theta_space(p_MeV, beta, x_over_X0, x_over_X0_log=None):
    """Space (3-D polar) angle width = sqrt(2) x projected width [rad]."""
    return np.sqrt(2.0) * sigma_theta(p_MeV, beta, x_over_X0, x_over_X0_log)


def projected_to_space(sigma_projected):
    """theta_0(plane) -> theta_0(space): multiply by sqrt(2)."""
    return np.sqrt(2.0) * np.asarray(sigma_projected, dtype=float)


def space_to_projected(sigma_space):
    """theta_0(space) -> theta_0(plane): divide by sqrt(2)."""
    return np.asarray(sigma_space, dtype=float) / np.sqrt(2.0)
