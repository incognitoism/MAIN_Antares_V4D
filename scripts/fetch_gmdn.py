#!/usr/bin/env python3
"""Download GMDN hourly muon data and fit the nuisance model (prompt B (d)).

    python scripts/fetch_gmdn.py --station Nagoya --years 2023 2024 2025 \
        --out data_ext/gmdn --block configs/nuisance_gmdn.yaml
    python scripts/fetch_gmdn.py ... --into configs/campaign_phaseA.yaml   # write into a campaign YAML
    python scripts/fetch_gmdn.py --no-fetch ...                            # fit files already on disk

Fetches the archive's link list, then the uncorrected (NC) file of each year
(the fit needs counts that still carry the pressure effect). If an NC file
has no pressure column, the pressure is taken from the corrected (CP) file of
the same station and year. Files are kept exactly as served, header included
(the archive's conditions ask for the header to travel with the data).

Data: Global Muon Detector Network, Shinshu University. Cite as
"GMDN collaboration, Global Muon Detector Network (GMDN) data,
http://hdl.handle.net/10091/0002001448".
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from vega4d.nuisance import gmdn  # noqa: E402

UA = "vega4d-fetch-gmdn/0.1 (research script)"


def _get(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch(station: str, years: list[int], out: Path, product: str, pause: float = 1.0) -> dict[int, Path]:
    index = gmdn.parse_index(_get(gmdn.INDEX[product]).decode("utf-8", "replace"), station)
    if not index:
        raise SystemExit(f"no {product} files for station '{station}' in the archive's link list "
                         f"(stations are spelled Hobart, Kuwait, Nagoya, SaoMartinho, Syowa)")
    got = {}
    for y in years:
        if y not in index:
            print(f"  {station} {y}: not in the archive ({product}); skipped")
            continue
        dest = out / product / station / index[y].rsplit("/", 1)[-1]
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = _get(index[y])
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            print(f"  fetched {index[y]} ({len(data) / 1e6:.2f} MB)")
            time.sleep(pause)                          # be gentle with the server
        got[y] = dest
    return got


def local(station: str, years: list[int], out: Path, product: str) -> dict[int, Path]:
    got = {}
    for y in years:
        hits = sorted((out / product / station).glob(f"*{y}_*.txt"))
        if hits:
            got[y] = hits[-1]
    return got


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--station", default="Nagoya")
    ap.add_argument("--years", type=int, nargs="+", default=[2023, 2024, 2025])
    ap.add_argument("--channel", default="V", help="directional channel (default V, vertical)")
    ap.add_argument("--out", default="data_ext/gmdn")
    ap.add_argument("--block", default="configs/nuisance_gmdn.yaml", help="write the nuisance block here")
    ap.add_argument("--into", default=None, help="also write the block into this campaign YAML")
    ap.add_argument("--no-fetch", action="store_true", help="use the files already under --out")
    ap.add_argument("--forbush-drop-pct", type=float, default=2.0)
    a = ap.parse_args(argv)
    out = Path(a.out)
    get = local if a.no_fetch else fetch
    nc = get(a.station, a.years, out, "uncorrected")
    if not nc:
        print("no uncorrected files available", file=sys.stderr)
        return 1
    frames, used = [], []
    cp = None
    for y, path in sorted(nc.items()):
        f = gmdn.parse_gmdn(path)
        if "pressure_hpa" not in f:
            cp = cp or get(a.station, a.years, out, "corrected")
            if y not in cp:
                print(f"  {y}: no pressure in the NC file and no CP file; skipped")
                continue
            f = f.join(gmdn.parse_gmdn(cp[y])[["pressure_hpa"]], how="left")
            print(f"  {y}: pressure taken from the corrected file")
        frames.append(f)
        used.append(y)
    fit = gmdn.fit_nuisance(frames, a.channel, forbush_drop_pct=a.forbush_drop_pct)
    block = gmdn.nuisance_block(fit, a.station, used, "uncorrected")
    gmdn.write_block(block, a.block)
    (out / f"nuisance_fit_{a.station}.json").write_text(json.dumps(fit, indent=2) + "\n")
    if a.into:
        gmdn.write_block(block, a.into, into_campaign=True)
    n = block["nuisance"]
    print(f"{n['source']}")
    print(f"  barometric coefficient {n['barometric_coeff_pct_per_hpa']:+.4f} "
          f"+- {n['barometric_coeff_se_pct_per_hpa']:.4f} %/hPa")
    print(f"  pressure: sd {n['pressure']['sd_hpa']} hPa, semidiurnal {n['pressure']['semidiurnal_amp_hpa']} hPa, "
          f"annual {n['pressure']['annual_amp_hpa']} hPa")
    print(f"  rate: seasonal {n['rate']['seasonal_amp_pct']} %, diurnal {n['rate']['diurnal_amp_pct']} %, "
          f"hourly residual {n['rate']['residual_sd_pct_hourly']} % (Poisson {n['rate']['poisson_sd_pct_hourly']} %), "
          f"daily residual {n['rate']['residual_sd_pct_daily']} %, AR(1) {n['rate']['residual_ar1_daily']}")
    print(f"  Forbush-like drops over {n['forbush']['drop_pct']} %: {n['forbush']['per_year']} per year")
    print(f"  block written to {a.block}" + (f" and into {a.into}" if a.into else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
