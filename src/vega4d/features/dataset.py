"""Per-trajectory HDF5 dataset assembly (contract section 9).

``traj_{id}.h5`` layout:
    features_s1  float32 [T, W, 9, 20, 20, 20]   (gzip)
    features_s2  float32 [T, W, 40, 20, 20, 20]  (gzip)
    labels       uint8   [T, 20, 20, 20]
    change       uint8   [T, 20, 20, 20]
    frac         float32 [T, 20, 20, 20]
attrs: schema_version, trajectory_id, engine, seeds (JSON string),
config (JSON string snapshot of the campaign config), qc (JSON string).

T x W ordering comes from the ``campaign_manifest.json`` written by
``vega4d-genscenes`` when available. The manifest format is treated leniently
(several plausible shapes accepted, see :func:`_scenes_from_manifest`); when
it is missing or unusable we fall back to scanning the scene JSONs' contract
section 3 ``meta`` blocks, and as a last resort to parsing
``{traj}_t{step}`` scene ids out of hit/scene filenames. Windows are ordered
by their filename index ``_w{window:03d}``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import h5py
import numpy as np

from .. import SCHEMA_VERSION, VOXEL_N
from .voxelize import S1_CHANNELS, S2_CHANNELS, featurize_window

__all__ = ["StepFiles", "discover_campaign", "build_trajectory_h5", "build_all"]

_HITS_RE = re.compile(r"^hits_(?P<scene>.+)_w(?P<window>\d{3})\.csv(\.gz)?$")
_SCENE_ID_RE = re.compile(r"^(?P<traj>.+)_t(?P<step>\d+)$")


@dataclass
class StepFiles:
    """One (trajectory, step): scene id, GT file, ordered window hit files."""

    trajectory_id: str
    step_index: int
    scene_id: str
    scene_path: Path | None = None
    gt_path: Path | None = None
    windows: list[Path] = field(default_factory=list)


# -----------------------------------------------------------------------------
# discovery
# -----------------------------------------------------------------------------

def _scenes_from_manifest(manifest: dict) -> list[tuple[str, int, str]] | None:
    """Extract (trajectory_id, step_index, scene_id) triples from a manifest.

    Accepted shapes (leniency by design — Agent B owns the writer):
      * {"trajectories": [{"trajectory_id": t, "scenes"|"steps"|"scene_ids":
            [<scene_id str> | {"scene_id": s, "step_index": i}, ...]}, ...]}
      * {"trajectories": {t: [<scene_id or dict>, ...], ...}}
      * {"scenes": [{"scene_id": s, "trajectory_id": t, "step_index": i}, ...]}
    Returns None if nothing usable is found.
    """
    out: list[tuple[str, int, str]] = []

    def scene_entry(traj: str, k: int, item) -> tuple[str, int, str] | None:
        if isinstance(item, str):
            sid = item
            step = k
        elif isinstance(item, dict):
            sid = item.get("scene_id") or item.get("id") or item.get("scene")
            if sid is None:
                return None
            step = int(item.get("step_index", item.get("step", k)))
        else:
            return None
        sid = str(sid)
        if not traj:
            m = _SCENE_ID_RE.match(sid)
            traj = m.group("traj") if m else sid
        return (str(traj), int(step), sid)

    trajs = manifest.get("trajectories")
    if isinstance(trajs, list):
        for tr in trajs:
            if not isinstance(tr, dict):
                continue
            tid = str(tr.get("trajectory_id") or tr.get("id") or "")
            items = tr.get("scenes") or tr.get("steps") or tr.get("scene_ids") or []
            for k, item in enumerate(items):
                ent = scene_entry(tid, k, item)
                if ent:
                    out.append(ent)
    elif isinstance(trajs, dict):
        for tid, items in trajs.items():
            for k, item in enumerate(items):
                ent = scene_entry(str(tid), k, item)
                if ent:
                    out.append(ent)
    if not out and isinstance(manifest.get("scenes"), list):
        for k, item in enumerate(manifest["scenes"]):
            ent = scene_entry("", k, item)
            if ent:
                out.append(ent)
    return out or None


def _scenes_from_scene_jsons(scenes_dir: Path) -> list[tuple[str, int, str]]:
    """Fallback: read contract section 3 meta blocks from scene JSONs."""
    out = []
    for p in sorted(scenes_dir.glob("*.json")):
        try:
            with open(p) as fh:
                obj = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(obj, dict) or "meta" not in obj or "world" not in obj:
            continue  # not a scene file (e.g. the manifest itself)
        meta = obj["meta"]
        sid = str(meta.get("scene_id", p.stem))
        tid = meta.get("trajectory_id")
        step = meta.get("step_index")
        if tid is None or step is None:
            m = _SCENE_ID_RE.match(sid)
            if m:
                tid = tid or m.group("traj")
                step = step if step is not None else int(m.group("step"))
            else:
                tid, step = tid or sid, step or 0
        out.append((str(tid), int(step), sid))
    return out


def _scenes_from_hit_names(hits_dir: Path) -> list[tuple[str, int, str]]:
    """Last resort: parse ``hits_{traj}_t{step}_w{k}.csv.gz`` filenames."""
    seen = {}
    for p in sorted(hits_dir.glob("hits_*_w*.csv*")):
        m = _HITS_RE.match(p.name)
        if not m:
            continue
        sid = m.group("scene")
        sm = _SCENE_ID_RE.match(sid)
        if sm:
            seen[sid] = (sm.group("traj"), int(sm.group("step")), sid)
        else:
            seen.setdefault(sid, (sid, 0, sid))
    return list(seen.values())


def discover_campaign(scenes_dir, hits_dir) -> dict[str, list[StepFiles]]:
    """Discover the campaign layout: {trajectory_id: [StepFiles by step]}.

    Order of authority: campaign_manifest.json > scene JSON meta blocks >
    hits filename parsing. Window files are attached from ``hits_dir`` and
    ordered by window index; GT npz and scene JSON paths from ``scenes_dir``.
    """
    scenes_dir = Path(scenes_dir)
    hits_dir = Path(hits_dir)

    triples = None
    manifest_path = scenes_dir / "campaign_manifest.json"
    if manifest_path.exists():
        try:
            with open(manifest_path) as fh:
                triples = _scenes_from_manifest(json.load(fh))
        except (OSError, json.JSONDecodeError):
            triples = None
    if not triples:
        triples = _scenes_from_scene_jsons(scenes_dir)
    if not triples:
        triples = _scenes_from_hit_names(hits_dir)
    if not triples:
        raise FileNotFoundError(
            f"no scenes discoverable from {scenes_dir} (manifest/scene JSONs) "
            f"or {hits_dir} (hit filenames)"
        )

    campaign: dict[str, list[StepFiles]] = {}
    for tid, step, sid in triples:
        sf = StepFiles(trajectory_id=tid, step_index=step, scene_id=sid)
        sp = scenes_dir / f"{sid}.json"
        sf.scene_path = sp if sp.exists() else None
        gt = scenes_dir / f"{sid}_gt.npz"
        sf.gt_path = gt if gt.exists() else None
        wins = []
        for p in hits_dir.glob(f"hits_{sid}_w*.csv*"):
            m = _HITS_RE.match(p.name)
            if m and m.group("scene") == sid:
                wins.append((int(m.group("window")), p))
        sf.windows = [p for _, p in sorted(wins)]
        campaign.setdefault(tid, []).append(sf)

    for tid in campaign:
        campaign[tid].sort(key=lambda s: s.step_index)
    return dict(sorted(campaign.items()))


# -----------------------------------------------------------------------------
# assembly
# -----------------------------------------------------------------------------

def _load_gt(sf: StepFiles) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    shape = (VOXEL_N, VOXEL_N, VOXEL_N)
    if sf.gt_path is None:
        return (
            np.zeros(shape, dtype=np.uint8),
            np.zeros(shape, dtype=np.uint8),
            np.zeros(shape, dtype=np.float32),
        )
    with np.load(sf.gt_path) as gt:
        return (
            np.asarray(gt["labels"], dtype=np.uint8),
            np.asarray(gt["change_from_prev"], dtype=np.uint8),
            np.asarray(gt["frac_degraded"], dtype=np.float32),
        )


def _window_meta(hits_path: Path) -> dict:
    meta_path = hits_path.with_name(
        hits_path.name.replace(".csv.gz", ".meta.json").replace(".csv", ".meta.json")
    )
    if meta_path.exists():
        try:
            with open(meta_path) as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def build_trajectory_h5(
    trajectory_id: str,
    steps: list[StepFiles],
    out_dir,
    config_snapshot: dict | None = None,
) -> Path:
    """Featurize all (step, window) hits of one trajectory into traj_{id}.h5."""
    if not steps:
        raise ValueError(f"trajectory {trajectory_id} has no steps")
    n_windows = {len(s.windows) for s in steps}
    if len(n_windows) != 1:
        raise ValueError(
            f"trajectory {trajectory_id}: inconsistent window counts per step: "
            f"{sorted((s.scene_id, len(s.windows)) for s in steps)}"
        )
    w = n_windows.pop()
    if w == 0:
        raise FileNotFoundError(
            f"trajectory {trajectory_id}: no hits files found for its scenes"
        )
    t_steps = len(steps)

    s1 = np.zeros((t_steps, w, S1_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)
    s2 = np.zeros((t_steps, w, S2_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)
    labels = np.zeros((t_steps, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.uint8)
    change = np.zeros_like(labels)
    frac = np.zeros((t_steps, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)

    qc_all: dict[str, dict] = {}
    seeds: dict[str, int | None] = {}
    engine = "unknown"
    for ti, sf in enumerate(steps):
        labels[ti], change[ti], frac[ti] = _load_gt(sf)
        for wi, hp in enumerate(sf.windows):
            f1, f2, qc = featurize_window(hp)
            s1[ti, wi] = f1
            s2[ti, wi] = f2
            qc_all[f"{sf.scene_id}_w{wi:03d}"] = qc
            meta = _window_meta(hp)
            seeds[f"{sf.scene_id}_w{wi:03d}"] = meta.get("seed")
            engine = meta.get("engine", engine)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"traj_{trajectory_id}.h5"
    if trajectory_id.startswith("traj_"):  # avoid traj_traj_0001.h5
        out_path = out_dir / f"{trajectory_id}.h5"

    with h5py.File(out_path, "w") as h5:
        h5.create_dataset(
            "features_s1", data=s1, compression="gzip", compression_opts=4,
            chunks=(1, 1, S1_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N),
        )
        h5.create_dataset(
            "features_s2", data=s2, compression="gzip", compression_opts=4,
            chunks=(1, 1, S2_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N),
        )
        h5.create_dataset("labels", data=labels, compression="gzip", compression_opts=4)
        h5.create_dataset("change", data=change, compression="gzip", compression_opts=4)
        h5.create_dataset("frac", data=frac, compression="gzip", compression_opts=4)
        h5.attrs["schema_version"] = SCHEMA_VERSION
        h5.attrs["trajectory_id"] = trajectory_id
        h5.attrs["engine"] = engine
        h5.attrs["seeds"] = json.dumps(seeds, sort_keys=True)
        h5.attrs["config"] = json.dumps(config_snapshot or {}, sort_keys=True)
        h5.attrs["qc"] = json.dumps(qc_all, sort_keys=True)
        h5.attrs["scene_ids"] = json.dumps([s.scene_id for s in steps])
    return out_path


def build_all(scenes_dir, hits_dir, out_dir, config_snapshot: dict | None = None):
    """Discover the campaign and build every trajectory HDF5. Returns paths."""
    campaign = discover_campaign(scenes_dir, hits_dir)
    return [
        build_trajectory_h5(tid, steps, out_dir, config_snapshot)
        for tid, steps in campaign.items()
    ]
