"""Guarantee layer and classical baselines (prompt B (b), (c)).

``scores``     films -> per-voxel standardised scores against the state-0 burn-in
``conformal``  structure-level calibration: fixed-horizon conformal test and an
               anytime-valid e-process, both on the maximum over voxels
``baselines``  frame-pair z-test, per-voxel CUSUM and GLR with Bonferroni, and
               a spatial scan score that is calibrated by ``conformal``
"""

from .baselines import (
    BonferroniResult,
    cusum_test,
    cusum_threshold,
    frame_pair_ztest,
    glr_test,
    glr_threshold,
    scan_score,
)
from .conformal import (
    Alarm,
    ConformalEProcess,
    ConformalHorizon,
    conformal_quantile,
    conformal_rank,
    structure_path,
)
from .scores import Film, burn_in_z, film_from_h5

__all__ = [
    "Film", "burn_in_z", "film_from_h5",
    "Alarm", "ConformalHorizon", "ConformalEProcess", "conformal_quantile", "conformal_rank", "structure_path",
    "BonferroniResult", "frame_pair_ztest", "cusum_test", "cusum_threshold", "glr_test",
    "glr_threshold", "scan_score",
]
