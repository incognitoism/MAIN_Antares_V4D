#!/usr/bin/env python3
"""Reviewer pack from a finished Phase A: small per-voxel aggregates, labels,
exposure tables, the calibration summary and NUMBERS.md, in one zip.

    python scripts/make_reviewer_pack.py --root data_full/phaseA --out data_full/reviewer_pack

Channels (per voxel, [20, 20, 20], index = (x, y, z) voxel, contract section 1):
  theta_mean      mean 3-D scattering angle of the events whose PoCA is in the voxel, rad
                  (Stream 1 channel 2). NOT mean theta^2: the feature tensors do not hold it.
  count           Stream-1 event count (Stream 1 channel 8), uint32
  sec_lower       [3, ...] mean detected e-/e+ count per event on lower planes 3, 4, 5
                  (Stream 2 channels 6p and 6p+2), charged secondaries above 1 MeV
  theta2_qc_*     deep pairs only: mean theta^2 (rad^2), mean theta and event count from the
                  1 % kept-hits sample of all 64 windows, refitted from the hits
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import h5py
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vega4d.features import poca, tracks  # noqa: E402
from vega4d.features.voxelize import voxel_indices, _line_point  # noqa: E402

LABELS = ["labels", "change", "change_since_t0", "change_geometric", "change_chemical"]
CONTINUOUS = ["frac", "rust_frac", "steel_loss_frac", "dvol_frac", "scat_density_per_cm",
              "d_scat_density_per_cm", "zeff", "d_zeff"]
WINDOW = ["n_primaries", "n_six_plane", "n_accepted", "n_secondary_detected", "n_absorbed",
          "livetime_days", "seed", "wall_seconds"]


def channels(a1, a2):
    """[..., 9, 20,20,20], [..., 40, 20,20,20] -> theta_mean, count, sec_lower[..., 3, ...]."""
    theta = a1[..., 2, :, :, :].astype(np.float32)
    count = np.rint(a1[..., 8, :, :, :]).astype(np.uint32)
    sec = np.stack([a2[..., 6 * p, :, :, :] + a2[..., 6 * p + 2, :, :, :] for p in (3, 4, 5)],
                   axis=-4).astype(np.float32)
    return theta, count, sec


def exposure_table(f, traj, block) -> pd.DataFrame:
    s_n, k_n = f["window/n_primaries"].shape
    sid = [s.decode() if isinstance(s, bytes) else str(s) for s in f["state/scene_id"][...]]
    rows = {"block": block, "trajectory": traj,
            "state": np.repeat(f["state/step_index"][...], k_n),
            "scene_id": np.repeat(sid, k_n), "t_days": np.repeat(f["state/t_days"][...], k_n),
            "window": np.tile(np.arange(k_n), s_n)}
    for w in WINDOW:
        rows[w] = f[f"window/{w}"][...].ravel()
    d = pd.DataFrame(rows)
    d["six_plane_fraction"] = d["n_six_plane"] / d["n_primaries"]
    d["cum_primaries"] = d.groupby("state")["n_primaries"].cumsum()
    d["cum_livetime_days"] = d.groupby("state")["livetime_days"].cumsum()
    d["cum_accepted"] = d.groupby("state")["n_accepted"].cumsum()
    return d


def theta2_from_qc(root: Path, tag: str, scene: str, n_windows: int):
    """Per-voxel sum of theta^2, sum of theta and event count over the kept-hits
    samples of a scene's windows (same track fit and PoCA as the featurizer)."""
    s2, s1, n = np.zeros(8000), np.zeros(8000), np.zeros(8000)
    for w in range(n_windows):
        df = pd.read_csv(root / "hits_qc" / tag / f"hits_{scene}_w{w:03d}.csv.gz")
        ev, _ = tracks.fit_tracks(df)
        if ev.empty:
            continue
        g = lambda c: ev[c].to_numpy()                                  # noqa: E731
        p_in = _line_point(g("ax_in"), g("ay_in"), g("bx_in"), g("by_in"), 0.0)
        p_out = _line_point(g("ax_out"), g("ay_out"), g("bx_out"), g("by_out"), 0.0)
        d_in = np.stack([g("bx_in"), g("by_in"), np.ones(len(ev))], axis=1)
        d_out = np.stack([g("bx_out"), g("by_out"), np.ones(len(ev))], axis=1)
        flat, inside = voxel_indices(poca.poca_lines(p_in, d_in, p_out, d_out)["poca"])
        th = g("theta_total")[inside]
        np.add.at(s2, flat[inside], th * th)
        np.add.at(s1, flat[inside], th)
        np.add.at(n, flat[inside], 1.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        m2 = np.where(n > 0, s2 / n, 0.0)
        m1 = np.where(n > 0, s1 / n, 0.0)
    sh = (20, 20, 20)
    return m2.reshape(sh).astype(np.float32), m1.reshape(sh).astype(np.float32), n.reshape(sh).astype(np.uint32)


def traj_numbers(f, block, traj) -> dict:
    npri, six = f["window/n_primaries"][...], f["window/n_six_plane"][...]
    acc, sec = f["window/n_accepted"][...], f["window/n_secondary_detected"][...]
    a = f.attrs
    js = lambda k: json.loads(a[k]) if k in a and isinstance(a[k], str) else a.get(k)   # noqa: E731
    return {"block": block, "trajectory": traj, "kind": a.get("degradation_kind"),
            "exposure_class": a.get("exposure_class"),
            "states": f["state/step_index"][...].tolist(), "t_days": [round(float(t), 2) for t in f["state/t_days"][...]],
            "onset_days": js("onset_days"), "onset_steps": js("onset_steps"),
            "windows_per_state": int(npri.shape[1]), "primaries_per_state": int(npri[0].sum()),
            "livetime_days_per_state": float(f["window/livetime_days"][0].sum()),
            "six_plane_fraction": float(six.sum() / npri.sum()),
            "six_plane_fraction_per_state": (six.sum(1) / npri.sum(1)).round(6).tolist(),
            "accepted_fraction": float(acc.sum() / npri.sum()),
            "detected_secondaries_per_1e4": float(1e4 * sec.sum() / npri.sum()),
            "changed_voxels_from_prev": [int(c.sum()) for c in f["change"][...]],
            "changed_voxels_since_t0": [int(c.sum()) for c in f["change_since_t0"][...]],
            "changed_voxels_geometric": [int(c.sum()) for c in f["change_geometric"][...]],
            "changed_voxels_chemical": [int(c.sum()) for c in f["change_chemical"][...]]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="data_full/phaseA")
    ap.add_argument("--out", default="data_full/reviewer_pack")
    ap.add_argument("--name", default="phaseA_reviewer_pack")
    ap.add_argument("--tag", default="g4_cut0.1_em0")
    a = ap.parse_args(argv)
    root, out = Path(a.root), Path(a.out)
    stage = out / a.name
    for sub in ("deep", "gold", "calibration"):
        (stage / sub).mkdir(parents=True, exist_ok=True)
    numbers = []
    ds = root / "datasets"

    # ---- deep pairs: cumulative aggregates at k = 1 .. 64 -----------------------
    for block in ("A2_deep_delamination", "A4_deep_healthy"):
        for p in sorted((ds / block).glob("traj_*.h5")):
            traj = p.stem
            with h5py.File(p, "r") as f:
                levels = f["agg/n_windows"][...]
                theta, count, sec = channels(f["agg/features_s1"][...], f["agg/features_s2"][...])
                arrs = {"k_windows": levels.astype(np.int32), "states": f["state/step_index"][...],
                        "t_days": f["state/t_days"][...], "livetime_days": f["agg/livetime_days"][...],
                        "theta_mean": theta, "count": count, "sec_lower": sec}
                for d in LABELS:
                    arrs[d] = f[d][...]
                for d in CONTINUOUS:
                    arrs["continuous_" + d] = f[d][...].astype(np.float32)
                sid = [s.decode() if isinstance(s, bytes) else str(s) for s in f["state/scene_id"][...]]
                qc = [theta2_from_qc(root, a.tag, s, f["window/n_primaries"].shape[1]) for s in sid]
                arrs["theta2_qc_mean"] = np.stack([q[0] for q in qc])
                arrs["theta2_qc_theta_mean"] = np.stack([q[1] for q in qc])
                arrs["theta2_qc_count"] = np.stack([q[2] for q in qc])
                np.savez_compressed(stage / "deep" / f"{block}_{traj}.npz", **arrs)
                exposure_table(f, traj, block).to_csv(stage / "deep" / f"{block}_{traj}_exposure.csv", index=False)
                numbers.append(traj_numbers(f, block, traj))
            print(f"  deep {block} {traj}: levels {levels.tolist()}, qc events {int(arrs['theta2_qc_count'].sum())}", flush=True)

    # ---- gold slice: k = 8 (all windows) ----------------------------------------
    for p in sorted((ds / "A3_gold_slice").glob("traj_*.h5")):
        traj = p.stem
        with h5py.File(p, "r") as f:
            levels = f["agg/n_windows"][...]
            li = int(np.where(levels == f["window/n_primaries"].shape[1])[0][0])
            theta, count, sec = channels(f["agg/features_s1"][:, li], f["agg/features_s2"][:, li])
            arrs = {"k_windows": np.int32(levels[li]), "states": f["state/step_index"][...],
                    "t_days": f["state/t_days"][...], "livetime_days": f["agg/livetime_days"][:, li],
                    "theta_mean": theta, "count": count, "sec_lower": sec}
            for d in LABELS:
                arrs[d] = f[d][...]
            for d in CONTINUOUS:
                arrs["continuous_" + d] = f[d][...].astype(np.float32)
            np.savez_compressed(stage / "gold" / f"A3_gold_slice_{traj}.npz", **arrs)
            exposure_table(f, traj, "A3_gold_slice").to_csv(stage / "gold" / f"A3_gold_slice_{traj}_exposure.csv", index=False)
            numbers.append(traj_numbers(f, "A3_gold_slice", traj))
        print(f"  gold {traj}", flush=True)

    # ---- calibration summary ----------------------------------------------------
    summ = root / "summary"
    calib = None
    for name in ("summary.csv", "summary_windows.csv", "summary.md"):
        if (summ / name).exists():
            (stage / "calibration" / name).write_bytes((summ / name).read_bytes())
    if (summ / "summary.csv").exists():
        calib = pd.read_csv(summ / "summary.csv")
    else:
        print("  WARNING: no calibration summary (run scripts/calib_summary.py first)")

    # ---- NUMBERS.md ---------------------------------------------------------------
    (stage / "numbers.json").write_text(json.dumps(numbers, indent=1, default=str) + "\n")
    with h5py.File(ds / "A3_gold_slice" / "traj_0001.h5", "r") as f:
        at = {k: f.attrs[k] for k in ("physics_list", "production_cut_mm", "em_constructor", "geant4_version",
                                      "secondary_ekin_min_mev", "photon_conversion_prob", "thrown_per_day",
                                      "site_normalisation", "flux_window_per_cm2_min", "generator")}
    L = ["# Phase A numbers", "",
         "Geant4 on the laptop, untargeted generator. Every window is 1e7 thrown primaries.", "",
         "## Settings", ""]
    L += [f"- {k}: {v}" for k, v in at.items()]
    L += ["", "## Trajectories", "",
          "| Block | Trajectory | Kind | Exposure class | States | Windows per state | Days per state | Six-plane | Accepted | Detected secondaries /1e4 |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for n in numbers:
        st = n["states"]
        L.append(f"| {n['block']} | {n['trajectory']} | {n['kind']} | {n['exposure_class']} | "
                 f"{st[0]}–{st[-1]} | {n['windows_per_state']} | {n['livetime_days_per_state']:.3f} | "
                 f"{n['six_plane_fraction']:.5f} | {n['accepted_fraction']:.5f} | {n['detected_secondaries_per_1e4']:.1f} |")
    L += ["", "Six-plane = primaries with a hit on all six planes / thrown. Accepted = of those, PoCA inside the block.",
          "", "## Onset times", "",
          "| Trajectory | Kind | Onset, days | Onset step | State times, days | Changed voxels from previous state | Changed since state 0 | Geometric change (gtx) | Chemical change (gtx) |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for n in numbers:
        if n["block"] != "A3_gold_slice":
            continue
        od = n["onset_days"]
        od_s = ", ".join(f"{k} {v:.1f}" for k, v in od.items()) if isinstance(od, dict) and od else "none"
        os_ = n["onset_steps"]
        os_s = ", ".join(f"{k} {v}" for k, v in os_.items()) if isinstance(os_, dict) and os_ else "none"
        L.append(f"| {n['trajectory']} | {n['kind']} | {od_s} | {os_s} | "
                 f"{n['t_days'][0]:.0f} to {n['t_days'][-1]:.0f}, step {n['t_days'][1] - n['t_days'][0]:.1f} | "
                 f"{n['changed_voxels_from_prev']} | {n['changed_voxels_since_t0']} | "
                 f"{n['changed_voxels_geometric']} | {n['changed_voxels_chemical']} |")
    L += ["", "Deep pairs: states 3 and 4 of traj_0002 (delamination, 123 voxels change between them) and of "
              "traj_0006 (healthy, none).", ""]
    if calib is not None:
        L += ["## Per-material yields (calibration blocks, 2e7 primaries each)", "",
              "Distinct secondary tracks reaching a lower plane per 1e4 thrown primaries; θ² between the "
              "directions at plane 2 and plane 3 for six-plane primaries.", "",
              "| Physics | Block | Six-plane | Absorbed | Mean θ² below 100 mrad, mrad² | Median θ², mrad² | Charged | e− | e+ | μ− | μ+ | p | π± | γ |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for _, r in calib.iterrows():
            L.append(f"| {r['physics']} | {r['block']} | {r['six_plane_fraction']:.5f} | {r['absorbed_fraction']:.5f} | "
                     f"{r['theta2_mean_below_100mrad_mrad2']:.1f} | {r['theta2_median_mrad2']:.2f} | "
                     f"{r['lower_charged_per_1e4']:.1f} | {r['lower_e-_per_1e4']:.1f} | {r['lower_e+_per_1e4']:.2f} | "
                     f"{r['lower_mu-_per_1e4']:.3f} | {r['lower_mu+_per_1e4']:.3f} | {r['lower_p_per_1e4']:.3f} | "
                     f"{r['lower_pi+_per_1e4'] + r['lower_pi-_per_1e4']:.3f} | {r['lower_photons_per_1e4']:.1f} |")
        L.append("")
    L += ["## What is in the arrays", "",
          "- `deep/*.npz`: `theta_mean`, `count` [2 states, 7 levels, 20, 20, 20] and `sec_lower` [2, 7, 3 planes, 20, 20, 20], "
          "cumulative over the first k windows, k = `k_windows` = 1, 2, 4, 8, 16, 32, 64.",
          "- `gold/*.npz`: the same channels at k = 8 for the 12 states: `theta_mean`, `count` [12, 20, 20, 20], `sec_lower` [12, 3, 20, 20, 20].",
          "- `theta_mean` is the mean 3-D scattering angle (rad) of events whose PoCA falls in the voxel. "
          "**It is not mean θ².** The feature tensors do not store θ²; this is a gap in the featurizer.",
          "- `theta2_qc_mean` (deep only, [2, 20, 20, 20], rad²) is mean θ² refitted from the 1 % kept-hits sample of all 64 windows "
          "(`theta2_qc_count` events per voxel, about 1/100 of `count` at k = 64); `theta2_qc_theta_mean` is the mean angle on the same events.",
          "- `sec_lower` is the mean number of detected e−/e+ per event on lower planes 3, 4, 5 (charged, above 1 MeV); "
          "multiply by `count` for totals. Other charged species are not in the per-plane channels.",
          "- Labels: `labels` (current state class), `change` (from the previous state of the trajectory), `change_since_t0`, "
          "`change_geometric`, `change_chemical` (the extended labels' masks), "
          "and `continuous_*` (frac, rust_frac, steel_loss_frac, dvol_frac, scat_density_per_cm, d_scat_density_per_cm, zeff, d_zeff).",
          "- `*_exposure.csv`: one row per (state, window) with thrown, six-plane, accepted, detected secondaries, absorbed, "
          "live time, seed and the cumulative columns.",
          "- Means are float32, counts uint32, labels uint8.", ""]
    (stage / "NUMBERS.md").write_text("\n".join(L))

    # ---- zip -----------------------------------------------------------------------
    files = sorted(p for p in stage.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (stage / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(stage)}\n" for p in files))
    z = out / f"{a.name}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files + [stage / "SHA256SUMS"]:
            zf.write(p, f"{a.name}/{p.relative_to(stage)}")
    mb = z.stat().st_size / 1e6
    print(f"{z}: {mb:.1f} MB, {len(files) + 1} files")
    if mb >= 50:
        print("ERROR: the zip is over 50 MB", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
