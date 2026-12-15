#!/usr/bin/env python3
"""Measure one simulated window: throughput, acceptance, losses, secondaries.

    python3 scripts/measure_run.py <hits.csv.gz> <meta.json> [--wall-seconds S] [--json]

Works on the hits file of either engine (CONTRACTS.md section 6). Prints

  * muons/s per core            (sidecar wall time, or --wall-seconds; "not recorded" otherwise)
  * six-plane fraction          primaries with a hit on all six planes / thrown
  * upper-only fraction         primaries with hits on planes 0-2 and none on 3-5 / thrown
  * absorbed fraction           primaries stopped in the block / thrown (sidecar counter)
  * secondaries per 1e4 primaries, by species (distinct non-primary tracks that hit a plane)
  * mean primary hits per plane (per thrown primary)
  * equivalent livetime         (sidecar, physics/flux.py bookkeeping)

All fractions are per THROWN primary (sidecar ``n_primaries``), because the
hits file holds no row for a primary that missed every plane. The six-plane
fraction is the number ``scripts/estimate_campaign.py --acceptance`` takes.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

UPPER = (0, 1, 2)
LOWER = (3, 4, 5)
ALL_SIX_MASK = 0b111111
UPPER_MASK = 0b000111
LOWER_MASK = 0b111000
SPECIES = {13: "mu-", -13: "mu+", 11: "e-", -11: "e+", 22: "gamma", 2112: "n", 2212: "p",
           211: "pi+", -211: "pi-"}

NEUTRINOS = {12, 14, 16}
# charged particles a tracking plane can see (ions: PDG codes above 1e9)
CHARGED = {11, 13, 211, 321, 2212}


# Source plane (CONTRACTS.md section 1) and flux.flux_window_per_cm2_min();
# only used when the sidecar carries no equivalent_livetime_days.
_SOURCE_AREA_CM2 = 240.0 * 240.0
_FLUX_CM2_MIN = 0.7682575599


def _first(meta: dict, *names, default=None):
    """First of ``names`` found at the top level of the sidecar or in its ``stats`` block."""
    stats = meta.get("stats") if isinstance(meta.get("stats"), dict) else {}
    for n in names:
        if meta.get(n) is not None:
            return meta[n]
        if stats.get(n) is not None:
            return stats[n]
    return default


def measure(hits_path, meta_path, wall_seconds: float | None = None) -> dict:
    """Return the measurements as a flat dict (also used for hits_calib/summary.csv)."""
    meta = json.loads(Path(meta_path).read_text())
    df = pd.read_csv(hits_path, usecols=["event_id", "plane_id", "track_id", "pdg", "is_primary",
                                         "px_MeV", "py_MeV", "pz_MeV", "ekin_MeV"])
    n_thrown = int(meta["n_primaries"])
    if n_thrown <= 0:
        raise ValueError(f"{meta_path}: n_primaries must be positive")

    prim = df[df["is_primary"] == 1]
    bad_plane = ~df["plane_id"].isin(UPPER + LOWER)
    if bad_plane.any():
        raise ValueError(f"{hits_path}: plane_id outside 0-5 in {int(bad_plane.sum())} rows")
    # bitmask of the planes the primary hit, per event
    bits = np.left_shift(1, prim["plane_id"].to_numpy(dtype="int64"))
    # planes are distinct per (event, primary), but OR (not sum) stays right if a
    # primary ever crosses a plane twice
    mask = pd.Series(bits, index=prim["event_id"].to_numpy()).groupby(level=0).agg(
        lambda v: _or_reduce(v.values))
    n_six = int((mask == ALL_SIX_MASK).sum())
    n_upper_only = int((((mask & UPPER_MASK) == UPPER_MASK) & ((mask & LOWER_MASK) == 0)).sum())
    n_any = int(len(mask))

    sec = df[df["is_primary"] == 0]
    sec_tracks = sec.drop_duplicates(["event_id", "track_id"])
    by_species = sec_tracks["pdg"].value_counts().to_dict()
    per_plane = prim["plane_id"].value_counts().to_dict()

    # --- lower station only (planes 3-5): what a detector below the block sees ----
    sec_low = sec[sec["plane_id"].isin(LOWER)].drop_duplicates(["event_id", "track_id"])
    low_by_pdg = sec_low["pdg"].value_counts().to_dict()

    def per1e4(pdgs):
        return {SPECIES.get(int(k), str(int(k))): low_by_pdg[k] * 1e4 / n_thrown
                for k in sorted(low_by_pdg, key=lambda k: -low_by_pdg[k]) if pdgs(int(k))}

    # --- scattering of six-plane primaries: angle between the direction at plane 2
    # (last plane above the block) and at plane 3 (first plane below it) ----------
    six_events = mask.index[mask == ALL_SIX_MASK]
    cols = ["px_MeV", "py_MeV", "pz_MeV"]
    p_in = prim[prim["plane_id"] == 2].set_index("event_id").loc[six_events, cols].to_numpy()
    p_out = prim[prim["plane_id"] == 3].set_index("event_id").loc[six_events, cols].to_numpy()
    theta2 = np.array([])
    if len(six_events):
        cosang = np.einsum("ij,ij->i", p_in, p_out) / (
            np.linalg.norm(p_in, axis=1) * np.linalg.norm(p_out, axis=1))
        theta2 = np.arccos(np.clip(cosang, -1.0, 1.0)) ** 2

    wall = wall_seconds if wall_seconds is not None else _first(meta, "wall_seconds", "wall_s")
    n_absorbed = _first(meta, "n_absorbed")
    livetime = meta.get("equivalent_livetime_days")
    if livetime is None:
        livetime = n_thrown / (_SOURCE_AREA_CM2 * _FLUX_CM2_MIN) / 1440.0

    out = {
        "scene_id": meta.get("scene_id"),
        "engine": meta.get("engine"),
        "seed": meta.get("seed"),
        "n_primaries": n_thrown,
        "wall_seconds": None if wall is None else float(wall),
        "muons_per_sec": None if not wall else n_thrown / float(wall),
        "n_six_plane": n_six,
        "six_plane_fraction": n_six / n_thrown,
        "n_upper_only": n_upper_only,
        "upper_only_fraction": n_upper_only / n_thrown,
        "n_any_plane": n_any,
        "any_plane_fraction": n_any / n_thrown,
        "n_absorbed": None if n_absorbed is None else int(n_absorbed),
        "absorbed_fraction": None if n_absorbed is None else int(n_absorbed) / n_thrown,
        "n_secondary_tracks": int(len(sec_tracks)),
        "n_secondary_hits": int(len(sec)),
        "secondaries_per_1e4": {SPECIES.get(int(k), str(int(k))): v * 1e4 / n_thrown
                                for k, v in sorted(by_species.items(), key=lambda kv: -kv[1])},
        "lower_secondaries_per_1e4_charged": per1e4(lambda k: abs(k) in CHARGED),
        "lower_secondaries_per_1e4_photons": per1e4(lambda k: k == 22),
        "lower_secondaries_per_1e4_neutral_other": per1e4(
            lambda k: abs(k) not in CHARGED and k != 22 and abs(k) not in NEUTRINOS),
        "theta2_lower_mean_mrad2": float(theta2.mean() * 1e6) if theta2.size else None,
        "theta2_lower_median_mrad2": float(np.median(theta2) * 1e6) if theta2.size else None,
        "theta2_lower_mean_below_100mrad_mrad2": (
            float(theta2[theta2 < 0.01].mean() * 1e6) if (theta2 < 0.01).any() else None),
        "theta2_lower_frac_above_100mrad": float((theta2 >= 0.01).mean()) if theta2.size else None,
        "n_hits_primary": int(len(prim)),
        "primary_hits_per_plane": {int(p): per_plane.get(p, 0) / n_thrown for p in UPPER + LOWER},
        "equivalent_livetime_days": float(livetime),
        "thrown_per_day": meta.get("thrown_per_day"),
    }
    return out


def _or_reduce(values) -> int:
    acc = 0
    for v in values:
        acc |= int(v)
    return acc


def _fmt_livetime(days: float) -> str:
    if days < 1 / 24 / 60:
        return f"{days * 86400:.1f} s"
    if days < 1 / 24:
        return f"{days * 1440:.1f} min"
    if days < 2:
        return f"{days * 24:.2f} h"
    return f"{days:.2f} days"


def format_report(m: dict) -> str:
    def pct(x):
        return "not recorded in the sidecar" if x is None else f"{100 * x:.3f} %"

    lines = [
        f"scene / engine / seed:     {m['scene_id']} / {m['engine']} / {m['seed']}",
        f"primaries thrown:          {m['n_primaries']:,}",
        "muons/s per core:          "
        + (f"{m['muons_per_sec']:,.1f}  ({m['wall_seconds']:.1f} s wall)" if m["muons_per_sec"]
           else "not recorded (no wall time in the sidecar; pass --wall-seconds)"),
        f"six-plane fraction:        {pct(m['six_plane_fraction'])}  ({m['n_six_plane']:,} primaries)",
        f"upper-only fraction:       {pct(m['upper_only_fraction'])}  ({m['n_upper_only']:,})",
        f"any-plane fraction:        {pct(m['any_plane_fraction'])}  ({m['n_any_plane']:,})",
        f"absorbed fraction:         {pct(m['absorbed_fraction'])}"
        + ("" if m["n_absorbed"] is None else f"  ({m['n_absorbed']:,})"),
        f"secondaries per 1e4 primaries (distinct tracks on a plane): "
        f"{m['n_secondary_tracks'] * 1e4 / m['n_primaries']:.2f} total",
    ]
    for name, v in m["secondaries_per_1e4"].items():
        lines.append(f"    {name:<6} {v:10.2f}")
    charged = m["lower_secondaries_per_1e4_charged"]
    lines.append(f"secondary tracks on the LOWER planes per 1e4 primaries, charged: "
                 f"{sum(charged.values()):.2f} total (neutrinos excluded)")
    for name, v in charged.items():
        lines.append(f"    {name:<6} {v:10.2f}")
    lines.append(f"    photons (listed separately): "
                 f"{sum(m['lower_secondaries_per_1e4_photons'].values()):.2f}")
    other = m["lower_secondaries_per_1e4_neutral_other"]
    if other:
        lines.append("    other neutral: " + ", ".join(f"{k} {v:.2f}" for k, v in other.items()))
    if m["theta2_lower_mean_mrad2"] is not None:
        lines.append(f"primary scattering, plane 2 -> plane 3 (six-plane primaries): "
                     f"mean theta^2 {m['theta2_lower_mean_mrad2']:.1f} mrad^2, "
                     f"median {m['theta2_lower_median_mrad2']:.2f} mrad^2, "
                     f"mean below 100 mrad {m['theta2_lower_mean_below_100mrad_mrad2']:.1f} mrad^2 "
                     f"({100 * m['theta2_lower_frac_above_100mrad']:.2f} % above)")
    lines.append("mean primary hits per plane (per thrown primary):")
    for p, v in m["primary_hits_per_plane"].items():
        lines.append(f"    plane {p}  {v:.5f}")
    lines.append(f"equivalent livetime:       {_fmt_livetime(m['equivalent_livetime_days'])}"
                 f"  ({m['equivalent_livetime_days']:.6g} days)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hits", help="hits_<scene>_wNNN.csv.gz")
    ap.add_argument("meta", help="hits_<scene>_wNNN.meta.json")
    ap.add_argument("--wall-seconds", type=float, default=None,
                    help="wall time of the run, when the sidecar does not record it")
    ap.add_argument("--json", action="store_true", help="print the measurements as JSON")
    args = ap.parse_args(argv)
    m = measure(args.hits, args.meta, args.wall_seconds)
    print(json.dumps(m, indent=2) if args.json else format_report(m))
    return 0


if __name__ == "__main__":
    sys.exit(main())
