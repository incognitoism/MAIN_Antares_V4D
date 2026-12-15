"""Probe: I-1, I-2, I-3, I-36 + window independence (featurizer boundary check).
Runs the real CLIs on a 3-trajectory x 3-step x 2-window x 4000-muon mini campaign in a
directory given on argv (outside the repo), then prints what vega4d-featurize
actually writes. No loader exists in the tree, so this is the featurizer's OUTPUT
contract, not a loader round-trip."""
import sys, json, pathlib, yaml
import numpy as np, h5py, pandas as pd
from vega4d.scenes.cli import main as genscenes
from vega4d.fastsim.cli import main as simulate
from vega4d.features.cli import main as featurize
from vega4d.features.voxelize import featurize_window
root = pathlib.Path(sys.argv[1]); root.mkdir(parents=True, exist_ok=True)
cfg = {"schema_version": "0.1.0",
       "campaign": {"name": "audit", "seed": 7, "n_trajectories": 3, "steps_per_trajectory": 3,
                    "t_span_days": 3650, "degradation_kinds": ["delamination", "honeycomb_static", "healthy"]},
       "windows": {"per_step": 2, "muons_per_window": 4000},
       "generator": {"type": "gaisser_plane", "e_min_gev": 0.2, "e_max_gev": 500.0, "zenith_max_deg": 70.0}}
(root/"cfg.yaml").write_text(yaml.safe_dump(cfg))
S, H, D = str(root/"scenes"), str(root/"hits"), str(root/"datasets")
assert genscenes(["--config", str(root/"cfg.yaml"), "--out", S]) == 0
assert simulate(["--scenes", S, "--out", H, "--config", str(root/"cfg.yaml")]) == 0
assert featurize(["--scenes", S, "--hits", H, "--out", D, "--config", str(root/"cfg.yaml")]) == 0
print("\n--- files in datasets/:", sorted(p.name for p in pathlib.Path(D).iterdir()))
meta = json.load(open(next(pathlib.Path(H).glob("*_w000.meta.json"))))
print("--- one .meta.json:", json.dumps(meta, sort_keys=True))
for p in sorted(pathlib.Path(D).glob("*.h5")):
    with h5py.File(p) as h:
        print(f"\n--- {p.name}")
        for k in h: print(f"  dataset {k:12s} {h[k].dtype} {h[k].shape}")
        print("  attrs:", {k: (v if len(str(v)) < 60 else str(v)[:57] + '...') for k, v in h.attrs.items()})
        qc = json.loads(h.attrs["qc"]); k0 = sorted(qc)[0]
        print(f"  qc[{k0}] = {qc[k0]}")
        s1, s2 = h["features_s1"][:], h["features_s2"][:]
        print(f"  exposure keys present in h5 (n_primaries / equivalent_livetime_days / t_days / degradation_kind / stats):",
              [k for k in ("n_primaries","equivalent_livetime_days","t_days","degradation_kind","stats") if k in h.attrs or k in h] or "NONE")
        print(f"  six-plane crossings per window (qc n_fitted): {[qc[k]['n_fitted'] for k in sorted(qc)]}  of 4000 thrown -> acceptance {np.mean([qc[k]['n_fitted'] for k in qc])/4000:.3f}")
        print(f"  PoCA-inside-block events (qc n_accepted)     : {[qc[k]['n_accepted'] for k in sorted(qc)]}  sum of s1 ch8 per window: {s1[:,:,8].sum(axis=(2,3,4)).astype(int).tolist()}")
        print(f"  windows of step 0 identical? {np.array_equal(s1[0,0], s1[0,1])}")
        print(f"  Stream-2 upper-plane channels 0..17 max|x| = {np.abs(s2[:,:,:18]).max():.3g}; lower-plane 18..35 max = {np.abs(s2[:,:,18:36]).max():.3g}; ch37 asym unique = {np.unique(np.round(s2[:,:,37],3))[:5]}")
        print(f"  labels classes per step: {[np.unique(h['labels'][t]).tolist() for t in range(3)]}; change sum per step: {h['change'][:].sum(axis=(1,2,3)).tolist()}")
print("\n--- voxel-axis agreement between features and labels (synthetic one-event hits)")
# vertical in, kinked out -> PoCA at (x=-475, y=25, z=475): expect voxel (i,j,k) = (0,10,19)
rows = []
for pid, z in enumerate((800, 700, 600, -600, -700, -800)):
    x = -475.0 if z > 0 else -475.0 + 0.02 * (475.0 - z)
    rows.append(dict(event_id=0, plane_id=pid, track_id=1, parent_id=0, pdg=13, is_primary=1, x_mm=x, y_mm=25.0,
                     z_mm=z, px_MeV=0, py_MeV=0, pz_MeV=-4000, ekin_MeV=4000, edep_MeV=0.1, t_ns=0))
s1, s2, qc = featurize_window(pd.DataFrame(rows))
print("  s1 count channel nonzero at (i,j,k) =", [tuple(int(v) for v in ix) for ix in np.argwhere(s1[8] > 0)], " (expected (0,10,19); labels use the same [i,j,k]=[x,y,z] order, geometry.py:272-275)")
