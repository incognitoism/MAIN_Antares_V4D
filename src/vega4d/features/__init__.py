"""vega4d.features — hits -> paper-1-compatible feature tensors and HDF5 datasets.

Pipeline: tracks (line fits) -> poca (scattering vertex) -> voxelize
(Stream 1 [9,20,20,20] + Stream 2 [40,20,20,20], contract section 8) ->
dataset (per-trajectory HDF5, contract section 9).
"""

from .voxelize import featurize_window  # noqa: F401
from .poca import poca_lines  # noqa: F401

__all__ = ["featurize_window", "poca_lines"]
