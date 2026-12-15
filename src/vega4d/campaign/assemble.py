"""Feature store + ground truth -> layout-2 trajectory files.

Labels are attached here, from the ``*_gt.npz`` / ``*_gtx.npz`` files of the
scene and label directories as they are on disk at assembly time; a feature
file never contains a label. Re-assembling after a relabel therefore needs no
simulation.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..features.dataset import (
    StepFiles,
    _labels_dir,
    trajectory_metadata,
    write_trajectory_h5,
)
from ..features.voxelize import S1_CHANNELS, S2_CHANNELS
from .. import VOXEL_N
from .plan import Block, Plan
from .runner import read_features

__all__ = ["assemble_block", "assemble_all", "block_complete"]


def _feat(plan: Plan, block: Block, sid: str, w: int) -> Path:
    return plan.root / "features" / block.tag / f"feat_{sid}_w{w:03d}.npz"


def block_complete(plan: Plan, block: Block) -> bool:
    return all(_feat(plan, block, sid, w).with_suffix(".done").exists()
               for sid in block.scene_order for w in range(block.windows))


def assemble_block(plan: Plan, block: Block, out_dir: Path | None = None) -> list[Path]:
    out_dir = Path(out_dir) if out_dir else plan.root / "datasets" / block.name
    ldir = _labels_dir(block.scenes_dir, block.labels_dir)
    meta = trajectory_metadata(block.scenes_dir, block.labels_dir) if block.is_trajectory else {}
    paths = []
    for tid, states in block.groups.items():
        steps = []
        for step, sid, t_days in states:
            sf = StepFiles(trajectory_id=tid, step_index=step, scene_id=sid, t_days=t_days)
            sp = block.scenes_dir / f"{sid}.json"
            sf.scene_path = sp if sp.exists() else None
            gt = block.scenes_dir / f"{sid}_gt.npz"
            sf.gt_path = gt if gt.exists() else None
            if ldir is not None and (ldir / f"{sid}_gtx.npz").exists():
                sf.gtx_path = ldir / f"{sid}_gtx.npz"
            steps.append(sf)
        t_n, w_n = len(steps), block.windows
        s1 = np.zeros((t_n, w_n, S1_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)
        s2 = np.zeros((t_n, w_n, S2_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)
        records: list[list[dict]] = []
        for ti, sf in enumerate(steps):
            row = []
            for wi in range(w_n):
                s1[ti, wi], s2[ti, wi], rec = read_features(plan.root, _feat(plan, block, sf.scene_id, wi))
                row.append(rec)
            records.append(row)
        tmeta = dict(meta.get(tid, {}))
        if not block.is_trajectory:
            tmeta.setdefault("degradation_kind", "calibration")
        out = out_dir / (f"{tid}.h5" if tid.startswith(("traj_", "calib_")) else f"traj_{tid}.h5")
        write_trajectory_h5(out, tid, steps, s1, s2, records, tmeta, plan.config, plan.features)
        paths.append(out)
    return paths


def assemble_all(plan: Plan, only_complete: bool = True) -> dict[str, list[Path]]:
    out = {}
    for b in plan.blocks:
        if block_complete(plan, b) or not only_complete:
            out[b.name] = assemble_block(plan, b)
    return out
