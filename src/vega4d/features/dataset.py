"""Per-trajectory HDF5 dataset assembly (contract section 9, layout 2).

``traj_{id}.h5`` (T = states that have hits, W = windows per state):
    features_s1  float32 [T, W, 9, 20, 20, 20]   (gzip)
    features_s2  float32 [T, W, 40, 20, 20, 20]  (gzip)
    labels, change (= change_from_prev), frac            [T, 20, 20, 20]
    change_since_t0, change_geometric, change_chemical,
    rust_frac, steel_loss_frac, dvol_frac, scat_density_per_cm,
    d_scat_density_per_cm, zeff, d_zeff                  [T, 20, 20, 20]
        (extended ground truth, contract section 4a; present when the
        ``*_gtx.npz`` files are found, attr ``has_gtx``)
    agg/{features_s1 [T,L,9,...], features_s2 [T,L,40,...], n_windows [L],
         livetime_days [T,L]}   within-state aggregates: the first k windows of
        a state pooled, k = 1, 2, 4, ..., W (see within_state_aggregates)
    window/{n_primaries, n_candidates, n_six_plane, n_accepted, n_secondary_detected,
            n_absorbed, seed, livetime_days, wall_seconds,
            nuisance_json}                                       [T, W]
    state/{t_days, step_index, scene_id, livetime_days}         [T]
attrs: see ``TRAJECTORY_ATTRS`` and contract section 9.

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
from .voxelize import DEFAULT_RESPONSE, S1_CHANNELS, S2_CHANNELS, featurize_window

__all__ = ["StepFiles", "discover_campaign", "build_trajectory_h5", "build_all",
           "read_trajectory_h5", "window_record", "H5_LAYOUT_VERSION", "RUN_KEYS",
           "GTX_DATASETS"]

#: Version of the h5 layout (independent of the hits/scene SCHEMA_VERSION).
H5_LAYOUT_VERSION = 2

#: Sidecar keys that describe the run, not the window. They must be the same
#: for every window of a file and are stored once as attrs.
RUN_KEYS = ("engine", "generator", "generation_area_cm2", "flux_window_per_cm2_min", "thrown_per_day",
            "site_normalisation", "geant4_version", "physics_list", "em_constructor",
            "physics_constructors", "production_cut_mm", "threads")

GTX_DATASETS = ("change_since_t0", "change_geometric", "change_chemical", "rust_frac",
                "steel_loss_frac", "dvol_frac", "scat_density_per_cm",
                "d_scat_density_per_cm", "zeff", "d_zeff")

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
    gtx_path: Path | None = None
    t_days: float | None = None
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


def _labels_dir(scenes_dir: Path, labels_dir) -> Path | None:
    """Where the ``*_gtx.npz`` files live: ``labels_dir`` if given, else the
    scenes directory itself, else a sibling ``labels_ext``."""
    if labels_dir is not None:
        return Path(labels_dir)
    if any(scenes_dir.glob("*_gtx.npz")):
        return scenes_dir
    sib = scenes_dir.parent / "labels_ext"
    return sib if sib.is_dir() else None


def trajectory_metadata(scenes_dir, labels_dir=None) -> dict[str, dict]:
    """{trajectory_id: {degradation_kind, seed, kinetics, onset_days, ...}} from
    ``campaign_manifest.json`` overlaid with ``labels_manifest.json``."""
    scenes_dir = Path(scenes_dir)
    out: dict[str, dict] = {}
    ldir = _labels_dir(scenes_dir, labels_dir)
    for path in (scenes_dir / "campaign_manifest.json",
                 ldir / "labels_manifest.json" if ldir else None):
        if path is None or not path.exists():
            continue
        try:
            trajs = json.loads(path.read_text()).get("trajectories", [])
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(trajs, list):
            continue
        for tr in trajs:
            if isinstance(tr, dict) and tr.get("trajectory_id"):
                rec = out.setdefault(str(tr["trajectory_id"]), {})
                rec.update({k: v for k, v in tr.items()
                            if k not in ("scenes", "steps", "scene_ids")
                            and not k.startswith("n_changed")})
                sc = tr.get("scenes")
                if (isinstance(sc, list) and len(sc) >= 2 and isinstance(sc[0], dict)
                        and "t_days" in sc[0]):
                    rec["frame_interval_days"] = (
                        (float(sc[-1]["t_days"]) - float(sc[0]["t_days"])) / (len(sc) - 1))
    return out


def discover_campaign(scenes_dir, hits_dir, labels_dir=None) -> dict[str, list[StepFiles]]:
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

    ldir = _labels_dir(scenes_dir, labels_dir)
    campaign: dict[str, list[StepFiles]] = {}
    for tid, step, sid in triples:
        sf = StepFiles(trajectory_id=tid, step_index=step, scene_id=sid)
        sp = scenes_dir / f"{sid}.json"
        sf.scene_path = sp if sp.exists() else None
        gt = scenes_dir / f"{sid}_gt.npz"
        sf.gt_path = gt if gt.exists() else None
        if ldir is not None:
            gtx = ldir / f"{sid}_gtx.npz"
            sf.gtx_path = gtx if gtx.exists() else None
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


def _step_t_days(sf: StepFiles) -> float:
    if sf.t_days is not None:
        return float(sf.t_days)
    if sf.scene_path is not None:
        try:
            return float(json.loads(sf.scene_path.read_text())["meta"]["t_days"])
        except (OSError, KeyError, ValueError):
            pass
    return float("nan")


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


def window_record(meta: dict, qc: dict, nuisance: dict | None = None) -> dict:
    """Everything the dataset keeps about one window: the sidecar (exposure,
    seed, run settings), the featurizer QC and the nuisances applied."""
    stats = meta.get("stats", {}) if isinstance(meta.get("stats"), dict) else {}
    rec = {
        "n_primaries": int(meta.get("n_primaries", -1)),
        # candidates drawn (what livetime is booked from); equals n_primaries
        # for an untargeted generator (contract §5, sidecar schema 0.2.0)
        "n_candidates": int(meta.get("n_candidates", meta.get("n_primaries", -1))),
        "seed": int(meta["seed"]) if meta.get("seed") is not None else -1,
        "livetime_days": float(meta.get("equivalent_livetime_days", float("nan"))),
        "wall_seconds": float(meta.get("wall_seconds", stats.get("wall_seconds", float("nan")))),
        "n_absorbed": int(meta.get("n_absorbed", stats.get("n_absorbed", -1))),
        "n_six_plane": int(qc.get("n_fitted", 0)),
        "n_accepted": int(qc.get("n_accepted", 0)),
        "n_secondary_detected": int(qc.get("n_secondary_detected", 0)),
        "nuisance": dict(nuisance or {}),
        "qc": dict(qc),
        "run": {k: meta[k] for k in RUN_KEYS if k in meta},
    }
    return rec


def _run_settings(records: list[tuple[str, dict]]) -> dict:
    """The run-level settings shared by every window; mixed values are refused."""
    out: dict = {}
    for key in RUN_KEYS:
        vals = {json.dumps(r["run"].get(key), sort_keys=True) for _, r in records}
        if len(vals) > 1:
            raise ValueError(
                f"windows of one trajectory disagree on {key!r}: {sorted(vals)}; "
                "a dataset file holds one engine and one physics configuration")
        v = json.loads(vals.pop())
        if v is not None:
            out[key] = v
    return out


def aggregate_levels(n_windows: int) -> list[int]:
    """Window counts of the within-state aggregates: 1, 2, 4, ... and W itself."""
    ks = []
    k = 1
    while k < n_windows:
        ks.append(k)
        k *= 2
    ks.append(n_windows)
    return ks


def within_state_aggregates(s1: np.ndarray, s2: np.ndarray):
    """Pool the first k windows of every state, k in ``aggregate_levels(W)``.

    The per-window tensors are per-voxel means over the window's accepted
    events (Stream 1 channel 8 is the event count), so the pooled mean is the
    count-weighted mean of the window means and the pooled count is the sum:
    the tensor a single window of k times the exposure would have given.
    Returns ``(agg_s1 [T,L,9,...], agg_s2 [T,L,40,...], levels)``."""
    t_steps, w = s1.shape[:2]
    levels = aggregate_levels(w)
    cnt = s1[:, :, 8].astype(np.float64)                       # [T, W, 20,20,20]
    ccum = np.cumsum(cnt, axis=1)
    w1 = np.cumsum(s1[:, :, :8].astype(np.float64) * cnt[:, :, None], axis=1)
    w2 = np.cumsum(s2.astype(np.float64) * cnt[:, :, None], axis=1)
    a1 = np.zeros((t_steps, len(levels)) + s1.shape[2:], dtype=np.float32)
    a2 = np.zeros((t_steps, len(levels)) + s2.shape[2:], dtype=np.float32)
    for li, k in enumerate(levels):
        c = ccum[:, k - 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            a1[:, li, :8] = np.where(c[:, None] > 0, w1[:, k - 1] / c[:, None], 0.0)
            a2[:, li] = np.where(c[:, None] > 0, w2[:, k - 1] / c[:, None], 0.0)
        a1[:, li, 8] = c
    return a1, a2, levels


def write_trajectory_h5(
    out_path: Path,
    trajectory_id: str,
    steps: list[StepFiles],
    s1: np.ndarray,
    s2: np.ndarray,
    records: list[list[dict]],
    traj_meta: dict | None = None,
    config_snapshot: dict | None = None,
    response: dict | None = None,
    extra_datasets: dict[str, np.ndarray] | None = None,
) -> Path:
    """Write one layout-2 trajectory file from already-computed tensors.

    ``records[t][w]`` is the :func:`window_record` of state t, window w. Used
    by the hits path below and by the streaming path (features computed by the
    simulation runner, hits never kept)."""
    t_steps, w = s1.shape[:2]
    labels = np.zeros((t_steps, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.uint8)
    change = np.zeros_like(labels)
    frac = np.zeros(labels.shape, dtype=np.float32)
    gtx: dict[str, np.ndarray] = {}
    has_gtx = all(sf.gtx_path is not None for sf in steps)
    for ti, sf in enumerate(steps):
        labels[ti], change[ti], frac[ti] = _load_gt(sf)
        if has_gtx:
            with np.load(sf.gtx_path) as g:
                for k in GTX_DATASETS:
                    arr = np.asarray(g[k])
                    gtx.setdefault(k, np.zeros((t_steps,) + arr.shape, dtype=arr.dtype))[ti] = arr

    flat = [(f"{sf.scene_id}_w{wi:03d}", records[ti][wi])
            for ti, sf in enumerate(steps) for wi in range(w)]
    run = _run_settings(flat)
    traj_meta = dict(traj_meta or {})
    response = dict(DEFAULT_RESPONSE, **(response or {}))
    t_days = np.array([_step_t_days(sf) for sf in steps], dtype=np.float64)

    def wgrid(key, dtype):
        return np.array([[records[ti][wi][key] for wi in range(w)] for ti in range(t_steps)],
                        dtype=dtype)

    for row in records:                                 # records written before schema 0.2.0
        for rec in row:
            rec.setdefault("n_candidates", rec.get("n_primaries", -1))

    livetime = wgrid("livetime_days", np.float64)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    str_dt = h5py.string_dtype()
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
        for k, arr in gtx.items():
            h5.create_dataset(k, data=arr, compression="gzip", compression_opts=4)
        for k, arr in (extra_datasets or {}).items():
            h5.create_dataset(k, data=arr, compression="gzip", compression_opts=4)

        # within-state aggregates over the first k windows (exposure ladder)
        a1, a2, levels = within_state_aggregates(s1, s2)
        ga = h5.create_group("agg")
        ga.create_dataset("features_s1", data=a1, compression="gzip", compression_opts=4,
                          chunks=(1, 1, S1_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N))
        ga.create_dataset("features_s2", data=a2, compression="gzip", compression_opts=4,
                          chunks=(1, 1, S2_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N))
        ga.create_dataset("n_windows", data=np.array(levels, dtype=np.int32))
        ga.create_dataset("livetime_days",
                          data=np.cumsum(livetime, axis=1)[:, [k - 1 for k in levels]])

        gw = h5.create_group("window")
        for key in ("n_primaries", "n_candidates", "n_six_plane", "n_accepted", "n_secondary_detected",
                    "n_absorbed", "seed"):
            gw.create_dataset(key, data=wgrid(key, np.int64))
        gw.create_dataset("livetime_days", data=livetime)
        gw.create_dataset("wall_seconds", data=wgrid("wall_seconds", np.float64))
        gw.create_dataset(
            "nuisance_json",
            data=np.array([[json.dumps(records[ti][wi]["nuisance"], sort_keys=True)
                            for wi in range(w)] for ti in range(t_steps)], dtype=object),
            dtype=str_dt)
        gs = h5.create_group("state")
        gs.create_dataset("t_days", data=t_days)
        gs.create_dataset("step_index", data=np.array([sf.step_index for sf in steps], np.int32))
        gs.create_dataset("scene_id", data=np.array([sf.scene_id for sf in steps], dtype=object),
                          dtype=str_dt)
        gs.create_dataset("livetime_days", data=livetime.sum(axis=1))

        a = h5.attrs
        a["schema_version"] = SCHEMA_VERSION
        a["h5_layout_version"] = H5_LAYOUT_VERSION
        a["trajectory_id"] = trajectory_id
        a["degradation_kind"] = str(traj_meta.get("degradation_kind", "unknown"))
        a["trajectory_seed"] = int(traj_meta.get("seed", -1))
        a["kinetics"] = json.dumps(traj_meta.get("kinetics", {}), sort_keys=True)
        a["world_material"] = str(traj_meta.get("kinetics", {}).get("world_material", "unknown"))
        a["onset_days"] = json.dumps(traj_meta.get("onset_days", {}), sort_keys=True)
        a["onset_steps"] = json.dumps(traj_meta.get("onset_steps", {}), sort_keys=True)
        t_on = traj_meta.get("t_onset_days")
        a["t_onset_days"] = float("nan") if t_on is None else float(t_on)
        on_step = traj_meta.get("onset_step")
        a["onset_step"] = -1 if on_step is None else int(on_step)
        if "exposure_class" in traj_meta:
            a["exposure_class"] = str(traj_meta["exposure_class"])
        # time grid (contract 9a): burn-in is every window of state 0; delays are
        # quantised to one frame
        a["burn_in_step"] = 0
        a["has_burn_in"] = bool(any(sf.step_index == 0 for sf in steps))
        fi = traj_meta.get("frame_interval_days")
        if fi is None and t_steps >= 2 and steps[-1].step_index != steps[0].step_index:
            fi = (t_days[-1] - t_days[0]) / (steps[-1].step_index - steps[0].step_index)
        a["frame_interval_days"] = float("nan") if fi is None else float(fi)
        a["has_gtx"] = bool(gtx)
        for key in RUN_KEYS:
            if key in run:
                v = run[key]
                a[key] = v if isinstance(v, (str, int, float)) else json.dumps(v)
        if "engine" not in run:
            a["engine"] = "unknown"
        a["secondary_ekin_min_mev"] = float(response["secondary_ekin_min_mev"])
        a["photon_conversion_prob"] = float(response["photon_conversion_prob"])
        a["seeds"] = json.dumps({k: (r["seed"] if r["seed"] >= 0 else None) for k, r in flat},
                                sort_keys=True)
        a["config"] = json.dumps(config_snapshot or {}, sort_keys=True)
        a["qc"] = json.dumps({k: r["qc"] for k, r in flat}, sort_keys=True)
        a["scene_ids"] = json.dumps([s.scene_id for s in steps])
    return out_path


def _out_path(out_dir, trajectory_id: str) -> Path:
    out_dir = Path(out_dir)
    if trajectory_id.startswith("traj_"):  # avoid traj_traj_0001.h5
        return out_dir / f"{trajectory_id}.h5"
    return out_dir / f"traj_{trajectory_id}.h5"


def build_trajectory_h5(
    trajectory_id: str,
    steps: list[StepFiles],
    out_dir,
    config_snapshot: dict | None = None,
    traj_meta: dict | None = None,
    response: dict | None = None,
) -> Path:
    """Featurize all (step, window) hits of one trajectory into traj_{id}.h5.

    States without any hits file are left out (a deep pair or a partial run
    is a valid dataset); ``state/step_index`` says which states are present."""
    steps = [s for s in steps if s.windows]
    if not steps:
        raise FileNotFoundError(
            f"trajectory {trajectory_id}: no hits files found for its scenes"
        )
    n_windows = {len(s.windows) for s in steps}
    if len(n_windows) != 1:
        raise ValueError(
            f"trajectory {trajectory_id}: inconsistent window counts per step: "
            f"{sorted((s.scene_id, len(s.windows)) for s in steps)}"
        )
    w = n_windows.pop()
    t_steps = len(steps)
    response = dict(DEFAULT_RESPONSE, **(response or {}))

    s1 = np.zeros((t_steps, w, S1_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)
    s2 = np.zeros((t_steps, w, S2_CHANNELS, VOXEL_N, VOXEL_N, VOXEL_N), dtype=np.float32)
    records: list[list[dict]] = []
    for ti, sf in enumerate(steps):
        row = []
        for wi, hp in enumerate(sf.windows):
            s1[ti, wi], s2[ti, wi], qc = featurize_window(hp, **response)
            row.append(window_record(_window_meta(hp), qc))
        records.append(row)
    return write_trajectory_h5(_out_path(out_dir, trajectory_id), trajectory_id, steps,
                               s1, s2, records, traj_meta, config_snapshot, response)


def build_all(scenes_dir, hits_dir, out_dir, config_snapshot: dict | None = None,
              labels_dir=None, response: dict | None = None):
    """Discover the campaign and build every trajectory HDF5 that has hits.
    Returns the paths written."""
    campaign = discover_campaign(scenes_dir, hits_dir, labels_dir)
    meta = trajectory_metadata(scenes_dir, labels_dir)
    with_hits = {tid: steps for tid, steps in campaign.items() if any(s.windows for s in steps)}
    if not with_hits:
        raise FileNotFoundError(f"no hits files in {hits_dir} match any scene of {scenes_dir}")
    return [
        build_trajectory_h5(tid, steps, out_dir, config_snapshot, meta.get(tid), response)
        for tid, steps in with_hits.items()
    ]


def read_trajectory_h5(path) -> dict:
    """Metadata of a layout-2 file as plain Python (no feature tensors):
    ``attrs`` (JSON attrs decoded), ``window`` and ``state`` arrays, dataset
    shapes. The round-trip reader for the audit probe and the WP4 loader."""
    json_attrs = ("kinetics", "onset_days", "onset_steps", "seeds", "config", "qc",
                  "scene_ids", "physics_constructors")
    out: dict = {"attrs": {}, "window": {}, "state": {}, "agg": {}, "shapes": {}}
    with h5py.File(path, "r") as h5:
        for k, v in h5.attrs.items():
            if k in json_attrs and isinstance(v, str):
                try:
                    v = json.loads(v)
                except json.JSONDecodeError:
                    pass
            elif isinstance(v, np.generic):
                v = v.item()
            out["attrs"][k] = v
        for grp in ("window", "state", "agg"):
            if grp in h5:
                for k, ds in h5[grp].items():
                    if ds.ndim > 2:                 # tensors are not metadata
                        out["shapes"][f"{grp}/{k}"] = tuple(ds.shape)
                        continue
                    arr = ds[()]
                    if arr.dtype.kind == "O":
                        arr = np.vectorize(lambda b: b.decode() if isinstance(b, bytes) else b,
                                           otypes=[object])(arr)
                    out[grp][k] = arr
        out["shapes"].update({k: tuple(ds.shape) for k, ds in h5.items()
                              if isinstance(ds, h5py.Dataset)})
    if "nuisance_json" in out["window"]:
        out["window"]["nuisance"] = np.vectorize(json.loads, otypes=[object])(
            out["window"]["nuisance_json"])
    return out
