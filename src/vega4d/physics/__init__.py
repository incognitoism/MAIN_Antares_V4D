"""vega4d.physics — material tables, multiple scattering, and cosmic muon flux.

Pure-numpy physics utilities shared by the fast engine (vega4d.fastsim) and
by analysis code. No dependency on vega4d.scenes or Geant4.
"""

from . import materials, highland, flux  # noqa: F401

__all__ = ["materials", "highland", "flux"]
