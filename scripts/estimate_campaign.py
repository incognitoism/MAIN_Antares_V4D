#!/usr/bin/env python3
"""Campaign wall-time / cost estimator.

Measure real throughput first (after `docker build`):

    time docker run --rm -v $PWD/data:/data vega4d:latest \
        sim --scene /data/scenes/traj_0001_t00.json --out /data/smoke.csv.gz \
        --nmuons 5000 --seed 1
    # muons_per_sec = 5000 / elapsed_seconds  (per core)

Then:

    python3 scripts/estimate_campaign.py --engine geant4 --mups 25 \
        --trajectories 300 --steps 12 --windows 4 --muons 20000

Fast engine (measured ~8,700 mu/s per core in pure Python on a 2026 x86 core):

    python3 scripts/estimate_campaign.py --engine fastsim \
        --trajectories 300 --steps 12 --windows 8 --muons 10000000

Besides cost the script prints what the campaign BUYS in detector exposure:
equivalent livetime per window / per step (physics/flux.py: 0.768 muon/cm^2/min,
the generated spectrum integrated over the generator window, through the
2.4 m x 2.4 m source plane = 6.37e7 thrown per day) and the number of six-plane
crossings per window / per voxel column (measured acceptance 9.8 %, fast
engine, traj_0001_t00; override with --acceptance <six-plane fraction from
scripts/measure_run.py> once Geant4 has been measured). Those two lines are the ones a monitoring claim
depends on — see docs/ANTARES_EXECUTION_PLAN.md section 2.
"""
from __future__ import annotations

import argparse


def fmt_h(hours: float) -> str:
    if hours < 1:
        return f"{hours*60:.0f} min"
    if hours < 48:
        return f"{hours:.1f} h"
    return f"{hours/24:.1f} days"


# Exposure bookkeeping (kept in sync with physics/flux.py and CONTRACTS.md section 1/5)
SOURCE_HALF_MM = 1200.0
SOURCE_AREA_CM2 = (2 * SOURCE_HALF_MM / 10.0) ** 2          # 57,600 cm^2
# Integral of the generated spectrum over the generated window (E 0.2-500 GeV,
# zenith <= 70 deg): vega4d.physics.flux.flux_window_per_cm2_min(). Pinned to
# flux.py by tests/test_measure_run.py. (Was 1.0, the PDG round number.)
FLUX_CM2_MIN = 0.7682575599
THROWN_PER_DAY = SOURCE_AREA_CM2 * FLUX_CM2_MIN * 60 * 24   # ~6.37e7
SIX_PLANE_ACCEPTANCE = 0.098   # measured: fraction of thrown primaries crossing all 6 planes
N_VOXEL_COLUMNS = 20 * 20

DEFAULT_MUPS = {"geant4": 25.0, "fastsim": 8700.0}


def fmt_exposure(days: float) -> str:
    if days < 1 / 24 / 60:
        return f"{days*86400:.0f} s"
    if days < 1 / 24:
        return f"{days*1440:.0f} min"
    if days < 2:
        return f"{days*24:.1f} h"
    return f"{days:.1f} days"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", choices=sorted(DEFAULT_MUPS), default="geant4",
                    help="which engine's throughput default to use (default geant4)")
    ap.add_argument("--mups", type=float, default=None,
                    help="measured muons/sec per core (default: 25 geant4 / 8700 fastsim)")
    ap.add_argument("--trajectories", type=int, default=300)
    ap.add_argument("--steps", type=int, default=12)
    ap.add_argument("--windows", type=int, default=4)
    ap.add_argument("--muons", type=int, default=20000, help="muons per window")
    ap.add_argument("--acceptance", type=float, default=SIX_PLANE_ACCEPTANCE,
                    help="six-plane acceptance: fraction of thrown primaries that cross all six "
                         "planes (default 0.098, fast engine; pass the Geant4 value printed by "
                         "scripts/measure_run.py for the gold-tier budget)")
    ap.add_argument("--laptop-cores", type=int, default=8)
    ap.add_argument("--spot-usd-vcpuh", type=float, default=0.015,
                    help="effective $/vCPU-hour (Graviton spot ~0.010-0.020)")
    ap.add_argument("--overhead", type=float, default=1.5,
                    help="multiplier for scheduling/IO/retry overhead")
    args = ap.parse_args()
    mups = args.mups if args.mups is not None else DEFAULT_MUPS[args.engine]
    if not 0.0 < args.acceptance <= 1.0:
        ap.error("--acceptance must be in (0, 1]")

    n_jobs = args.trajectories * args.steps * args.windows
    total_muons = n_jobs * args.muons
    core_hours = total_muons / mups / 3600.0 * args.overhead

    exp_window_days = args.muons / THROWN_PER_DAY
    useful_per_window = args.muons * args.acceptance

    print(f"engine / throughput:      {args.engine}, {mups:,.0f} muons/s/core")
    print(f"jobs (scene x window):    {n_jobs:,}")
    print(f"total muons:              {total_muons/1e6:,.1f} M")
    print(f"core-hours (x{args.overhead:.1f} overhead): {core_hours:,.0f}")
    print(f"wall time per window:     {args.muons / mups / 3600.0:.2f} h on one core")
    print(f"hits size (rough):        {total_muons*1.0*60/1e9:.1f} GB gz")
    print()
    src = "default, fast engine" if args.acceptance == SIX_PLANE_ACCEPTANCE else "--acceptance"
    print(f"what the campaign buys in exposure (flux.py bookkeeping; "
          f"six-plane acceptance {args.acceptance:.4f}, {src}):")
    print(f"  per window:             {fmt_exposure(exp_window_days)}  "
          f"({useful_per_window:,.0f} six-plane crossings, "
          f"~{useful_per_window / N_VOXEL_COLUMNS:,.0f} per voxel column)")
    print(f"  per step ({args.windows} windows):  {fmt_exposure(exp_window_days * args.windows)}  "
          f"(~{useful_per_window * args.windows / N_VOXEL_COLUMNS:,.0f} per voxel column)")
    print(f"  whole campaign:         {fmt_exposure(exp_window_days * n_jobs)} of detector time")
    print()
    print(f"laptop {args.laptop_cores} cores, 24/7:   {fmt_h(core_hours/args.laptop_cores)}")
    for v in (64, 256, 1024):
        cost = core_hours * args.spot_usd_vcpuh
        print(f"AWS Batch {v:5d} vCPUs:    {fmt_h(core_hours/v)}   (~${cost:,.0f} spot compute)")
    print()
    print("Storage/egress/ECR extra: ~$5-15. Re-run with your measured --mups.")


if __name__ == "__main__":
    main()
