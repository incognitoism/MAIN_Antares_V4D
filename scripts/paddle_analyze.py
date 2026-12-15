#!/usr/bin/env python3
"""Analysis of the two-paddle counter log (prompt B (f)).

    python scripts/paddle_analyze.py data_tabletop/paddle_*.csv \
        --burn-in-until 2027-01-15T00:00Z --change-at 2027-01-15T09:00Z \
        --expected-drop 0.10 [--tau-ns 50] [--json out.json]

1. Burn-in (everything before ``--burn-in-until``): Poisson fit of the
   coincidence rate on pressure and temperature; barometric coefficient in
   %/hPa; goodness of fit; accidental-coincidence fraction if ``--tau-ns``.
2. Monitoring (everything after): sequential test for the pre-registered
   fractional drop at level alpha; alarm time; delay from ``--change-at``;
   the observed drop with its error, against the prediction.

``--expected-drop`` is the number committed BEFORE the plate goes on
(scripts/tabletop_predict.py). Without ``--burn-in-until`` only part 1 runs,
on the whole log.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vega4d.nuisance import counter as C  # noqa: E402


def analyze(paths, burn_in_until=None, change_at=None, expected_drop=None, alpha=0.05,
            tau_ns=None) -> dict:
    df = C.load_log(paths)
    ts = lambda s: None if s is None else pd.Timestamp(s, tz="UTC") if pd.Timestamp(s).tzinfo is None else pd.Timestamp(s).tz_convert("UTC")  # noqa: E731
    t_burn, t_change = ts(burn_in_until), ts(change_at)
    burn = df if t_burn is None else df[df["t_end_utc"] <= t_burn]
    if len(burn) < 10:
        raise SystemExit(f"burn-in has {len(burn)} intervals; at least 10 are needed")
    m = C.fit_rate_model(burn)
    out = {"n_intervals": int(len(df)), "burn_in": {
        "intervals": m.n_intervals, "coincidences": m.n_counts,
        "live_hours": float(burn["live_s"].sum() / 3600.0),
        "rate_per_hour": m.rate_per_hour, "rate_rel_se": m.rate_rel_se,
        "barometric_pct_per_hpa": m.barometric_pct_per_hpa if m.use_pressure else None,
        "barometric_se_pct_per_hpa": 100.0 * m.se("beta") if m.use_pressure else None,
        "temperature_pct_per_c": 100.0 * m.gamma_per_c if m.use_temperature else None,
        "temperature_se_pct_per_c": 100.0 * m.se("gamma") if m.use_temperature else None,
        "pressure_span_hpa": float(burn["pressure_hpa"].max() - burn["pressure_hpa"].min()),
        "deviance_per_dof": m.deviance_per_dof}}
    if tau_ns:
        acc = C.accidental_rate_per_s(burn["n_a"].sum(), burn["n_b"].sum(), burn["live_s"].sum(),
                                      tau_ns * 1e-9)
        out["burn_in"]["accidental_fraction"] = float(acc * 3600.0 / m.rate_per_hour)
    if t_burn is not None and expected_drop:
        mon = df[df.index >= t_burn]
        if len(mon):
            d = C.detect_drop(mon, m, expected_drop, alpha, t_change)
            out["monitoring"] = {
                "intervals": int(len(mon)), "expected_drop": expected_drop, "alpha": alpha,
                "alarm": d.alarm, "t_alarm_utc": None if d.t_alarm is None else d.t_alarm.isoformat(),
                "delay_hours": d.delay_hours, "max_process": float(d.process.max()),
                "threshold": d.threshold, "observed_drop": d.observed_drop,
                "observed_drop_se": d.observed_drop_se}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--burn-in-until", default=None)
    ap.add_argument("--change-at", default=None)
    ap.add_argument("--expected-drop", type=float, default=None)
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--tau-ns", type=float, default=None, help="coincidence half-window, for accidentals")
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    r = analyze(a.logs, a.burn_in_until, a.change_at, a.expected_drop, a.alpha, a.tau_ns)
    b = r["burn_in"]
    print(f"burn-in: {b['intervals']} intervals, {b['live_hours']:.1f} live hours, "
          f"{b['coincidences']} coincidences")
    print(f"  rate {b['rate_per_hour']:.2f} per hour (+- {100 * b['rate_rel_se']:.2f} %)")
    if b["barometric_pct_per_hpa"] is not None:
        print(f"  barometric coefficient {b['barometric_pct_per_hpa']:+.3f} +- "
              f"{b['barometric_se_pct_per_hpa']:.3f} %/hPa over a {b['pressure_span_hpa']:.1f} hPa span")
    else:
        print("  barometric coefficient: not fitted (no pressure column, or under 2 hPa of span)")
    if b["temperature_pct_per_c"] is not None:
        print(f"  temperature coefficient {b['temperature_pct_per_c']:+.3f} +- "
              f"{b['temperature_se_pct_per_c']:.3f} %/C")
    print(f"  deviance per degree of freedom {b['deviance_per_dof']:.2f} (1 = Poisson)")
    if "accidental_fraction" in b:
        print(f"  accidental coincidences: {100 * b['accidental_fraction']:.3f} % of the rate")
    if "monitoring" in r:
        m = r["monitoring"]
        print(f"monitoring: {m['intervals']} intervals, pre-registered drop {100 * m['expected_drop']:.1f} %, "
              f"alpha {m['alpha']}")
        if m["alarm"]:
            d = "" if m["delay_hours"] is None else f", {m['delay_hours']:.1f} h after the change"
            print(f"  ALARM at {m['t_alarm_utc']}{d}")
        else:
            print(f"  no alarm (process maximum {m['max_process']:.2f}, threshold {m['threshold']:.0f})")
        print(f"  observed drop {100 * m['observed_drop']:.2f} +- {100 * m['observed_drop_se']:.2f} % "
              f"(predicted {100 * m['expected_drop']:.1f} %)")
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
