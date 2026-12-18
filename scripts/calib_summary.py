#!/usr/bin/env python3
"""Calibration summary: measure_run.py on every full-hits window of a campaign's
calibration blocks, one row per window and one pooled row per (block, physics).

    python scripts/calib_summary.py --root data_full/phaseA --out data_full/phaseA/summary

Writes summary_windows.csv, summary.csv (pooled over the windows of a block
and physics setting) and summary.md (the table). Yields are distinct
secondary tracks reaching a LOWER plane per 1e4 thrown primaries.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_run import measure  # noqa: E402

YIELD = ["e-", "e+", "mu-", "mu+", "p", "pi+", "pi-"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="data_full/phaseA")
    ap.add_argument("--out", default=None)
    ap.add_argument("--match", default="hits_calib_*.csv.gz")
    a = ap.parse_args(argv)
    root = Path(a.root)
    out = Path(a.out or root / "summary")
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for hits in sorted((root / "hits_qc").glob(f"*/{a.match}")):
        meta_path = hits.with_name(hits.name.replace(".csv.gz", ".meta.json"))
        meta = json.loads(meta_path.read_text())
        if float(meta.get("qc_fraction", 1.0)) < 1.0:
            continue                                    # a QC sample, not the full window
        m = measure(hits, meta_path)
        ch = m["lower_secondaries_per_1e4_charged"]
        row = {"physics": hits.parent.name, "block": m["scene_id"].replace("calib_", "").replace("_t00", ""),
               "window": int(hits.name.split("_w")[-1].split(".")[0]),
               "n_primaries": m["n_primaries"], "n_six_plane": m["n_six_plane"],
               "six_plane_fraction": m["six_plane_fraction"],
               "upper_only_fraction": m["upper_only_fraction"],
               "absorbed_fraction": m["absorbed_fraction"],
               "theta2_mean_mrad2": m["theta2_lower_mean_mrad2"],
               "theta2_median_mrad2": m["theta2_lower_median_mrad2"],
               "theta2_mean_below_100mrad_mrad2": m["theta2_lower_mean_below_100mrad_mrad2"],
               "theta2_frac_above_100mrad": m["theta2_lower_frac_above_100mrad"],
               "lower_charged_per_1e4": sum(ch.values()),
               "lower_photons_per_1e4": sum(m["lower_secondaries_per_1e4_photons"].values()),
               "lower_neutral_other_per_1e4": sum(m["lower_secondaries_per_1e4_neutral_other"].values())}
        row.update({f"lower_{k}_per_1e4": ch.get(k, 0.0) for k in YIELD})
        rows.append(row)
        print(f"  {row['physics']:16s} {row['block']:15s} w{row['window']}  six-plane {row['six_plane_fraction']:.5f}  "
              f"theta2 {row['theta2_mean_mrad2']:.1f} mrad2  charged {row['lower_charged_per_1e4']:.1f}/1e4", flush=True)
    if not rows:
        print("no full-hits calibration windows found", file=sys.stderr)
        return 1
    w = pd.DataFrame(rows)
    w.to_csv(out / "summary_windows.csv", index=False)
    num = [c for c in w.columns if c not in ("physics", "block", "window", "n_primaries", "n_six_plane")]
    g = w.groupby(["physics", "block"], sort=False)
    s = g[num].mean()                                   # equal-size windows: the mean is the pooled value
    s.insert(0, "n_windows", g.size())
    s.insert(1, "n_primaries", g["n_primaries"].sum())
    s.insert(2, "n_six_plane", g["n_six_plane"].sum())
    s = s.reset_index()
    s.to_csv(out / "summary.csv", index=False, float_format="%.6g")
    cols = [("physics", "Physics"), ("block", "Block"), ("six_plane_fraction", "Six-plane"),
            ("absorbed_fraction", "Absorbed"), ("theta2_mean_below_100mrad_mrad2", "mean θ² <100 mrad, mrad²"),
            ("theta2_median_mrad2", "median θ², mrad²"), ("lower_charged_per_1e4", "charged /1e4"),
            ("lower_e-_per_1e4", "e− /1e4"), ("lower_e+_per_1e4", "e+ /1e4"),
            ("lower_photons_per_1e4", "γ /1e4")]
    lines = ["| " + " | ".join(h for _, h in cols) + " |", "|" + " --- |" * len(cols)]
    for _, r in s.iterrows():
        lines.append("| " + " | ".join(str(r[c]) if isinstance(r[c], str) else f"{r[c]:.4g}" for c, _ in cols) + " |")
    (out / "summary.md").write_text(
        "Calibration blocks, pooled over the windows of each block (yields: distinct secondary tracks on a "
        "lower plane per 1e4 thrown primaries).\n\n" + "\n".join(lines) + "\n")
    print(f"written: {out}/summary.csv, summary_windows.csv, summary.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
