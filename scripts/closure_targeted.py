#!/usr/bin/env python3
"""Closure of the targeted generator against the untargeted one (WP1.2).

    python scripts/closure_targeted.py --targeted DIR --plane DIR \
        [--reference-h5 traj_0001.h5 --state 0] --out closure.json

Three comparisons on the same scene, all per unit livetime or per six-plane
crossing, so no acceptance factor enters:

1. per-column counts: accepted events (six-plane primary, PoCA inside the
   block) per PoCA (x, y) column, 400 columns, divided by livetime; chi-square
   of targeted against untargeted with Poisson errors;
2. theta^2 between the primary's direction at plane 2 and at plane 3, binned
   in momentum at plane 2: median and mean below (100 mrad)^2;
3. secondary tracks per six-plane crossing on the lower and the upper planes,
   charged (e-, e+) and photons.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vega4d.features.voxelize import featurize_window  # noqa: E402

P_BINS = [0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 50.0, 1e4]          # GeV/c at plane 2
USE = ["event_id", "plane_id", "track_id", "pdg", "is_primary", "px_MeV", "py_MeV", "pz_MeV"]


def one_file(hits: Path) -> dict:
    meta = json.loads(hits.with_name(hits.name.replace(".csv.gz", ".meta.json")).read_text())
    s1, _, qc = featurize_window(hits)
    df = pd.read_csv(hits, usecols=USE)
    prim = df[df["is_primary"] == 1]
    bits = np.left_shift(1, prim["plane_id"].to_numpy(dtype="int64"))
    mask = pd.Series(bits, index=prim["event_id"].to_numpy()).groupby(level=0).agg(
        lambda v: int(np.bitwise_or.reduce(v.to_numpy())))
    six = mask.index[mask == 0b111111]
    cols = ["px_MeV", "py_MeV", "pz_MeV"]
    a = prim[prim["plane_id"] == 2].drop_duplicates("event_id").set_index("event_id").loc[six, cols].to_numpy()
    b = prim[prim["plane_id"] == 3].drop_duplicates("event_id").set_index("event_id").loc[six, cols].to_numpy()
    pa = np.linalg.norm(a, axis=1)
    cosang = np.einsum("ij,ij->i", a, b) / (pa * np.linalg.norm(b, axis=1))
    theta2 = np.arccos(np.clip(cosang, -1.0, 1.0)) ** 2
    sec = df[(df["is_primary"] == 0) & df["event_id"].isin(six)]
    sec = sec.assign(lower=sec["plane_id"] >= 3).drop_duplicates(["event_id", "track_id", "lower"])
    def n(where, pdgs):
        return int((sec["lower"].eq(where) & sec["pdg"].isin(pdgs)).sum())
    return {
        "file": hits.name, "generator": meta.get("generator"),
        "n_primaries": int(meta["n_primaries"]),
        "n_candidates": int(meta.get("n_candidates", meta["n_primaries"])),
        "livetime_days": float(meta["equivalent_livetime_days"]),
        "wall_seconds": float(meta.get("wall_seconds", np.nan)),
        "n_absorbed": int(meta.get("n_absorbed", -1)),
        "n_six_plane": int(len(six)), "n_accepted": int(qc["n_accepted"]),
        "columns": s1[8].sum(axis=2).astype(np.int64),            # [20, 20] accepted events per (x, y) column
        "voxels": s1[8].astype(np.int64),
        "p_gev": pa / 1000.0, "theta2": theta2,
        "sec": {"lower_charged": n(True, [11, -11]), "lower_photons": n(True, [22]),
                "upper_charged": n(False, [11, -11]), "upper_photons": n(False, [22])},
    }


def pool(files: list[Path], label: str) -> dict:
    parts = []
    for f in files:
        parts.append(one_file(f))
        print(f"  {label} {f.name}: six-plane {parts[-1]['n_six_plane']}, "
              f"livetime {parts[-1]['livetime_days']:.4f} d", flush=True)
    out = {k: sum(p[k] for p in parts) for k in ("n_primaries", "n_candidates", "livetime_days",
                                                  "wall_seconds", "n_absorbed", "n_six_plane", "n_accepted")}
    out["columns"] = sum(p["columns"] for p in parts)
    out["voxels"] = sum(p["voxels"] for p in parts)
    out["p_gev"] = np.concatenate([p["p_gev"] for p in parts])
    out["theta2"] = np.concatenate([p["theta2"] for p in parts])
    out["sec"] = {k: sum(p["sec"][k] for p in parts) for k in parts[0]["sec"]}
    out["generator"] = parts[0]["generator"]
    return out


def chi2_rates(n_a, l_a, n_b, l_b) -> tuple[float, int]:
    """Chi-square that two sets of Poisson counts share their rates: the pooled
    rate is the null, so the expected counts are r (l_a, l_b) with r = (n_a + n_b) / (l_a + l_b)."""
    n_a, n_b = np.asarray(n_a, float).ravel(), np.asarray(n_b, float).ravel()
    tot = n_a + n_b
    ok = tot > 0
    ea, eb = tot[ok] * l_a / (l_a + l_b), tot[ok] * l_b / (l_a + l_b)
    return float(((n_a[ok] - ea) ** 2 / ea + (n_b[ok] - eb) ** 2 / eb).sum()), int(ok.sum())


def chi2_p(chi2: float, dof: int) -> float:
    from scipy.stats import chi2 as c
    return float(c.sf(chi2, dof))


def med_err(x: np.ndarray, rng, n_boot: int = 200) -> float:
    if len(x) < 5:
        return float("nan")
    return float(np.std([np.median(rng.choice(x, len(x))) for _ in range(n_boot)]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--targeted", required=True)
    ap.add_argument("--plane", required=True)
    ap.add_argument("--reference-h5", default=None, help="untargeted trajectory h5 (count channel, livetime)")
    ap.add_argument("--state", type=int, default=0)
    ap.add_argument("--out", default="closure_targeted.json")
    a = ap.parse_args(argv)
    rng = np.random.default_rng(0)
    t = pool(sorted(Path(a.targeted).glob("hits_*.csv.gz")), "targeted")
    p = pool(sorted(Path(a.plane).glob("hits_*.csv.gz")), "plane")
    res: dict = {"targeted": {}, "plane": {}}
    for name, d in (("targeted", t), ("plane", p)):
        res[name] = {k: d[k] for k in ("generator", "n_primaries", "n_candidates", "livetime_days", "wall_seconds",
                                       "n_absorbed", "n_six_plane", "n_accepted")}
        res[name]["six_plane_per_day"] = d["n_six_plane"] / d["livetime_days"]
        res[name]["six_plane_per_day_err"] = np.sqrt(d["n_six_plane"]) / d["livetime_days"]
        res[name]["accepted_per_day"] = d["n_accepted"] / d["livetime_days"]
        res[name]["absorbed_per_day"] = d["n_absorbed"] / d["livetime_days"]
        res[name]["livetime_days_per_core_hour"] = d["livetime_days"] / (d["wall_seconds"] / 3600.0)
        res[name]["tracked_per_core_second"] = d["n_primaries"] / d["wall_seconds"]
    res["speedup_livetime_per_core_second"] = (res["targeted"]["livetime_days_per_core_hour"]
                                               / res["plane"]["livetime_days_per_core_hour"])

    # 1. per-column counts per unit livetime
    c2, dof = chi2_rates(t["columns"], t["livetime_days"], p["columns"], p["livetime_days"])
    res["columns_vs_fresh_plane"] = {"chi2": c2, "dof": dof - 1, "p": chi2_p(c2, dof - 1),
                                     "rate_ratio": (t["n_accepted"] / t["livetime_days"]) / (p["n_accepted"] / p["livetime_days"]),
                                     "rate_ratio_err": float(np.sqrt(1 / t["n_accepted"] + 1 / p["n_accepted"]))}
    c2v, dofv = chi2_rates(t["voxels"], t["livetime_days"], p["voxels"], p["livetime_days"])
    res["voxels_vs_fresh_plane"] = {"chi2": c2v, "dof": dofv - 1, "p": chi2_p(c2v, dofv - 1)}
    if a.reference_h5:
        import h5py
        with h5py.File(a.reference_h5, "r") as f:
            cnt = f["features_s1"][a.state, :, 8].astype(np.float64).sum(axis=0)        # [20, 20, 20]
            live = float(f["window/livetime_days"][a.state].sum())
            n_six_ref = int(f["window/n_six_plane"][a.state].sum())
        n_ref = cnt.sum()
        c2r, dofr = chi2_rates(t["columns"], t["livetime_days"], cnt.sum(axis=2), live)
        c2rv, dofrv = chi2_rates(t["voxels"], t["livetime_days"], cnt, live)
        res["columns_vs_reference"] = {
            "reference": str(a.reference_h5), "state": a.state, "reference_livetime_days": live,
            "reference_accepted": float(n_ref), "chi2": c2r, "dof": dofr - 1, "p": chi2_p(c2r, dofr - 1),
            "rate_ratio": (t["n_accepted"] / t["livetime_days"]) / (n_ref / live),
            "rate_ratio_err": float(np.sqrt(1 / t["n_accepted"] + 1 / n_ref)),
            "six_plane_rate_ratio": (t["n_six_plane"] / t["livetime_days"]) / (n_six_ref / live),
            "six_plane_rate_ratio_err": float(np.sqrt(1 / t["n_six_plane"] + 1 / n_six_ref))}
        res["voxels_vs_reference"] = {"chi2": c2rv, "dof": dofrv - 1, "p": chi2_p(c2rv, dofrv - 1)}
        # the fresh untargeted run against the same reference: what "within statistics" looks like
        c2pp, dofpp = chi2_rates(p["columns"], p["livetime_days"], cnt.sum(axis=2), live)
        res["fresh_plane_vs_reference"] = {"chi2": c2pp, "dof": dofpp - 1, "p": chi2_p(c2pp, dofpp - 1)}

    # 2. theta^2 by momentum
    rows = []
    for lo, hi in zip(P_BINS[:-1], P_BINS[1:]):
        row = {"p_lo_gev": lo, "p_hi_gev": hi}
        for name, d in (("targeted", t), ("plane", p)):
            x = d["theta2"][(d["p_gev"] >= lo) & (d["p_gev"] < hi)] * 1e6           # mrad^2
            core = x[x < 1e4]
            row[name] = {"n": int(len(x)), "median_mrad2": float(np.median(x)) if len(x) else None,
                         "median_err": med_err(x[:200000], rng),
                         "mean_below_100mrad_mrad2": float(core.mean()) if len(core) else None,
                         "mean_err": float(core.std() / np.sqrt(len(core))) if len(core) > 1 else None,
                         "frac_above_100mrad": float((x >= 1e4).mean()) if len(x) else None}
        tt, pp = row["targeted"], row["plane"]
        row["median_pull"] = (tt["median_mrad2"] - pp["median_mrad2"]) / np.hypot(tt["median_err"], pp["median_err"])
        row["mean_pull"] = (tt["mean_below_100mrad_mrad2"] - pp["mean_below_100mrad_mrad2"]) / np.hypot(tt["mean_err"], pp["mean_err"])
        row["count_share_pull"] = ((tt["n"] / t["n_six_plane"] - pp["n"] / p["n_six_plane"])
                                   / np.sqrt(tt["n"] / t["n_six_plane"] ** 2 + pp["n"] / p["n_six_plane"] ** 2))
        rows.append(row)
    res["theta2_by_momentum"] = rows

    # 3. secondary tracks per six-plane crossing
    sec = {}
    for k in t["sec"]:
        yt, yp = t["sec"][k] / t["n_six_plane"], p["sec"][k] / p["n_six_plane"]
        # tracks cluster within events; the Poisson error on the track count is a lower bound
        err = np.hypot(np.sqrt(t["sec"][k]) / t["n_six_plane"], np.sqrt(p["sec"][k]) / p["n_six_plane"])
        sec[k] = {"targeted_per_crossing": yt, "plane_per_crossing": yp, "ratio": yt / yp,
                  "ratio_err_poisson": err / yp, "pull_poisson": (yt - yp) / err}
    res["secondaries_per_crossing"] = sec

    Path(a.out).write_text(json.dumps(res, indent=1, default=float) + "\n")
    T, P = res["targeted"], res["plane"]
    print(f"\ntargeted: {T['n_candidates']:,} candidates, {T['n_primaries']:,} tracked, {T['livetime_days']:.4f} d, "
          f"{T['n_six_plane']:,} six-plane; plane: {P['n_primaries']:,} thrown, {P['livetime_days']:.4f} d, {P['n_six_plane']:,} six-plane")
    print(f"six-plane per day: targeted {T['six_plane_per_day']:.0f} +- {T['six_plane_per_day_err']:.0f}, "
          f"plane {P['six_plane_per_day']:.0f} +- {P['six_plane_per_day_err']:.0f}")
    for key in ("columns_vs_fresh_plane", "columns_vs_reference", "fresh_plane_vs_reference",
                "voxels_vs_fresh_plane", "voxels_vs_reference"):
        if key in res:
            r = res[key]
            extra = f", rate ratio {r['rate_ratio']:.4f} +- {r['rate_ratio_err']:.4f}" if "rate_ratio" in r else ""
            print(f"{key}: chi2 {r['chi2']:.1f} / {r['dof']} (p = {r['p']:.3f}){extra}")
    print("theta^2 by momentum at plane 2 (median mrad^2 targeted | plane | pull; mean<100mrad pull):")
    for r in rows:
        print(f"  {r['p_lo_gev']:>5g}-{r['p_hi_gev']:<6g} n {r['targeted']['n']:>8d} | {r['plane']['n']:>8d}   "
              f"{r['targeted']['median_mrad2']:9.3f} | {r['plane']['median_mrad2']:9.3f} | {r['median_pull']:+.2f}   {r['mean_pull']:+.2f}"
              f"   share pull {r['count_share_pull']:+.2f}")
    print("secondary tracks per six-plane crossing (targeted | plane | ratio):")
    for k, v in sec.items():
        print(f"  {k:14s} {v['targeted_per_crossing']:.5f} | {v['plane_per_crossing']:.5f} | {v['ratio']:.4f} +- {v['ratio_err_poisson']:.4f}")
    print(f"livetime per core-second, targeted / plane: {res['speedup_livetime_per_core_second']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
