"""Probe: I-1, I-2, I-3, I-36 + the exposure/metadata round trip (prompt A step 3).

    python audit_probes/probe_loader_roundtrip.py <workdir> [<scenes> <hits> [<labels>]]

Part 1 runs the real CLIs on a 3-trajectory x 3-step x 2-window x 4000-muon
fast-engine mini campaign in <workdir> (outside the repo) and checks the
layout-2 file. Part 2, when <scenes> and <hits> are given (e.g. data_full/scenes
and the Smoke A window in data_full/hits_smokeA_h5), featurizes those hits into
<workdir>/roundtrip and prints every per-window, per-state and per-trajectory
field read back through vega4d.features.dataset.read_trajectory_h5. Exits 1 if
a required field is missing."""
import sys, json, pathlib, yaml
import numpy as np, h5py, pandas as pd
from vega4d.scenes.cli import main as genscenes
from vega4d.fastsim.cli import main as simulate
from vega4d.features.cli import main as featurize
from vega4d.features.dataset import read_trajectory_h5
from vega4d.features.voxelize import featurize_window

WINDOW = ("n_primaries", "n_six_plane", "livetime_days", "seed", "nuisance", "wall_seconds",
          "n_accepted", "n_secondary_detected", "n_absorbed")
STATE = ("t_days", "step_index", "scene_id", "livetime_days")
TRAJ = ("trajectory_id", "degradation_kind", "kinetics", "world_material", "onset_days",
        "onset_steps", "t_onset_days", "onset_step", "engine", "generator",
        "flux_window_per_cm2_min", "thrown_per_day", "site_normalisation",
        "secondary_ekin_min_mev", "photon_conversion_prob", "h5_layout_version")
GEANT4 = ("geant4_version", "physics_list", "em_constructor", "production_cut_mm")
LABELS = ("labels", "change", "frac", "change_since_t0", "change_geometric", "change_chemical",
          "rust_frac", "steel_loss_frac", "d_scat_density_per_cm", "d_zeff")
missing = []


def show(path):
    r = read_trajectory_h5(path)
    a = r["attrs"]
    print(f"\n--- {path.name}: datasets")
    for k, shp in sorted(r["shapes"].items()):
        print(f"  {k:24s} {shp}")
    print("  per trajectory:")
    for k in TRAJ + (GEANT4 if a.get("engine") == "geant4" else ()):
        if k not in a:
            missing.append(f"{path.name}: attr {k}")
        print(f"    {k:26s} {json.dumps(a.get(k, 'MISSING'))[:150]}")
    print("  per state:")
    for k in STATE:
        if k not in r["state"]:
            missing.append(f"{path.name}: state/{k}")
        else:
            print(f"    {k:26s} {r['state'][k].tolist()}")
    print("  per window [T, W]:")
    for k in WINDOW:
        if k not in r["window"]:
            missing.append(f"{path.name}: window/{k}")
        else:
            print(f"    {k:26s} {r['window'][k].tolist()}")
    for k in LABELS:
        if k not in r["shapes"]:
            missing.append(f"{path.name}: dataset {k}")
    with h5py.File(path) as h:
        s1 = h["features_s1"][:]
        acc = s1[:, :, 8].sum(axis=(2, 3, 4))
        print(f"  count channel sum per window {acc.astype(int).tolist()} == window/n_accepted: "
              f"{np.array_equal(acc.astype(int), r['window']['n_accepted'])}")
        if "change_since_t0" in h:
            print(f"  change_since_t0 / chemical / geometric voxels per state: "
                  f"{h['change_since_t0'][:].sum(axis=(1,2,3)).tolist()} / "
                  f"{h['change_chemical'][:].sum(axis=(1,2,3)).tolist()} / "
                  f"{h['change_geometric'][:].sum(axis=(1,2,3)).tolist()}")
        s2 = h["features_s2"][:]
        gam = [6 * p + 1 for p in range(6)]
        print(f"  Stream-2 gamma channels max = {np.abs(s2[:, :, gam]).max():.3g} (0 at the default response); "
              f"total-secondary channel 39 max = {s2[:, :, 39].max():.3g}")
    return r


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
print("=== part 1: fast-engine mini campaign")
for p in sorted(pathlib.Path(D).glob("*.h5")):
    r = show(p)
    with h5py.File(p) as h:
        s1 = h["features_s1"][:]
        print(f"  windows of step 0 identical? {np.array_equal(s1[0,0], s1[0,1])}")

print("\n--- voxel-axis agreement between features and labels (synthetic one-event hits)")
rows = []
for pid, z in enumerate((800, 700, 600, -600, -700, -800)):
    x = -475.0 if z > 0 else -475.0 + 0.02 * (475.0 - z)
    rows.append(dict(event_id=0, plane_id=pid, track_id=1, parent_id=0, pdg=13, is_primary=1, x_mm=x, y_mm=25.0,
                     z_mm=z, px_MeV=0, py_MeV=0, pz_MeV=-4000, ekin_MeV=4000, edep_MeV=0.1, t_ns=0))
s1, s2, qc = featurize_window(pd.DataFrame(rows))
ix = [tuple(int(v) for v in i) for i in np.argwhere(s1[8] > 0)]
print("  s1 count channel nonzero at (i,j,k) =", ix, "(expected (0,10,19))")
if ix != [(0, 10, 19)]:
    missing.append("voxel axis order")

if len(sys.argv) >= 4:
    print("\n=== part 2: round trip on", sys.argv[3])
    out = root / "roundtrip"
    args = ["--scenes", sys.argv[2], "--hits", sys.argv[3], "--out", str(out)]
    if len(sys.argv) >= 5:
        args += ["--labels", sys.argv[4]]
    assert featurize(args) == 0
    for p in sorted(out.glob("*.h5")):
        show(p)

print("\nMISSING:" if missing else "\nall required fields present")
for m in missing:
    print("  " + m)
sys.exit(1 if missing else 0)
