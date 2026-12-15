"""``vega4d-simulate`` — fast-engine CLI (contract section 10).

    vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits \
                    [--windows K --muons N --seed S --config campaign.yaml \
                     --generator gaisser_plane --step-mm 10]

Defaults for windows / muons / generator / seed are read from the campaign
YAML when ``--config`` is given (keys ``windows.per_step``,
``windows.muons_per_window``, ``generator.*``, ``campaign.seed``); explicit
flags always win.

Campaign mode (``--campaign YAML``, ``--features-only`` or ``--engine geant4``)
hands over to ``vega4d.campaign``: a resumable runner that drives the Geant4
binary ``sim/build/vega4d_sim`` or the fast engine, featurizes every window as
it is produced and keeps only a QC sample of the hits.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import simulate_scene

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vega4d-simulate",
        description="Vega-4D fast Highland engine: scene JSONs -> hits CSV.gz",
    )
    p.add_argument("--engine", default="fastsim", choices=["fastsim", "geant4"],
                   help="only 'fastsim' is served by this CLI")
    p.add_argument("--scenes", default=None,
                   help="scene JSON file or directory of scene JSONs")
    p.add_argument("--out", default=None,
                   help="output directory for hits files (campaign mode: the output root)")
    p.add_argument("--windows", type=int, default=None,
                   help="observation windows per scene (default: config or 1)")
    p.add_argument("--muons", type=int, default=None,
                   help="primaries per window (default: config or 2000)")
    p.add_argument("--seed", type=int, default=None,
                   help="base seed (default: config campaign.seed or 12345)")
    p.add_argument("--config", default=None, help="campaign YAML for defaults")
    p.add_argument("--generator", default=None,
                   help="gaisser_plane | mono4gev_vertical (default: config or gaisser_plane)")
    p.add_argument("--step-mm", type=float, default=10.0,
                   help="in-block substep length [mm] (default 10)")
    p.add_argument("--no-secondaries", action="store_true",
                   help="disable the parameterized secondary model")
    p.add_argument("--manifest", default=None,
                   help="campaign_manifest.json (full or sliced): simulate only its scenes")
    p.add_argument("--jobs", type=int, default=1,
                   help="scenes (campaign mode: windows) simulated concurrently")
    g = p.add_argument_group(
        "campaign mode (resumable, featurize-as-you-go; see vega4d.campaign)",
        "entered by --campaign, --features-only or --engine geant4")
    g.add_argument("--campaign", default=None,
                   help="campaign YAML with blocks in priority order")
    g.add_argument("--features-only", action="store_true",
                   help="featurize each window as it is simulated and do not keep the hits "
                        "(except the --keep-hits sample)")
    g.add_argument("--keep-hits", type=float, default=None,
                   help="fraction of events whose hits are kept as a QC sample "
                        "(with --features-only; default 0.01; a block's own keep_hits wins)")
    g.add_argument("--resume", action="store_true",
                   help="skip windows that already have a done-marker")
    g.add_argument("--probe", nargs="?", const=600.0, default=None, type=float,
                   help="run the first windows for this many seconds (default 600), print "
                        "throughput and ETA, save nothing")
    g.add_argument("--dry-run", action="store_true", help="print the plan and the disk estimate")
    g.add_argument("--assemble-only", action="store_true",
                   help="build the h5 files of every complete block and exit")
    g.add_argument("--max-windows", type=int, default=None,
                   help="stop after this many windows (testing)")
    return p


def _scenes_from_manifest(manifest_path: Path) -> list[Path]:
    """Scene files listed in a genscenes manifest (nested 'trajectories' form or flat list)."""
    data = json.loads(manifest_path.read_text())
    entries: list = []
    if isinstance(data, dict) and isinstance(data.get("trajectories"), list):
        for traj in data["trajectories"]:
            entries.extend(traj.get("scenes", []))
    elif isinstance(data, dict):
        for key in ("scenes", "entries", "manifest", "items"):
            if isinstance(data.get(key), list):
                entries = data[key]
                break
    elif isinstance(data, list):
        entries = data
    out: list[Path] = []
    for e in entries:
        raw = e if isinstance(e, str) else (
            e.get("scene_file") or e.get("scene") or e.get("scene_path") or e.get("path")
            or (f"{e['scene_id']}.json" if e.get("scene_id") else None)
        )
        if raw is None:
            raise SystemExit(f"{manifest_path}: manifest entry without a scene path: {e!r}")
        q = Path(raw)
        if not q.is_absolute():
            q = manifest_path.parent / q
        if not q.is_file():
            raise SystemExit(f"{manifest_path}: scene file not found: {q}")
        out.append(q)
    return out


def _is_scene_json(path: Path) -> bool:
    """True for contract section 3 scene files (skips manifests/other JSON)."""
    try:
        with open(path) as fh:
            obj = json.load(fh)
        return isinstance(obj, dict) and "world" in obj and "meta" in obj
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return False


def _load_config(path: str | None) -> dict:
    if not path:
        return {}
    import yaml

    with open(path) as fh:
        return yaml.safe_load(fh) or {}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.campaign or args.features_only or args.engine == "geant4":
        if not args.campaign and not (args.scenes and args.out):
            parser.error("campaign mode needs --campaign, or --scenes and --out")
        if args.features_only and args.keep_hits is None:
            args.keep_hits = 0.01
        from ..campaign.cli import main as campaign_main

        return campaign_main(args)
    if not (args.scenes and args.out):
        parser.error("--scenes and --out are required")

    cfg = _load_config(args.config)
    windows_cfg = cfg.get("windows", {}) or {}
    gen_cfg = cfg.get("generator", {}) or {}
    campaign_cfg = cfg.get("campaign", {}) or {}

    n_windows = args.windows if args.windows is not None else int(windows_cfg.get("per_step", 1))
    n_muons = args.muons if args.muons is not None else int(windows_cfg.get("muons_per_window", 2000))
    seed = args.seed if args.seed is not None else int(campaign_cfg.get("seed", 12345))
    generator = args.generator or str(gen_cfg.get("type", "gaisser_plane"))
    e_range_gev = (
        float(gen_cfg.get("e_min_gev", 0.2)),
        float(gen_cfg.get("e_max_gev", 500.0)),
    )
    zen_max_deg = float(gen_cfg.get("zenith_max_deg", 70.0))

    scenes_path = Path(args.scenes)
    if args.manifest:
        scene_files = _scenes_from_manifest(Path(args.manifest))
    elif scenes_path.is_dir():
        scene_files = sorted(p for p in scenes_path.glob("*.json") if _is_scene_json(p))
    else:
        scene_files = [scenes_path]
    if not scene_files:
        print(f"error: no scene JSONs found under {scenes_path}", file=sys.stderr)
        return 1

    kwargs = dict(
        n_muons=n_muons,
        n_windows=n_windows,
        seed=seed,
        generator=generator,
        step_mm=args.step_mm,
        e_range_gev=e_range_gev,
        zen_max_deg=zen_max_deg,
        with_secondaries=not args.no_secondaries,
    )

    total = 0
    if args.jobs and args.jobs > 1:
        from concurrent.futures import ProcessPoolExecutor, as_completed

        with ProcessPoolExecutor(max_workers=args.jobs) as ex:
            futs = {ex.submit(simulate_scene, sp, args.out, **kwargs): sp for sp in scene_files}
            for fut in as_completed(futs):
                sp = futs[fut]
                written = fut.result()
                total += len(written) // 2
                print(f"[vega4d-simulate] {sp.name}: {len(written) // 2} window(s) -> {args.out}")
    else:
        for sp in scene_files:
            written = simulate_scene(sp, args.out, **kwargs)
            total += len(written) // 2
            print(f"[vega4d-simulate] {sp.name}: {len(written) // 2} window(s) -> {args.out}")
    print(
        f"[vega4d-simulate] done: {len(scene_files)} scene(s), {total} window file pair(s), "
        f"{n_muons} muons/window, seed {seed}, generator {generator}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
