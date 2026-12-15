"""Probe: I-5, I-7 (static-structure labels, cumulative change, onset) after
prompt A step 2. Generates the first N trajectories of the full campaign IN
MEMORY (configs/campaign_full.yaml seed 42600907, kinds cycled; nothing is read
from or written to data_full/) and checks the extended ground truth
(vega4d.scenes.labels, CONTRACTS §4a):

  * change_since_t0 == (labels != labels[0]), and it is what is stored;
  * every corrosion trajectory has a non-empty chemical mask whose first
    non-empty state is the kinetics onset step;
  * healthy has all-zero labels of every type;
  * the per-kind picture of the three masks.

  * honeycomb_static (strictly static since step 5) has all-zero change labels.

Exits 1 if a check fails.
"""
import sys, collections
import numpy as np
from vega4d.scenes.cli import trajectory_seeds
from vega4d.scenes.labels import extended_ground_truth
from vega4d.scenes.trajectories import (generate_trajectory, trajectory_ground_truth,
                                        load_degradation_defaults)
KINDS = ["corrosion", "delamination", "crack", "moisture", "honeycomb_static", "healthy"]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 48
ONLY = sys.argv[2] if len(sys.argv) > 2 else None
seeds = trajectory_seeds(42600907, 300)
params = load_degradation_defaults()
rows = collections.defaultdict(list)
fails = []
first = lambda a: next((t for t in range(len(a)) if a[t].any()), None)
for i in range(N):
    kind = KINDS[i % 6]
    if ONLY and kind != ONLY:
        continue
    p = dict(params); p["trajectory_id"] = tid = f"traj_{i+1:04d}"
    info = {}
    sc = generate_trajectory(kind, seeds[i], T=12, t_span_days=3650.0, params=p, kinetics_out=info)
    gt = list(trajectory_ground_truth(sc))
    lab = np.stack([g[1] for g in gt]); chg = np.stack([g[2] for g in gt])
    gtx = extended_ground_truth(sc, lab)
    since = np.stack([g["change_since_t0"] for g in gtx]).astype(bool)
    chem = np.stack([g["change_chemical"] for g in gtx]).astype(bool)
    geo = np.stack([g["change_geometric"] for g in gtx]).astype(bool)
    if not np.array_equal(since, lab != lab[0]):
        fails.append(f"{tid}: change_since_t0 != (labels != labels[0])")
    if kind == "corrosion":
        if not chem.any():
            fails.append(f"{tid}: corrosion with an empty chemical mask")
        elif first(chem) != info["onset_step"]:
            fails.append(f"{tid}: chemical onset step {first(chem)} != kinetics {info['onset_step']}")
    if kind == "honeycomb_static" and (since.any() or chem.any() or geo.any() or chg.any()):
        fails.append(f"{tid}: honeycomb_static with a nonzero change label")
    if kind == "healthy":
        cont = max(float(np.abs(g[k]).max()) for g in gtx
                   for k in ("rust_frac", "steel_loss_frac", "dvol_frac", "d_scat_density_per_cm", "d_zeff"))
        if since.any() or chem.any() or geo.any() or chg.any() or cont != 0.0:
            fails.append(f"{tid}: healthy with a nonzero label")
    rows[kind].append(dict(tid=tid, notes=sc[0].meta.notes, info=info,
        since=int(since[-1].sum()), chem=int(chem[-1].sum()), geo=int(geo[-1].sum()),
        f_since=first(since), f_chem=first(chem), f_geo=first(geo),
        or_minus_since=int((np.maximum.accumulate(chg.astype(bool), axis=0)[-1] & ~since[-1]).sum()),
        rust_max=float(max(g["rust_frac"].max() for g in gtx)),
        dscat=float(min(g["d_scat_density_per_cm"].min() for g in gtx))))
print(f"t_days grid: {[round(s.meta.t_days,1) for s in sc]}")
for k in KINDS:
    r = rows[k]; n = len(r)
    if not n:
        continue
    med = lambda key: int(np.median([x[key] for x in r]))
    print(f"\n== {k}: {n} trajectories")
    print(f"  non-empty by t11   since_t0 / geometric / chemical : "
          f"{sum(x['since']>0 for x in r)}/{n}  {sum(x['geo']>0 for x in r)}/{n}  {sum(x['chem']>0 for x in r)}/{n}")
    print(f"  voxels at t11 (median) since_t0 / geometric / chemical : {med('since')} / {med('geo')} / {med('chem')}")
    print(f"  kinetics onset step : {[x['info']['onset_step'] for x in r]}")
    print(f"  first chemical step : {[x['f_chem'] for x in r]}")
    print(f"  first since_t0 step : {[x['f_since'] for x in r]}")
    print(f"  voxels flagged by OR(change_from_prev) but equal to t0 at t11 : {sum(x['or_minus_since'] for x in r)}")
    print(f"  max rust volume fraction {max(x['rust_max'] for x in r):.4f}; most negative d(1/X0) {min(x['dscat'] for x in r):.2e} /cm")
    if k == "honeycomb_static":
        print(f"  trajectories with any change: {sum(x['since']>0 or x['geo']>0 for x in r)}/{n}")
print("\nFAILED:" if fails else "\nall label checks pass")
for f in fails:
    print("  " + f)
sys.exit(1 if fails else 0)
