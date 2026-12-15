#!/usr/bin/env python3
"""Slice a ``campaign_manifest.json`` into a smaller manifest (same nested format).

Used to carve the tiered campaigns of docs/ANTARES_EXECUTION_PLAN.md out of the
already-generated ``data_full/scenes`` campaign without regenerating scenes:

    # Tier A "gold" (Geant4): first trajectory of every degradation kind -> 6 x 12 scenes
    python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json \
        --per-kind 1 --out data_full/scenes/gold_manifest.json

    # Tier C "pilot" (fastsim): 2 trajectories per kind -> 12 x 12 scenes
    python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json \
        --per-kind 2 --out data_full/scenes/pilot_manifest.json

    # explicit trajectories / kinds / steps
    python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json \
        --trajectories traj_0001 traj_0051 --out data_full/scenes/two.json
    python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json \
        --kinds healthy delamination --per-kind 5 --steps 0 11 --out data_full/scenes/hd.json

The output keeps ``schema_version``, ``campaign``, ``subsample`` and
``config_snapshot`` verbatim and adds a ``slice`` block recording how it was
made, so provenance survives into the dataset attrs. Trajectory order is
preserved (array-task indices, hence per-task seeds, stay reproducible). When
the output is written outside the source directory, scene/GT paths are
re-anchored as absolute paths so every consumer still finds the files.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("manifest", help="campaign_manifest.json written by vega4d-genscenes")
    ap.add_argument("--out", required=True, help="output manifest path")
    ap.add_argument("--per-kind", type=int, default=None,
                    help="keep the first N trajectories of each degradation kind")
    ap.add_argument("--kinds", nargs="*", default=None,
                    help="restrict to these degradation kinds (default: all)")
    ap.add_argument("--trajectories", nargs="*", default=None,
                    help="explicit trajectory_ids to keep (applied before --per-kind)")
    ap.add_argument("--steps", nargs="*", type=int, default=None,
                    help="keep only these step_index values (default: all)")
    ap.add_argument("--copy", action="store_true",
                    help="materialise a self-contained scenes directory: copy each kept "
                         "scene JSON and its GT .npz next to the output manifest and keep "
                         "relative paths (what vega4d-featurize wants for a subset)")
    args = ap.parse_args()

    src = Path(args.manifest)
    data = json.loads(src.read_text())
    trajs = data.get("trajectories")
    if not isinstance(trajs, list):
        raise SystemExit(f"{src}: expected the nested 'trajectories' manifest form")

    keep_ids = set(args.trajectories) if args.trajectories else None
    keep_kinds = set(args.kinds) if args.kinds else None
    per_kind_seen: Counter = Counter()
    out_dir = Path(args.out).resolve().parent
    src_dir = src.resolve().parent
    out_trajs = []
    for t in trajs:
        tid, kind = t.get("trajectory_id"), t.get("degradation_kind")
        if keep_ids is not None and tid not in keep_ids:
            continue
        if keep_kinds is not None and kind not in keep_kinds:
            continue
        if args.per_kind is not None:
            if per_kind_seen[kind] >= args.per_kind:
                continue
            per_kind_seen[kind] += 1
        t2 = dict(t)
        scenes = list(t.get("scenes", []))
        if args.steps is not None:
            want = set(args.steps)
            scenes = [s for s in scenes if s.get("step_index") in want]
        if args.copy and out_dir != src_dir:
            import shutil
            out_dir.mkdir(parents=True, exist_ok=True)
            fixed = []
            for s in scenes:
                s2 = dict(s)
                for key in ("scene_file", "gt_file"):
                    if isinstance(s2.get(key), str):
                        srcf = Path(s2[key]) if Path(s2[key]).is_absolute() else src_dir / s2[key]
                        dst = out_dir / srcf.name
                        if not dst.exists() or dst.stat().st_size != srcf.stat().st_size:
                            shutil.copy2(srcf, dst)
                        s2[key] = srcf.name
                fixed.append(s2)
            scenes = fixed
        elif out_dir != src_dir:
            fixed = []
            for s in scenes:
                s2 = dict(s)
                for key in ("scene_file", "gt_file"):
                    if isinstance(s2.get(key), str) and not Path(s2[key]).is_absolute():
                        s2[key] = str((src_dir / s2[key]).resolve())
                fixed.append(s2)
            scenes = fixed
        t2["scenes"] = scenes
        out_trajs.append(t2)

    if not out_trajs:
        raise SystemExit("selection is empty — check --kinds / --trajectories / --per-kind")

    out = {k: v for k, v in data.items() if k != "trajectories"}
    out["trajectories"] = out_trajs
    out["slice"] = {
        "source_manifest": str(src),
        "per_kind": args.per_kind,
        "kinds": args.kinds,
        "trajectories": args.trajectories,
        "steps": args.steps,
        "n_trajectories": len(out_trajs),
        "n_scenes": sum(len(t.get("scenes", [])) for t in out_trajs),
        "kind_counts": dict(Counter(t.get("degradation_kind") for t in out_trajs)),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1))
    print(f"wrote {args.out}: {out['slice']['n_trajectories']} trajectories, "
          f"{out['slice']['n_scenes']} scenes, kinds={out['slice']['kind_counts']}")


if __name__ == "__main__":
    main()
