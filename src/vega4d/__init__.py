"""Vega-4D: degradation-resolved cosmic-ray muon tomography simulation workbench.

Canonical geometry constants (contract §1). Every module imports these from here;
the Geant4 app mirrors them in sim/include/Vega4DGeometry.hh.
"""

__version__ = "0.1.0"
SCHEMA_VERSION = "0.1.0"

# --- Geometry (mm) ---
BLOCK_HALF_MM = 500.0
VOXEL_N = 20
VOXEL_MM = 50.0

# Tracking planes, plane_id 0..5 (upper station top->down, lower station top->down)
PLANES_Z_MM = (800.0, 700.0, 600.0, -600.0, -700.0, -800.0)
PLANE_HALF_MM = 800.0
UPPER_PLANE_IDS = (0, 1, 2)
LOWER_PLANE_IDS = (3, 4, 5)

# Muon source plane
SOURCE_Z_MM = 2500.0
SOURCE_HALF_MM = 1200.0

# Rebar cage: 7x7 vertical bars
REBAR_XY_MM = (-450.0, -300.0, -150.0, 0.0, 150.0, 300.0, 450.0)
REBAR_R_MM = 15.0

# Ground-truth class map (contract §4)
CLASS_NAMES = (
    "concrete", "honeycomb", "shear", "corrosion",
    "delamination", "rebar", "moisture", "crack",
)
