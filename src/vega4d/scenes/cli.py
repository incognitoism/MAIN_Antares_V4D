"""``vega4d-genscenes`` — generate degradation scene campaigns (contract §10).

Usage:
    vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes/

Reads the campaign YAML (``campaign.seed``, ``campaign.n_trajectories``,
``campaign.steps_per_trajectory``, ``campaign.t_span_days``,
``campaign.degradation_kinds``), assigns trajectory kinds by cycling through
``degradation_kinds``, derives one child seed per trajectory from
``campaign.seed`` via ``numpy.random.SeedSequence(seed).spawn`` (documented,
stable), writes scene JSONs + ``{scene_id}_gt.npz`` ground truth into the
output directory, and finally a ``campaign_manifest.json`` listing every
scene file, per-trajectory seeds and a full config snapshot. The manifest
contains no wall-clock timestamps so repeat runs are byte-identical.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from vega4d import SCHEMA_VERSION
from vega4d.scenes.trajectories import (
    DEFAULT_PARAMS,
    _deep_merge,
    generate_trajectory,
    load_degradation_defaults,
    write_trajectory,
)


def trajectory_seeds(campaign_seed: int, n: int) -> list[int]:
    """Deterministic per-trajectory seeds: SeedSequence(campaign_seed).spawn(n),
    first uint32 word of each child's generated state."""
    children = np.random.SeedSequence(int(campaign_seed)).spawn(n)
    return [int(c.generate_state(1)[0]) for c in children]


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vega4d-genscenes",
        description="Generate Vega-4D degradation scenes + voxel ground truth.",
    )
    p.add_argument("--config", required=True, help="campaign YAML (see configs/campaign_demo.yaml)")
    p.add_argument("--out", default=None,
                   help="output directory (default: paths.scenes from the config)")
    p.add_argument("--degradation-config", default=None,
                   help="degradation kinetics YAML (default: configs/degradation.yaml "
                        "next to the repo, else built-in defaults)")
    p.add_argument("--subsample", type=int, default=4,
                   help="per-axis sub-sampling for voxel ground truth (contract §4 default 4)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    cfg_path = Path(args.config)
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg: dict[str, Any] = yaml.safe_load(fh)

    camp = cfg.get("campaign", {})
    campaign_seed = int(camp.get("seed", 0))
    n_traj = int(camp.get("n_trajectories", 1))
    T = int(camp.get("steps_per_trajectory", 12))
    t_span = float(camp.get("t_span_days", 3650.0))
    kinds = list(camp.get("degradation_kinds", ["corrosion"]))
    if not kinds:
        raise SystemExit("campaign.degradation_kinds must be non-empty")

    out_dir = Path(args.out) if args.out else Path(cfg.get("paths", {}).get("scenes", "data/scenes"))
    out_dir.mkdir(parents=True, exist_ok=True)

    # kinetics defaults: built-in <- degradation.yaml <- campaign 'degradation:' block
    if args.degradation_config:
        params = load_degradation_defaults(args.degradation_config)
    else:
        params = load_degradation_defaults()
    params = _deep_merge(params, cfg.get("degradation", {}))

    seeds = trajectory_seeds(campaign_seed, n_traj)
    manifest_trajs = []
    for i in range(n_traj):
        kind = kinds[i % len(kinds)]
        trajectory_id = f"traj_{i + 1:04d}"
        traj_params = dict(params)
        traj_params["trajectory_id"] = trajectory_id
        info: dict[str, Any] = {}
        scenes = generate_trajectory(kind, seeds[i], T=T, t_span_days=t_span,
                                     params=traj_params, kinetics_out=info)
        entries = write_trajectory(scenes, out_dir, subsample=args.subsample,
                                   label_config=cfg.get("labels"))
        manifest_trajs.append(
            {
                "trajectory_id": trajectory_id,
                "degradation_kind": kind,
                "seed": seeds[i],
                **info,
                "scenes": entries,
            }
        )
        print(f"[genscenes] {trajectory_id} kind={kind} seed={seeds[i]} "
              f"steps={len(entries)} -> {out_dir}", file=sys.stderr)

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
    manifest_path = out_dir / "campaign_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n",
                             encoding="utf-8")
    print(f"[genscenes] wrote {manifest_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
