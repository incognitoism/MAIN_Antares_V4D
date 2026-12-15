"""Probe: I-5, I-7 (static-structure labels, cumulative change, onset).
Generates trajectories IN MEMORY with the full-campaign seed derivation
(configs/campaign_full.yaml: seed 42600907, kinds cycled) -- nothing is read
from or written to data_full/. Reports, per kind, what the stored label
`change_from_prev` (trajectories.py:458 -> h5 `change`, dataset.py:215) does,
and what a cumulative-vs-t0 label would do."""
import sys, collections
import numpy as np
from vega4d.scenes.cli import trajectory_seeds
from vega4d.scenes.trajectories import (generate_trajectory, trajectory_ground_truth,
                                        load_degradation_defaults)
KINDS = ["corrosion", "delamination", "crack", "moisture", "honeycomb_static", "healthy"]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 48          # first N trajectories of the 300
ONLY = sys.argv[2] if len(sys.argv) > 2 else None           # optional: restrict to one kind
seeds = trajectory_seeds(42600907, 300)
params = load_degradation_defaults()
rows = collections.defaultdict(list)
for i in range(N):
    kind = KINDS[i % 6]
    if ONLY and kind != ONLY: continue
    p = dict(params); p["trajectory_id"] = f"traj_{i+1:04d}"
    sc = generate_trajectory(kind, seeds[i], T=12, t_span_days=3650.0, params=p)
    gt = list(trajectory_ground_truth(sc))
    lab = np.stack([g[1] for g in gt]); chg = np.stack([g[2] for g in gt])
    cum = (lab != lab[0])                                   # "changed since own t0"
    cum_or = np.maximum.accumulate(chg.astype(bool), axis=0)  # running OR of change_from_prev
    onset = next((t for t in range(12) if chg[t].any()), None)
    rows[kind].append(dict(
        tid=p["trajectory_id"], notes=sc[0].meta.notes,
        any_change=bool(chg.any()), n_chg_vox=int(cum_or[-1].sum()),
        defect_t0=int(((lab[0] != 0) & (lab[0] != 5)).sum()),
        cum_monotone=bool((np.diff(cum.astype(int), axis=0) >= 0).all()),
        reverted=int((cum_or[-1] & ~cum[-1]).sum()),
        per_step_vs_cum_disagree=int((chg.astype(bool) != cum).sum()),
        onset_step=onset, onset_days=None if onset is None else sc[onset].meta.t_days))
print(f"t_days grid: {[round(s.meta.t_days,1) for s in sc]}")
for k in KINDS:
    r = rows[k]; n = len(r)
    if not n: continue
    print(f"\n== {k}: {n} trajectories")
    print(f"  with ANY nonzero change_from_prev : {sum(x['any_change'] for x in r)}/{n}")
    print(f"  defect voxels already at t0 (med)  : {int(np.median([x['defect_t0'] for x in r]))}")
    print(f"  changed voxels by t11 (min/med/max): {min(x['n_chg_vox'] for x in r)}/"
          f"{int(np.median([x['n_chg_vox'] for x in r]))}/{max(x['n_chg_vox'] for x in r)}")
    print(f"  cumulative (labels!=labels[0]) monotone in t: {sum(x['cum_monotone'] for x in r)}/{n}")
    print(f"  voxels flagged by change_from_prev that END equal to t0 label: {sum(x['reverted'] for x in r)}")
    print(f"  (voxel,t) cells where change_from_prev != cumulative label: {sum(x['per_step_vs_cum_disagree'] for x in r)}")
    print(f"  onset step (first nonempty change mask): {[x['onset_step'] for x in r]}")
    if k == "honeycomb_static":
        for x in r: print(f"    {x['tid']} {x['notes']:45s} any_change={x['any_change']} changed_vox={x['n_chg_vox']}")
