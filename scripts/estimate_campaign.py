#!/usr/bin/env python3
"""Campaign wall-time / cost estimator.

Measure real throughput first (after `docker build`):

    time docker run --rm -v $PWD/data:/data vega4d:latest \
        sim --scene /data/scenes/traj_0001_t00.json --out /data/smoke.csv.gz \
        --nmuons 5000 --seed 1
    # muons_per_sec = 5000 / elapsed_seconds  (per core)

Then:

    python3 scripts/estimate_campaign.py --mups 25 \
        --trajectories 300 --steps 12 --windows 4 --muons 20000
"""
from __future__ import annotations

import argparse


def fmt_h(hours: float) -> str:
    if hours < 1:
        return f"{hours*60:.0f} min"
    if hours < 48:
        return f"{hours:.1f} h"
    return f"{hours/24:.1f} days"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mups", type=float, default=25.0,
                    help="measured muons/sec per core (default 25, paper-1 anchor)")
    ap.add_argument("--trajectories", type=int, default=300)
    ap.add_argument("--steps", type=int, default=12)
    ap.add_argument("--windows", type=int, default=4)
    ap.add_argument("--muons", type=int, default=20000, help="muons per window")
    ap.add_argument("--laptop-cores", type=int, default=8)
    ap.add_argument("--spot-usd-vcpuh", type=float, default=0.015,
                    help="effective $/vCPU-hour (Graviton spot ~0.010-0.020)")
    ap.add_argument("--overhead", type=float, default=1.5,
                    help="multiplier for scheduling/IO/retry overhead")
    args = ap.parse_args()

    n_jobs = args.trajectories * args.steps * args.windows
    total_muons = n_jobs * args.muons
    core_hours = total_muons / args.mups / 3600.0 * args.overhead

    print(f"jobs (scene x window):    {n_jobs:,}")
    print(f"total muons:              {total_muons/1e6:,.1f} M")
    print(f"core-hours (x{args.overhead:.1f} overhead): {core_hours:,.0f}")
    print(f"hits size (rough):        {total_muons*1.0*60/1e9:.1f} GB gz")
    print()
    print(f"laptop {args.laptop_cores} cores, 24/7:   {fmt_h(core_hours/args.laptop_cores)}")
    for v in (64, 256, 1024):
        cost = core_hours * args.spot_usd_vcpuh
        print(f"AWS Batch {v:5d} vCPUs:    {fmt_h(core_hours/v)}   (~${cost:,.0f} spot compute)")
    print()
    print("Storage/egress/ECR extra: ~$5-15. Re-run with your measured --mups.")


if __name__ == "__main__":
    main()
