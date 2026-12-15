"""Campaign mode of ``vega4d-simulate`` (see ``vega4d.fastsim.cli`` for the
plain fast-engine mode).

    vega4d-simulate --engine geant4 --campaign configs/campaign_phaseA.yaml \
        --jobs 8 --features-only --keep-hits 0.01 --resume [--probe [600]] [--dry-run]

    vega4d-simulate --engine fastsim --scenes data/scenes --manifest M.json \
        --out data/run --windows 2 --muons 20000 --features-only --keep-hits 0.01

``--dry-run`` prints the plan and the disk estimate and runs nothing.
``--probe [S]`` runs the first windows for S seconds (default 600), prints the
throughput and the ETA, saves nothing and exits.
``--assemble-only`` builds the h5 files of every complete block and exits.
"""

from __future__ import annotations

import sys
from pathlib import Path

from .plan import Plan, load_plan, plan_from_config
from .runner import check_disk, pending_tasks, probe, run, standard_muons


def _repo_root() -> Path:
    here = Path.cwd()
    for p in (here, *here.parents):
        if (p / "sim").is_dir() and (p / "pyproject.toml").exists():
            return p
    return here


def build_plan(args) -> Plan:
    overrides = {"keep_hits": (args.keep_hits if args.features_only else 1.0)
                 if (args.keep_hits is not None or not args.features_only) else None,
                 "root": args.out if args.campaign else None}
    if args.campaign:
        return load_plan(args.campaign, overrides=overrides)
    import yaml

    base = yaml.safe_load(Path(args.config).read_text()) if args.config else {}
    scenes = Path(args.scenes)
    block = {"name": "run", "scenes_dir": str(scenes if scenes.is_dir() else scenes.parent),
             "windows": args.windows if args.windows is not None
             else int((base.get("windows") or {}).get("per_step", 1)),
             "muons_per_window": args.muons if args.muons is not None
             else int((base.get("windows") or {}).get("muons_per_window", 2000))}
    if args.manifest:
        block.update(manifest=args.manifest, trajectories="all", order="trajectory_major")
    elif scenes.is_dir() and (scenes / "campaign_manifest.json").exists():
        block.update(trajectories="all", order="trajectory_major")
    elif scenes.is_dir():
        block["scenes"] = sorted(p.stem for p in scenes.glob("*.json")
                                 if not p.name.endswith("manifest.json"))
    else:
        block["scenes"] = [scenes.stem]
    cfg = dict(base, engine=args.engine, blocks=[block],
               output={"root": args.out, **(base.get("output") or {})})
    cfg["output"]["root"] = args.out
    if args.seed is not None:
        cfg["campaign"] = dict(cfg.get("campaign") or {}, seed=args.seed)
    return plan_from_config(cfg, overrides={"keep_hits": overrides["keep_hits"]}, name="run")


def describe(plan: Plan, resume: bool, out=None) -> None:
    out = out or sys.stdout
    pend = pending_tasks(plan, resume)
    pend_keys = {t.key for t in pend}
    print(f"campaign {plan.name}: seed {plan.seed}, output {plan.root}", file=out)
    print(f"detector response: {plan.features}", file=out)
    for b in plan.blocks:
        n = len(b.scene_order) * b.windows
        own = [t for t in plan.tasks if t.block == b.name]
        shared = n - len(own)
        left = sum(1 for t in own if t.key in pend_keys)
        print(f"  {b.name:26s} {b.tag:16s} {len(b.scene_order):3d} scenes x {b.windows:2d} windows x "
              f"{b.n_muons:.3g} = {n * b.n_muons:.3g} primaries"
              f"{f' ({shared} windows shared with an earlier block)' if shared else ''}; "
              f"keep_hits {b.keep_hits:g}; to run: {left}", file=out)
        if b.is_trajectory:
            for tid, states in b.groups.items():
                print(f"      {tid}: states {[s for s, _, _ in states]}", file=out)
    print(f"total: {len(plan.tasks)} windows, {sum(t.n_muons for t in plan.tasks):.4g} primaries; "
          f"pending {len(pend)} windows, {sum(t.n_muons for t in pend):.4g} primaries "
          f"({standard_muons(pend):.4g} at standard speed)", file=out)
    ok, est = check_disk(plan, pend)
    print(f"disk: adds about {est['total'] / 1e9:.1f} GB (features {est['features'] / 1e9:.1f}, "
          f"hits kept {est['hits_qc'] / 1e9:.1f}, datasets {est['datasets'] / 1e9:.1f}); "
          f"free {est['free'] / 1e9:.1f} GB; required 2x = {est['required'] / 1e9:.1f} GB -> "
          f"{'ok' if ok else 'REFUSED'}", file=out)


def main(args) -> int:
    plan = build_plan(args)
    repo = _repo_root()
    if args.dry_run:
        describe(plan, args.resume)
        return 0
    if args.assemble_only:
        from .assemble import assemble_all

        for name, paths in assemble_all(plan).items():
            print(f"[assemble] {name}: {len(paths)} file(s) -> {paths[0].parent if paths else ''}")
        return 0
    if args.probe is not None:
        describe(plan, args.resume)
        res = probe(plan, args.jobs, float(args.probe), repo, resume=args.resume)
        return 1 if res.get("failed") else 0
    return run(plan, args.jobs, repo, resume=args.resume, max_tasks=args.max_windows)
