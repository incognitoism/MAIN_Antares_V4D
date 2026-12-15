"""Atmospheric temperature profile -> effective temperature for the muon rate.

Source used: NCEP-NCAR Reanalysis 1, air temperature on 17 pressure levels,
four times a day, 2.5 degree grid, read from the NOAA PSL THREDDS server as
OPeNDAP ASCII (no netCDF library needed; one request per year for the four
grid points around the station). ERA5 would be finer but needs a CDS account;
the parser below only needs (time, level, T), so an ERA5 extract can be fed to
``effective_temperature`` unchanged.

Cite as: Kalnay et al., "The NCEP/NCAR 40-year reanalysis project", Bull.
Amer. Meteor. Soc. 77, 437-470 (1996); data provided by the NOAA PSL, Boulder,
Colorado, USA, https://psl.noaa.gov.

Effective temperature: for a detector at ground level the muon rate responds
to the whole column, and the usual single-number summary is the mass-weighted
mean temperature,

    T_eff = sum_i w_i T(p_i),   w_i = (pressure thickness of layer i) / p_surface,

with the layers bounded by the mid-points between levels, the lowest layer
starting at the surface pressure and the highest ending at zero pressure.
Levels at pressures above the surface pressure are dropped.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

__all__ = ["CITATION", "BASE", "grid_indices", "year_url", "to_hourly", "STATIONS", "parse_opendap_ascii",
           "mass_weights", "effective_temperature", "bilinear", "teff_series"]

CITATION = ("Kalnay et al., Bull. Amer. Meteor. Soc. 77, 437-470 (1996); NCEP-NCAR Reanalysis 1 "
            "data provided by the NOAA PSL, Boulder, Colorado, USA, https://psl.noaa.gov")
BASE = "https://psl.noaa.gov/thredds/dodsC/Datasets/ncep.reanalysis/pressure/"
_EPOCH = pd.Timestamp("1800-01-01", tz="UTC")
STATIONS = {"Nagoya": (35.15, 136.97)}                 # deg N, deg E


def grid_indices(lat: float, lon: float) -> tuple[int, int, int, int]:
    """Index ranges (lat0, lat1, lon0, lon1) of the 2.5 degree cell holding the
    point. Latitude runs 90 -> -90 (73 points), longitude 0 -> 357.5 (144)."""
    if not (-90.0 < lat < 90.0):
        raise ValueError("latitude must be inside (-90, 90)")
    i0 = int(np.floor((90.0 - lat) / 2.5))
    j0 = int(np.floor((lon % 360.0) / 2.5))
    if j0 >= 143:
        raise ValueError("stations in the last longitude cell (357.5-360) are not supported")
    return i0, i0 + 1, j0, j0 + 1


def year_url(year: int, lat: float, lon: float, now: pd.Timestamp | None = None) -> str:
    """OPeNDAP ASCII URL of one year's profiles for the cell around the point
    (the whole year, or up to ``now`` minus 5 days for the current year)."""
    n = 4 * pd.Timestamp(year=int(year), month=12, day=31).day_of_year
    if now is not None and now.year == year:
        n = min(n, 4 * max(1, (now - pd.Timedelta(days=5)).day_of_year))
    i0, i1, j0, j1 = grid_indices(lat, lon)
    return (f"{BASE}air.{int(year)}.nc.ascii?"
            f"air%5B0:{n - 1}%5D%5B0:16%5D%5B{i0}:{i1}%5D%5B{j0}:{j1}%5D")


def parse_opendap_ascii(text: str) -> dict:
    """OPeNDAP ASCII of one ``air[time][level][lat][lon]`` grid ->
    {time (UTC index), level_hpa, lat, lon, air [t, level, lat, lon] in K}."""
    if "Dataset {" not in text or "-----" not in text:
        raise ValueError("not an OPeNDAP ASCII response" + (": " + text[:200] if text else ""))
    body = text.split("-----", 1)[1]
    m = re.search(r"air\.air\[(\d+)\]\[(\d+)\]\[(\d+)\]\[(\d+)\]", body)
    if not m:
        raise ValueError("no air.air[...] array in the response")
    shape = tuple(int(g) for g in m.groups())
    lines = body.splitlines()
    air = np.full(shape, np.nan)
    maps: dict[str, np.ndarray] = {}
    i = 0
    row = re.compile(r"^\[(\d+)\]\[(\d+)\]\[(\d+)\],\s*(.*)$")
    while i < len(lines):
        ln = lines[i].strip()
        mm = re.match(r"^air\.(time|level|lat|lon)\[\d+\]$", ln)
        if mm:
            maps[mm.group(1)] = np.array([float(v) for v in lines[i + 1].split(",")])
            i += 2
            continue
        r = row.match(ln)
        if r:
            t, lev, la = int(r.group(1)), int(r.group(2)), int(r.group(3))
            if t >= shape[0] or lev >= shape[1] or la >= shape[2]:
                raise ValueError("incomplete OPeNDAP response (row index outside the declared shape)")
            air[t, lev, la, :] = [float(v) for v in r.group(4).split(",")]
        i += 1
    if set(maps) != {"time", "level", "lat", "lon"} or np.isnan(air).any():
        raise ValueError("incomplete OPeNDAP response")
    air = np.where((air < 150.0) | (air > 350.0), np.nan, air)          # the file's valid_range
    time = _EPOCH + pd.to_timedelta(maps["time"], unit="h")
    return {"time": pd.DatetimeIndex(time), "level_hpa": maps["level"], "lat": maps["lat"],
            "lon": maps["lon"], "air": air}


def mass_weights(level_hpa: np.ndarray, p_surface_hpa: float = 1000.0) -> np.ndarray:
    """Weights of the mass-weighted mean (sum to 1; zero for levels below ground)."""
    p = np.asarray(level_hpa, dtype=float)
    order = np.argsort(-p)                              # surface first
    ps = p[order]
    keep = ps <= p_surface_hpa
    if keep.sum() < 2:
        raise ValueError("fewer than two levels above the surface")
    q = ps[keep]
    edges = np.r_[p_surface_hpa, 0.5 * (q[:-1] + q[1:]), 0.0]
    w = np.zeros(len(p))
    w[order[keep]] = (edges[:-1] - edges[1:]) / p_surface_hpa
    return w


def effective_temperature(level_hpa: np.ndarray, air: np.ndarray,
                          p_surface_hpa: float = 1000.0) -> np.ndarray:
    """Mass-weighted mean temperature; ``air`` is [..., level]."""
    return np.asarray(air, dtype=float) @ mass_weights(level_hpa, p_surface_hpa)


def bilinear(grid: dict, lat: float, lon: float) -> np.ndarray:
    """[t, level] at the point, from the 2 x 2 cell of ``parse_opendap_ascii``."""
    la, lo, a = grid["lat"], grid["lon"], grid["air"]
    if len(la) != 2 or len(lo) != 2:
        raise ValueError("expected a 2 x 2 cell")
    u = (lat - la[0]) / (la[1] - la[0])
    v = ((lon % 360.0) - lo[0]) / (lo[1] - lo[0])
    if not (-1e-9 <= u <= 1 + 1e-9 and -1e-9 <= v <= 1 + 1e-9):
        raise ValueError("point outside the cell")
    return ((1 - u) * (1 - v) * a[:, :, 0, 0] + (1 - u) * v * a[:, :, 0, 1]
            + u * (1 - v) * a[:, :, 1, 0] + u * v * a[:, :, 1, 1])


def teff_series(grids: list[dict], lat: float, lon: float, p_surface_hpa: float = 1000.0) -> pd.Series:
    """Six-hourly effective temperature (K) over all the given years."""
    parts = [pd.Series(effective_temperature(g["level_hpa"], bilinear(g, lat, lon), p_surface_hpa),
                       index=g["time"]) for g in grids]
    s = pd.concat(parts).sort_index()
    return s[~s.index.duplicated()].rename("teff_k")


def to_hourly(teff: pd.Series, index: pd.DatetimeIndex, max_gap_hours: float = 12.0) -> pd.Series:
    """Linear interpolation in time onto ``index``; NaN where the nearest
    profiles are more than ``max_gap_hours`` apart or outside the series."""
    t = teff.dropna()
    x = t.index.as_unit(index.unit).asi8.astype(float)
    xi = index.asi8.astype(float)
    y = np.interp(xi, x, t.to_numpy(), left=np.nan, right=np.nan)
    j = np.clip(np.searchsorted(x, xi), 1, len(x) - 1)
    gap = (x[j] - x[j - 1]) / float(pd.Timedelta(hours=1).as_unit(index.unit).value)
    y[gap > max_gap_hours] = np.nan
    return pd.Series(y, index=index, name="teff_k")
