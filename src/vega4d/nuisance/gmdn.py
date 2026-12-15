"""GMDN hourly muon count rates -> nuisance model.

Data: Global Muon Detector Network, Shinshu University archive
(http://cosray.shinshu-u.ac.jp/crest/DB/Public/main.php). Cite as:
"GMDN collaboration, Global Muon Detector Network (GMDN) data,
http://hdl.handle.net/10091/0002001448".

File format (read from the header of Nagoya2025_CP_v2.txt on 2026-12-15):
free-text header whose last two lines are the column line
``year month day hour V N S E ... Pres.`` and a line of 42 asterisks; hourly rows, UT at the start of
the hour; count rates in counts per hour; pressure in hPa; -999999 marks a
gap. "CP" files are corrected for pressure, "NC" files are not (and do carry
the pressure column, checked on Nagoya 2023-2025); neither is corrected for
temperature. Files may have level gaps, so every file (one
station-year) gets its own intercept.

Model, fitted by least squares on the hourly log rate of one channel:

    ln R = a_file + beta (P - P0) + annual (sin, cos) + diurnal and
           semidiurnal (sin, cos, local solar time proxy = UT) + residual

Outputs (``fit_nuisance``): the barometric coefficient in %/hPa, the size of
the pressure, seasonal and diurnal terms, the residual scatter against the
Poisson expectation, the day-to-day autocorrelation of the residual and the
rate of Forbush-like drops. These are the numbers the simulation's nuisance
block needs; they are measured, not assumed.
"""

from __future__ import annotations

import io
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

__all__ = ["CITATION", "parse_gmdn", "fit_nuisance", "nuisance_block", "write_block",
           "parse_index", "MISSING"]

CITATION = ("GMDN collaboration, Global Muon Detector Network (GMDN) data, "
            "http://hdl.handle.net/10091/0002001448")
MISSING = -999999
ARCHIVE = "http://cosray.shinshu-u.ac.jp/crest/DB/Public/Archives/"
INDEX = {"uncorrected": ARCHIVE + "GMDN_Uncorrect.php", "corrected": ARCHIVE + "GMDN_Correct.php"}


def parse_index(html: str, station: str) -> dict[int, str]:
    """{year: absolute URL} for one station, from the archive's link list. The
    version suffix differs by file, so URLs are read from the page, never built."""
    out: dict[int, str] = {}
    for href in re.findall(r'href\s*=\s*["\']([^"\']+\.txt)["\']', html, flags=re.I):
        if f"/{station}/" not in href:
            continue
        m = re.search(r"(\d{4})_(?:CP|NC)", href)
        if m:
            out[int(m.group(1))] = href if href.startswith("http") else ARCHIVE + href.lstrip("./")
    return out


def parse_gmdn(path_or_text) -> pd.DataFrame:
    """One GMDN file -> DataFrame indexed by UTC hour; gaps are NaN.
    Columns: the directional channels present in the file, and ``pressure_hpa``
    when the file has a ``Pres.`` column."""
    text = (Path(path_or_text).read_text(errors="replace")
            if not (isinstance(path_or_text, str) and "\n" in path_or_text) else path_or_text)
    lines = text.splitlines()
    star = [i for i, ln in enumerate(lines) if ln.strip() and set(ln.strip()) == {"*"}
            and len(ln.strip()) >= 20]
    data_start = star[-1] + 1 if star else None
    # the column line is the last 'year month day hour ...' line of the header:
    # just above the asterisks in the real files (2023-2025 Nagoya), or just below
    lo = 0 if data_start is None else max(0, data_start - 6)
    hi = len(lines) if data_start is None else min(len(lines), data_start + 3)
    hdr = None
    for i in range(lo, hi):
        if lines[i].lower().split()[:4] == ["year", "month", "day", "hour"]:
            hdr = i
            if data_start is None:
                break
    if hdr is None:
        raise ValueError("no 'year month day hour ...' column line found at the end of the header")
    data_start = max(hdr + 1, data_start or 0)
    cols = lines[hdr].split()
    df = pd.read_csv(io.StringIO("\n".join(lines[data_start:])), sep=r"\s+", header=None,
                     names=cols, engine="python")
    idx = pd.to_datetime(dict(year=df["year"], month=df["month"], day=df["day"],
                              hour=df["hour"]), utc=True)
    df = df.drop(columns=["year", "month", "day", "hour"]).set_index(idx)
    df = df.apply(pd.to_numeric, errors="coerce").astype(float)
    df = df.where(df > MISSING + 1)                     # -999999 = gap
    df = df.rename(columns={c: "pressure_hpa" for c in df.columns if c.lower().startswith("pres")})
    return df[~df.index.duplicated()].sort_index()


def _harmonics(t_hours: np.ndarray, period_h: float) -> np.ndarray:
    w = 2.0 * math.pi * t_hours / period_h
    return np.column_stack([np.sin(w), np.cos(w)])


def fit_nuisance(frames: list[pd.DataFrame], channel: str = "V", p0: float | None = None,
                 forbush_drop_pct: float = 2.0) -> dict:
    """Fit the model of the module docstring to one or more files of the SAME
    station (uncorrected counts with a pressure column)."""
    parts = []
    for k, f in enumerate(frames):
        if channel not in f or "pressure_hpa" not in f:
            raise ValueError(f"file {k}: needs columns '{channel}' and 'pressure_hpa'")
        g = f[[channel, "pressure_hpa"]].dropna()
        g = g[g[channel] > 0]
        parts.append(g.assign(file=k))
    d = pd.concat(parts)
    if len(d) < 24 * 30:
        raise ValueError("fewer than 30 days of valid hourly data")
    y = np.log(d[channel].to_numpy())
    p = d["pressure_hpa"].to_numpy()
    p0 = float(np.mean(p)) if p0 is None else float(p0)
    t = (d.index - pd.Timestamp("2000-01-01", tz="UTC")).total_seconds().to_numpy() / 3600.0
    files = d["file"].to_numpy()
    n_files = int(files.max()) + 1
    x = np.column_stack([(files == k).astype(float) for k in range(n_files)]
                        + [p - p0, _harmonics(t, 24.0 * 365.2422), _harmonics(t, 24.0),
                           _harmonics(t, 12.0)])
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ coef
    dof = len(y) - x.shape[1]
    cov = np.linalg.inv(x.T @ x) * (resid @ resid / dof)
    b = n_files
    beta, beta_se = coef[b], math.sqrt(cov[b, b])
    amp = lambda i: float(math.hypot(coef[i], coef[i + 1]))        # noqa: E731

    # pressure's own behaviour: what the simulation must draw from
    px = np.column_stack([np.ones(len(p)), _harmonics(t, 24.0 * 365.2422), _harmonics(t, 24.0),
                          _harmonics(t, 12.0)])
    pc, *_ = np.linalg.lstsq(px, p, rcond=None)

    rs = pd.Series(resid, index=d.index)
    daily = rs.resample("1D").mean()[rs.resample("1D").count() >= 18]
    ar1 = float(daily.autocorr(1)) if len(daily) > 10 else float("nan")
    years = (d.index[-1] - d.index[0]).total_seconds() / (365.2422 * 86400.0)
    below = (daily < -forbush_drop_pct / 100.0).to_numpy()
    onsets = int((below & ~np.r_[False, below[:-1]]).sum())
    mean_rate = float(d[channel].mean())
    return {
        "channel": channel, "n_hours": int(len(d)), "span_years": float(years),
        "mean_rate_per_hour": mean_rate,
        "p0_hpa": p0,
        "barometric_coeff_pct_per_hpa": float(100.0 * beta),
        "barometric_coeff_se_pct_per_hpa": float(100.0 * beta_se),
        "pressure_sd_hpa": float(np.std(p)),
        "pressure_annual_amp_hpa": float(math.hypot(pc[1], pc[2])),
        "pressure_diurnal_amp_hpa": float(math.hypot(pc[3], pc[4])),
        "pressure_semidiurnal_amp_hpa": float(math.hypot(pc[5], pc[6])),
        "seasonal_amp_pct": 100.0 * amp(b + 1),
        "diurnal_amp_pct": 100.0 * amp(b + 3),
        "semidiurnal_amp_pct": 100.0 * amp(b + 5),
        "residual_sd_pct_hourly": float(100.0 * resid.std()),
        "poisson_sd_pct_hourly": float(100.0 / math.sqrt(mean_rate)),
        "residual_sd_pct_daily": float(100.0 * daily.std()),
        "residual_ar1_daily": ar1,
        "forbush_drop_pct": float(forbush_drop_pct),
        "forbush_per_year": float(onsets / years) if years > 0 else float("nan"),
    }


def nuisance_block(fit: dict, station: str, years: list[int], product: str) -> dict:
    """The ``nuisance:`` block of a campaign YAML."""
    r = lambda v, n=4: None if v != v else round(float(v), n)      # noqa: E731
    return {"nuisance": {
        "source": f"GMDN {station} {product}, channel {fit['channel']}, "
                  f"{min(years)}-{max(years)}, {fit['n_hours']} valid hours",
        "citation": CITATION,
        "model": "ln R = a + beta (P - P0) + annual + diurnal + semidiurnal + residual",
        "barometric_coeff_pct_per_hpa": r(fit["barometric_coeff_pct_per_hpa"]),
        "barometric_coeff_se_pct_per_hpa": r(fit["barometric_coeff_se_pct_per_hpa"], 5),
        "pressure": {
            "p0_hpa": r(fit["p0_hpa"], 2), "sd_hpa": r(fit["pressure_sd_hpa"], 2),
            "annual_amp_hpa": r(fit["pressure_annual_amp_hpa"], 2),
            "diurnal_amp_hpa": r(fit["pressure_diurnal_amp_hpa"], 3),
            "semidiurnal_amp_hpa": r(fit["pressure_semidiurnal_amp_hpa"], 3)},
        "rate": {
            "seasonal_amp_pct": r(fit["seasonal_amp_pct"]),
            "diurnal_amp_pct": r(fit["diurnal_amp_pct"]),
            "semidiurnal_amp_pct": r(fit["semidiurnal_amp_pct"]),
            "residual_sd_pct_hourly": r(fit["residual_sd_pct_hourly"]),
            "poisson_sd_pct_hourly": r(fit["poisson_sd_pct_hourly"]),
            "residual_sd_pct_daily": r(fit["residual_sd_pct_daily"]),
            "residual_ar1_daily": r(fit["residual_ar1_daily"], 3)},
        "forbush": {"drop_pct": r(fit["forbush_drop_pct"], 2),
                    "per_year": r(fit["forbush_per_year"], 2)},
    }}


_BEGIN = "# >>> nuisance block (scripts/fetch_gmdn.py; do not edit by hand) >>>"
_END = "# <<< nuisance block <<<"


def write_block(block: dict, path: str | Path, into_campaign: bool = False) -> None:
    """Write the block as its own YAML file, or (``into_campaign``) replace or
    append the marked block inside an existing campaign YAML, leaving every
    other line untouched."""
    import yaml

    body = f"{_BEGIN}\n{yaml.safe_dump(block, sort_keys=False, allow_unicode=True)}{_END}\n"
    path = Path(path)
    if not into_campaign:
        path.write_text(body)
        return
    text = path.read_text()
    if _BEGIN in text and _END in text:
        a, b = text.index(_BEGIN), text.index(_END) + len(_END) + 1
        text = text[:a] + body + text[b:]
    else:
        if re.search(r"^nuisance:", text, flags=re.M):
            raise ValueError(f"{path} already has an unmarked 'nuisance:' block; remove it first")
        text = text.rstrip("\n") + "\n" + body
    yaml.safe_load(text)                                # must still parse
    path.write_text(text)
