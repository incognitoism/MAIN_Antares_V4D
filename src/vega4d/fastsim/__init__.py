"""vega4d.fastsim — fast Highland-scattering Monte Carlo engine.

Produces contract section 6 hits files from scene JSONs in seconds instead of
Geant4 hours. Physics fidelity: multiple scattering (Highland/Lynch-Dahl),
continuous ionisation loss, straight-line air transport; secondaries are a
*parameterized approximation* (see fastsim.secondaries docstring).

The transport core never imports vega4d.scenes at module level: geometry is
injected as a `material_fn` callable so it runs standalone in unit tests.
"""

from .engine import simulate_scene  # noqa: F401

__all__ = ["simulate_scene"]
