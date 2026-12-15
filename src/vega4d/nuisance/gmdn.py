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

__all__ = ["CITATION", "parse_gmdn", "fit_nuisance", "ar1_plus_white", "nuisance_block", "write_block",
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


def ar1_plus_white(x: np.ndarray, lags: tuple[int, ...] = (1, 2, 3, 5, 10, 20)) -> dict:
    """Describe a regularly sampled series (NaN = missing) as an AR(1) drift
    plus white noise. Two readings are returned:

    * plain: ``phi`` = lag-one autocorrelation and the series' own sd (the
      whole residual treated as the drift);
    * split: the drift is the part whose autocovariance decays geometrically,
      phi_s = c(2) / c(1), drift variance c(1) / phi_s, the rest white. Falls
      back to the plain reading when the split is not defined (c(1) <= 0,
      c(2) <= 0 or a drift variance above the total).
    """
    x = np.asarray(x, dtype=float)
    x = x - np.nanmean(x)

    def cov(k: int) -> float:
        a, b = x[:-k] if k else x, x[k:]
        ok = ~np.isnan(a) & ~np.isnan(b)
        return float(np.mean(a[ok] * b[ok])) if ok.sum() > 10 else float("nan")

    c0, c1, c2 = cov(0), cov(1), cov(2)
    phi = c1 / c0 if c0 > 0 else float("nan")
    out = {"phi": phi, "sd": math.sqrt(c0) if c0 > 0 else float("nan"),
           "innovation_sd": math.sqrt(c0 * (1 - phi * phi)) if c0 > 0 and abs(phi) < 1 else float("nan"),
           "correlation_time": -1.0 / math.log(phi) if 0 < phi < 1 else float("nan"),
           "acf": {int(k): cov(k) / c0 for k in lags if k < len(x) - 10}}
    split_ok = c1 > 0 and c2 > 0 and c2 < c1 and c1 * c1 / c2 <= c0
    phi_s = c2 / c1 if split_ok else phi
    var_d = c1 / phi_s if split_ok else c0
    out.update({"split_phi": phi_s, "split_drift_sd": math.sqrt(var_d) if var_d > 0 else float("nan"),
                "split_white_sd": math.sqrt(max(c0 - var_d, 0.0)), "split_defined": bool(split_ok)})
    return out


def fit_nuisance(frames: list[pd.DataFrame], channel: str = "V", p0: float | None = None,
                 forbush_drop_pct: float = 2.0, temperature: pd.Series | None = None,
                 annual: bool = True) -> dict:
    """Fit the model of the module docstring to one or more files of the SAME
    station (uncorrected counts with a pressure column).

    ``temperature``: effective atmospheric temperature in K on (or
    interpolable to) the hourly index; adds the term alpha (T_eff - T0) and
    restricts the fit to hours where it is known. ``annual=False`` drops the
    annual harmonic (the temperature term then carries the whole season)."""
    parts = []
    for k, f in enumerate(frames):
        if channel not in f or "pressure_hpa" not in f:
            raise ValueError(f"file {k}: needs columns '{channel}' and 'pressure_hpa'")
        g = f[[channel, "pressure_hpa"]]
        if temperature is not None:
            g = g.assign(teff_k=temperature.reindex(g.index))
        g = g.dropna()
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
    cols = [(files == k).astype(float) for k in range(n_files)] + [p - p0]
    b = n_files
    at: dict[str, int] = {}
    width = [b + 1]

    def add(name: str, block: np.ndarray) -> None:
        at[name] = width[0]
        width[0] += 1 if block.ndim == 1 else block.shape[1]
        cols.append(block)

    if annual:
        add("annual", _harmonics(t, 24.0 * 365.2422))
    add("diurnal", _harmonics(t, 24.0))
    add("semidiurnal", _harmonics(t, 12.0))
    if temperature is not None:
        temp = d["teff_k"].to_numpy()
        t0 = float(np.mean(temp))
        add("temperature", temp - t0)
    x = np.column_stack(cols)
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ coef
    dof = len(y) - x.shape[1]
    cov = np.linalg.inv(x.T @ x) * (resid @ resid / dof)
    beta, beta_se = coef[b], math.sqrt(cov[b, b])
    # The residual is strongly autocorrelated (days), so the least-squares errors
    # above are too small. Robust errors: sandwich estimator with the hours
    # clustered into consecutive blocks of ``_CLUSTER_DAYS`` days.
    blk = np.floor((t - t.min()) / (24.0 * _CLUSTER_DAYS)).astype(int)
    _, inv = np.unique(blk, return_inverse=True)
    score = np.zeros((inv.max() + 1, x.shape[1]))
    np.add.at(score, inv, x * resid[:, None])
    bread = np.linalg.inv(x.T @ x)
    g = score.shape[0]
    cov_r = bread @ (score.T @ score) @ bread * (g / max(g - 1, 1))
    amp = lambda name: (float(math.hypot(coef[at[name]], coef[at[name] + 1]))   # noqa: E731
                        if name in at else float("nan"))

    # pressure's own behaviour: what the simulation must draw from
    px = np.column_stack([np.ones(len(p)), _harmonics(t, 24.0 * 365.2422), _harmonics(t, 24.0),
                          _harmonics(t, 12.0)])
    pc, *_ = np.linalg.lstsq(px, p, rcond=None)

    rs = pd.Series(resid, index=d.index)
    daily_all = rs.resample("1D").mean().where(rs.resample("1D").count() >= 18)   # regular grid, NaN = gap
    daily = daily_all.dropna()
    ar1 = float(daily.autocorr(1)) if len(daily) > 10 else float("nan")
    drift = ar1_plus_white(daily_all.to_numpy())
    years = (d.index[-1] - d.index[0]).total_seconds() / (365.2422 * 86400.0)
    below = (daily < -forbush_drop_pct / 100.0).to_numpy()
    onsets = int((below & ~np.r_[False, below[:-1]]).sum())
    mean_rate = float(d[channel].mean())
    extra = {}
    if temperature is not None:
        k = at["temperature"]
        extra = {"temperature_coeff_pct_per_k": float(100.0 * coef[k]),
                 "temperature_coeff_se_pct_per_k": float(100.0 * math.sqrt(cov[k, k])),
                 "temperature_coeff_se_robust_pct_per_k": float(100.0 * math.sqrt(cov_r[k, k])),
                 "t0_k": t0, "temperature_sd_k": float(np.std(temp)),
                 "corr_beta_alpha": float(cov[b, k] / math.sqrt(cov[b, b] * cov[k, k]))}
    return {
        **extra, "annual_term": bool(annual),
        "drift_phi_daily": drift["phi"], "drift_sd_pct": 100.0 * drift["sd"],
        "drift_innovation_sd_pct": 100.0 * drift["innovation_sd"],
        "drift_correlation_time_days": drift["correlation_time"],
        "drift_acf_daily": drift["acf"],
        "drift_split_defined": drift["split_defined"], "drift_split_phi_daily": drift["split_phi"],
        "drift_split_sd_pct": 100.0 * drift["split_drift_sd"],
        "drift_split_white_sd_pct_daily": 100.0 * drift["split_white_sd"],
        "channel": channel, "n_hours": int(len(d)), "span_years": float(years),
        "mean_rate_per_hour": mean_rate,
        "p0_hpa": p0,
        "barometric_coeff_pct_per_hpa": float(100.0 * beta),
        "barometric_coeff_se_pct_per_hpa": float(100.0 * beta_se),
        "barometric_coeff_se_robust_pct_per_hpa": float(100.0 * math.sqrt(cov_r[b, b])),
        "se_cluster_days": _CLUSTER_DAYS, "se_clusters": int(g),
        "pressure_sd_hpa": float(np.std(p)),
        "pressure_annual_amp_hpa": float(math.hypot(pc[1], pc[2])),
        "pressure_diurnal_amp_hpa": float(math.hypot(pc[3], pc[4])),
        "pressure_semidiurnal_amp_hpa": float(math.hypot(pc[5], pc[6])),
        "seasonal_amp_pct": 100.0 * amp("annual"),
        "seasonal_max_day_of_year": (float(1.0 + (math.atan2(coef[at["annual"]], coef[at["annual"] + 1])
                                                 / (2.0 * math.pi) * 365.2422) % 365.2422)
                                     if annual else float("nan")),
        "diurnal_amp_pct": 100.0 * amp("diurnal"),
        "semidiurnal_amp_pct": 100.0 * amp("semidiurnal"),
        "residual_sd_pct_hourly": float(100.0 * resid.std()),
        "poisson_sd_pct_hourly": float(100.0 / math.sqrt(mean_rate)),
        "residual_sd_pct_daily": float(100.0 * daily.std()),
        "residual_ar1_daily": ar1,
        "forbush_drop_pct": float(forbush_drop_pct),
        "forbush_per_year": float(onsets / years) if years > 0 else float("nan"),
    }


def nuisance_block(fit: dict, station: str, years: list[int], product: str,
                   temperature_source: str | None = None) -> dict:
    """The ``nuisance:`` block of a campaign YAML."""
    r = lambda v, n=4: None if v != v else round(float(v), n)      # noqa: E731
    has_t = "temperature_coeff_pct_per_k" in fit
    tail = {}
    if has_t:
        tail["temperature"] = {
            "quantity": "mass-weighted mean atmospheric temperature (T_eff), K",
            "source": temperature_source or "not recorded",
            "coeff_pct_per_k": r(fit["temperature_coeff_pct_per_k"]),
            "coeff_se_pct_per_k": r(fit["temperature_coeff_se_pct_per_k"], 5),
            "coeff_se_robust_pct_per_k": r(fit["temperature_coeff_se_robust_pct_per_k"], 5),
            "t0_k": r(fit["t0_k"], 2), "sd_k": r(fit["temperature_sd_k"], 2),
            "corr_with_barometric_coeff": r(fit["corr_beta_alpha"], 3)}
    block = {"nuisance": {
        "source": f"GMDN {station} {product}, channel {fit['channel']}, "
                  f"{min(years)}-{max(years)}, {fit['n_hours']} valid hours",
        "citation": CITATION,
        "model": "ln R = a + beta (P - P0)" + (" + alpha (T_eff - T0)" if has_t else "")
                 + (" + annual" if fit.get("annual_term", True) else "")
                 + " + diurnal + semidiurnal + drift + noise",
        "barometric_coeff_pct_per_hpa": r(fit["barometric_coeff_pct_per_hpa"]),
        "barometric_coeff_se_pct_per_hpa": r(fit["barometric_coeff_se_pct_per_hpa"], 5),
        # least-squares error above assumes independent hours; this one allows for the drift
        "barometric_coeff_se_robust_pct_per_hpa": r(fit["barometric_coeff_se_robust_pct_per_hpa"], 5),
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
        "seasonal": {"period_days": 365.2422, "amp_pct": r(fit["seasonal_amp_pct"]),
                     "max_day_of_year": r(fit["seasonal_max_day_of_year"], 1)},
        # slow drift left after the terms above: AR(1) on the daily mean of ln R.
        # x[d+1] = phi x[d] + e, sd(e) = innovation_sd_pct, sd(x) = stationary_sd_pct.
        "drift": {
            "model": "AR(1), daily step, on the residual of ln R",
            "phi_daily": r(fit["drift_phi_daily"], 3),
            "stationary_sd_pct": r(fit["drift_sd_pct"]),
            "stationary_var_pct2": r(fit["drift_sd_pct"] ** 2),
            "innovation_sd_pct": r(fit["drift_innovation_sd_pct"]),
            "correlation_time_days": r(fit["drift_correlation_time_days"], 2),
            "acf_daily": {int(k): r(v, 3) for k, v in fit["drift_acf_daily"].items()},
            # same residual read as AR(1) drift + white day-to-day noise
            "split": {"defined": bool(fit["drift_split_defined"]),
                      "phi_daily": r(fit["drift_split_phi_daily"], 3),
                      "drift_sd_pct": r(fit["drift_split_sd_pct"]),
                      "white_sd_pct_daily": r(fit["drift_split_white_sd_pct_daily"])}},
        "forbush": {"drop_pct": r(fit["forbush_drop_pct"], 2),
                    "per_year": r(fit["forbush_per_year"], 2)},
    }}
    block["nuisance"].update(tail)
    return block


_CLUSTER_DAYS = 30.0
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
