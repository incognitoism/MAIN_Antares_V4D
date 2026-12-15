#!/usr/bin/env python3
"""Resumable, time-boxed campaign scene generation.

Byte-identical to a single ``vega4d-genscenes`` run (same per-trajectory
SeedSequence derivation, same manifest structure) but processes trajectories
until a time budget is hit and can be re-invoked until complete — for
environments with per-command timeouts. Safe to interrupt anywhere.

    python3 scripts/genscenes_chunked.py --config configs/campaign_full.yaml \
        [--max-seconds 35] [--status-only]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vega4d import SCHEMA_VERSION  # noqa: E402
from vega4d.scenes.cli import trajectory_seeds  # noqa: E402
from vega4d.scenes.trajectories import (  # noqa: E402
    _deep_merge,
    generate_trajectory,
    load_degradation_defaults,
    write_trajectory,
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--subsample", type=int, default=4)
    ap.add_argument("--max-seconds", type=float, default=35.0)
    ap.add_argument("--status-only", action="store_true")
    args = ap.parse_args()

    t0 = time.monotonic()
    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    camp = cfg.get("campaign", {})
    campaign_seed = int(camp.get("seed", 0))
    n_traj = int(camp.get("n_trajectories", 1))
    T = int(camp.get("steps_per_trajectory", 12))
    t_span = float(camp.get("t_span_days", 3650.0))
    kinds = list(camp.get("degradation_kinds", ["corrosion"]))

    out_dir = Path(args.out) if args.out else Path(cfg.get("paths", {}).get("scenes", "data/scenes"))
    parts_dir = out_dir / "_manifest_parts"
    out_dir.mkdir(parents=True, exist_ok=True)
    parts_dir.mkdir(exist_ok=True)

    params = _deep_merge(load_degradation_defaults(), cfg.get("degradation", {}))
    seeds = trajectory_seeds(campaign_seed, n_traj)

    done = ndone = 0
    for i in range(n_traj):
        tid = f"traj_{i + 1:04d}"
        part = parts_dir / f"{tid}.json"
        if part.exists():
            ndone += 1
            continue
        if args.status_only:
            continue
        if time.monotonic() - t0 > args.max_seconds:
            break
        kind = kinds[i % len(kinds)]
        traj_params = dict(params)
        traj_params["trajectory_id"] = tid
        scenes = generate_trajectory(kind, seeds[i], T=T, t_span_days=t_span, params=traj_params)
        entries = write_trajectory(scenes, out_dir, subsample=args.subsample)
        part.write_text(json.dumps(
            {"trajectory_id": tid, "degradation_kind": kind, "seed": seeds[i],
             "scenes": entries}) + "\n", encoding="utf-8")
        ndone += 1
        done += 1

    remaining = n_traj - ndone
    print(f"[chunked] complete {ndone}/{n_traj} trajectories (+{done} this call, "
          f"{remaining} remaining, {time.monotonic()-t0:.1f}s)")

    if remaining == 0:
        manifest_trajs = [json.loads((parts_dir / f"traj_{i + 1:04d}.json").read_text())
                          for i in range(n_traj)]
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "campaign": {
                "name": camp.get("name", "unnamed"),
                "seed": campaign_seed,
                "n_trajectories": n_traj,
                "steps_per_trajectory": T,
                "t_span_days": t_span,
                "degradation_kinds": kinds,
            },
            "subsample": int(args.subsample),
            "trajectories": manifest_trajs,
            "config_snapshot": cfg,
        }
        (out_dir / "campaign_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=False) + "\n", encoding="utf-8")
        print(f"[chunked] manifest written: {out_dir / 'campaign_manifest.json'}")
        return 0
    return 3  # more to do


if __name__ == "__main__":
    raise SystemExit(main())
