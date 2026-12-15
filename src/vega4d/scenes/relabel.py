"""``vega4d-relabel`` — extended ground truth for an existing scene campaign.

    vega4d-relabel --scenes data_full/scenes --out data_full/labels_ext [--jobs 8]

Reads ``campaign_manifest.json``, the scene JSONs and the stored
``*_gt.npz`` labels; writes ``{scene_id}_gtx.npz`` (see
:mod:`vega4d.scenes.labels`) and ``labels_manifest.json`` (kinetics and onset
times per trajectory) into ``--out``. Nothing in ``--scenes`` is written.

Geometry always comes from the scene JSON on disk. The kinetics (onset
times, icorr, L_max, ...) are not stored there, so each trajectory is also
re-generated in memory from its manifest seed, and the re-generated scenes
must equal the files on disk: same structure, every number within
``REL_TOL``. (Byte equality is not required: scenes written on another
platform differ in the last bit of exp/log/erfcinv results, about 1e-15 mm.)
A real mismatch means the generator or its configuration has moved since
the scenes were written: the tool reports it and exits 2 without writing
that trajectory.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from vega4d import SCHEMA_VERSION
from vega4d.scenes import labels as lab
from vega4d.scenes.io import load_scene, scene_json_bytes
from vega4d.scenes.trajectories import (
    _deep_merge,
    generate_trajectory,
    load_degradation_defaults,
)


REL_TOL = 1e-9


def same_within(a: Any, b: Any, tol: float = REL_TOL) -> bool:
    """Structural equality of two JSON values, numbers within ``tol``."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_within(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same_within(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool) or isinstance(a, str) or isinstance(b, str):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol * max(1.0, abs(a), abs(b))
    return a == b


def _one(job: dict[str, Any]) -> dict[str, Any]:
    scenes_dir, out_dir = Path(job["scenes_dir"]), Path(job["out_dir"])
    tr = job["traj"]
    params = dict(job["params"])
    params["trajectory_id"] = tr["trajectory_id"]
    info: dict[str, Any] = {}
    scenes = generate_trajectory(tr["degradation_kind"], tr["seed"], T=job["T"],
                                 t_span_days=job["t_span"], params=params,
                                 kinetics_out=info)
    mismatched, n_bytes_equal = [], 0
    for s, e in zip(scenes, tr["scenes"]):
        mine, disk = scene_json_bytes(s), (scenes_dir / e["scene_file"]).read_bytes()
        if mine == disk:
            n_bytes_equal += 1
        elif not same_within(json.loads(mine), json.loads(disk)):
            mismatched.append(s.meta.scene_id)
    rec = {"trajectory_id": tr["trajectory_id"], "degradation_kind": tr["degradation_kind"],
           "seed": tr["seed"], **info, "mismatched": mismatched,
           "n_scenes_byte_identical": n_bytes_equal}
    scenes = [load_scene(scenes_dir / e["scene_file"]) for e in tr["scenes"]]
    if mismatched:
        return rec
    labels = []
    for e in tr["scenes"]:
        with np.load(scenes_dir / e["gt_file"]) as gt:
            labels.append(np.asarray(gt["labels"]))
    gtx = lab.extended_ground_truth(scenes, labels, job["label_config"])
    for e, arrays in zip(tr["scenes"], gtx):
        lab.write_gtx(out_dir / f"{e['scene_id']}_gtx.npz", arrays)
    rec["n_changed_since_t0"] = [int(a["change_since_t0"].sum()) for a in gtx]
    rec["n_changed_geometric"] = [int(a["change_geometric"].sum()) for a in gtx]
    rec["n_changed_chemical"] = [int(a["change_chemical"].sum()) for a in gtx]
    return rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vega4d-relabel", description=__doc__.split("\n")[0])
    ap.add_argument("--scenes", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--labels-config", default=None, help="YAML with a labels: block")
    ap.add_argument("--degradation-config", default=None)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--only-kind", default=None)
    args = ap.parse_args(argv)

    scenes_dir, out_dir = Path(args.scenes), Path(args.out)
    manifest = json.loads((scenes_dir / "campaign_manifest.json").read_text())
    camp = manifest["campaign"]
    params = (load_degradation_defaults(args.degradation_config)
              if args.degradation_config else load_degradation_defaults())
    params = _deep_merge(params, manifest.get("config_snapshot", {}).get("degradation", {}))
    cfg = lab.load_label_config(args.labels_config)
    cfg["subsample"] = int(manifest.get("subsample", cfg["subsample"]))
    out_dir.mkdir(parents=True, exist_ok=True)

    jobs = [{"scenes_dir": str(scenes_dir), "out_dir": str(out_dir), "traj": tr,
             "params": params, "T": int(camp["steps_per_trajectory"]),
             "t_span": float(camp["t_span_days"]), "label_config": cfg}
            for tr in manifest["trajectories"]
            if args.only_kind in (None, tr["degradation_kind"])]
    if args.jobs > 1:
        with ProcessPoolExecutor(args.jobs) as ex:
            recs = list(ex.map(_one, jobs, chunksize=4))
    else:
        recs = [_one(j) for j in jobs]

    bad = [r for r in recs if r["mismatched"]]
    out = {"schema_version": SCHEMA_VERSION, "label_config": cfg,
           "t_days": [e["t_days"] for e in manifest["trajectories"][0]["scenes"]],
           "trajectories": [{k: v for k, v in r.items() if k != "mismatched"}
                            for r in recs if not r["mismatched"]]}
    (out_dir / "labels_manifest.json").write_text(json.dumps(out, indent=1) + "\n")
    n_sc = sum(len(j["traj"]["scenes"]) for j in jobs)
    print(f"[relabel] generator reproduces {sum(r['n_scenes_byte_identical'] for r in recs)}"
          f" of {n_sc} scene files byte for byte, the rest within {REL_TOL:g}", file=sys.stderr)
    print(f"[relabel] {len(recs) - len(bad)} trajectories relabelled -> {out_dir}; "
          f"{len(bad)} with scene JSON that the generator no longer reproduces",
          file=sys.stderr)
    for r in bad:
        print(f"[relabel] MISMATCH {r['trajectory_id']} ({r['degradation_kind']}): "
              f"{len(r['mismatched'])} scene(s)", file=sys.stderr)
    return 2 if bad else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
