#!/usr/bin/env python3
"""Download NCEP-NCAR Reanalysis 1 temperature profiles above a station and
write the effective (mass-weighted) temperature series.

    python scripts/fetch_ncep_temperature.py --station Nagoya --years 2023 2024 2025
    python scripts/fetch_gmdn.py --no-fetch --temperature data_ext/ncep/teff_Nagoya.csv \
        --block configs/nuisance_gmdn_temperature.yaml

One OPeNDAP ASCII request per year (four grid points, 17 levels, 6-hourly,
about 2 MB), kept as served under --out. Cite: Kalnay et al., Bull. Amer.
Meteor. Soc. 77, 437-470 (1996); NCEP-NCAR Reanalysis 1 data provided by the
NOAA PSL, Boulder, Colorado, USA, https://psl.noaa.gov.
"""
from __future__ import annotations

import argparse
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vega4d.nuisance import temperature as T  # noqa: E402

UA = "vega4d-fetch-ncep/0.1 (research script)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--station", default="Nagoya")
    ap.add_argument("--lat", type=float, default=None, help="deg N (default: the station table)")
    ap.add_argument("--lon", type=float, default=None, help="deg E")
    ap.add_argument("--years", type=int, nargs="+", default=[2023, 2024, 2025])
    ap.add_argument("--p-surface", type=float, default=1000.0, help="surface pressure for the weights, hPa")
    ap.add_argument("--out", default="data_ext/ncep")
    ap.add_argument("--no-fetch", action="store_true")
    a = ap.parse_args(argv)
    if a.lat is None or a.lon is None:
        if a.station not in T.STATIONS:
            print(f"station '{a.station}' is not in the table; give --lat and --lon", file=sys.stderr)
            return 1
        a.lat, a.lon = T.STATIONS[a.station]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    now = pd.Timestamp.now(tz="UTC")
    grids = []
    for y in a.years:
        dest = out / f"air_{a.station}_{y}.opendap.txt"
        if not dest.exists():
            if a.no_fetch:
                print(f"  {y}: no file on disk; skipped")
                continue
            url = T.year_url(y, a.lat, a.lon, now)
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=300) as r:
                data = r.read()
            T.parse_opendap_ascii(data.decode("ascii", "replace"))      # reject error pages before saving
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            print(f"  fetched {y} ({len(data) / 1e6:.2f} MB)")
            time.sleep(1.0)
        grids.append(T.parse_opendap_ascii(dest.read_text()))
    if not grids:
        return 1
    s = T.teff_series(grids, a.lat, a.lon, a.p_surface)
    csv = out / f"teff_{a.station}.csv"
    s.to_frame().to_csv(csv, index_label="time_utc", float_format="%.4f")
    print(f"{a.station} ({a.lat} N, {a.lon} E): {len(s)} six-hourly profiles, "
          f"{s.index[0]:%Y-%m-%d} to {s.index[-1]:%Y-%m-%d}")
    print(f"  T_eff mean {s.mean():.2f} K, sd {s.std():.2f} K, min {s.min():.2f}, max {s.max():.2f}")
    print(f"  weights: {dict(zip(grids[0]['level_hpa'].astype(int).tolist(), T.mass_weights(grids[0]['level_hpa'], a.p_surface).round(4).tolist()))}")
    print(f"  written to {csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
