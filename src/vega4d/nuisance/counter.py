"""Two-paddle coincidence counter: log format, rate model, change detection.

LOG FILE (CSV, one row per counting interval, append-only):

    t_start_utc,t_end_utc,live_s,n_a,n_b,n_coinc,pressure_hpa,temperature_c,humidity_pct,note

times ISO-8601 UTC; ``live_s`` the time the counter was actually counting in
the interval; ``n_a``, ``n_b`` singles; ``n_coinc`` coincidences; pressure and
temperature are the means of the sensor readings inside the interval (empty
if none arrived). ``note`` is free text set by the operator ("plate on").

INPUT LINES the logger understands (from a serial device, a pipe or a file;
anything else is counted as garbage and ignored):

    C <n_a> <n_b> <n_coinc>        cumulative counters since power-up
    S <pressure_hPa> <temp_C> [<rel_humidity_pct>]

A counter value below the previous one is treated as a reset of the device
(the new value is taken as the increment). The hardware is not chosen yet
(2026-12-15); whatever it is, its firmware or a small adapter must emit
these two line types.

RATE MODEL (Poisson, log link, exposure = live time), fitted on the burn-in:

    E[n_coinc] = live * exp(a + beta (P - P0) + gamma (T - T0))

CHANGE DETECTION: a pre-registered fractional drop d (from
``scripts/tabletop_predict.py``) defines the alternative. Per interval the
likelihood ratio is LR = (1 - d)^n * exp(mu0 d), with mu0 the model's
prediction. A_t = (A_{t-1} + w_t) LR_t is a mixture over the unknown onset;
it is a non-negative supermartingale under the null started below 1, so
P(A_t >= 1/alpha ever) <= alpha (Ville) when mu0 is the true null rate. mu0
is estimated from the burn-in, so the level is approximate to the extent of
the burn-in's statistical error; the analysis prints that error.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

__all__ = ["COLUMNS", "IntervalAccumulator", "append_row", "load_log", "fit_rate_model",
           "predict", "accidental_rate_per_s", "detect_drop", "RateModel", "Detection"]

COLUMNS = ["t_start_utc", "t_end_utc", "live_s", "n_a", "n_b", "n_coinc",
           "pressure_hpa", "temperature_c", "humidity_pct", "note"]


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class IntervalAccumulator:
    """Turns input lines into interval rows. Intervals are aligned to the
    clock (an hourly interval starts on the hour), so files from different
    days line up."""
    interval_s: float = 600.0
    note: str = ""
    _start: datetime | None = None
    _last_t: datetime | None = None
    _last: tuple | None = None
    _inc: list = field(default_factory=lambda: [0, 0, 0])
    _live: float = 0.0
    _sens: list = field(default_factory=list)
    garbage: int = 0
    resets: int = 0

    def _boundary(self, t: datetime) -> datetime:
        epoch = t.timestamp()
        return datetime.fromtimestamp(epoch - epoch % self.interval_s, tz=timezone.utc)

    def feed(self, line: str, now: datetime) -> list[dict]:
        """Process one input line received at ``now``; returns finished rows."""
        rows = []
        if self._start is None:
            self._start = self._boundary(now)
        while now >= self._start + timedelta(seconds=self.interval_s):
            rows.append(self._close(self._start + timedelta(seconds=self.interval_s)))
        parts = line.split()
        try:
            if parts and parts[0] == "C" and len(parts) == 4:
                cur = tuple(int(v) for v in parts[1:])
                if self._last is not None:
                    reset = any(c < p for c, p in zip(cur, self._last))
                    self.resets += reset
                    for i in range(3):
                        self._inc[i] += cur[i] if reset else cur[i] - self._last[i]
                    # counts and live time of the span between two readings both go to
                    # the interval in which the second reading arrives, so the rate
                    # n / live_s is unbiased (live_s can exceed the nominal interval
                    # by one reading period, or fall short of it by one)
                    self._live += max(0.0, (now - self._last_t).total_seconds())
                self._last, self._last_t = cur, now
            elif parts and parts[0] == "S" and len(parts) in (3, 4):
                vals = [float(v) for v in parts[1:]]
                self._sens.append(vals + [math.nan] * (3 - len(vals)))
            elif parts:
                self.garbage += 1
        except ValueError:
            self.garbage += 1
        return rows

    def _close(self, end: datetime) -> dict:
        sens = np.array(self._sens, dtype=float).reshape(-1, 3)
        with np.errstate(all="ignore"):
            mean = np.nanmean(sens, axis=0) if len(sens) else np.full(3, np.nan)
        row = {"t_start_utc": _iso(self._start), "t_end_utc": _iso(end),
               "live_s": round(self._live, 3), "n_a": self._inc[0], "n_b": self._inc[1],
               "n_coinc": self._inc[2],
               "pressure_hpa": "" if math.isnan(mean[0]) else round(float(mean[0]), 3),
               "temperature_c": "" if math.isnan(mean[1]) else round(float(mean[1]), 3),
               "humidity_pct": "" if math.isnan(mean[2]) else round(float(mean[2]), 2),
               "note": self.note}
        self._start = end
        self._inc, self._live, self._sens = [0, 0, 0], 0.0, []
        return row

    def flush(self, now: datetime) -> dict | None:
        """Close the running interval early (shutdown). Its live time says how
        much of it was counted."""
        if self._start is None or (self._live == 0 and not self._sens):
            return None
        return self._close(now)


def append_row(path: str | Path, row: dict) -> None:
    """Append one row and force it to disk; writes the header for a new file."""
    import os

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)
        fh.flush()
        os.fsync(fh.fileno())


def load_log(paths) -> pd.DataFrame:
    """Read one or more log files; index = interval start (UTC), sorted, duplicates dropped."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    df = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    missing = [c for c in COLUMNS[:6] if c not in df]
    if missing:
        raise ValueError(f"log is missing columns {missing}")
    df["t_start_utc"] = pd.to_datetime(df["t_start_utc"], utc=True)
    df["t_end_utc"] = pd.to_datetime(df["t_end_utc"], utc=True)
    df = df.drop_duplicates("t_start_utc").set_index("t_start_utc").sort_index()
    for c in ("pressure_hpa", "temperature_c", "humidity_pct"):
        if c not in df:
            df[c] = np.nan
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["note"] = df["note"].astype(object).where(df["note"].notna(), "").astype(str) if "note" in df else ""
    return df[df["live_s"] > 0]


def accidental_rate_per_s(n_a, n_b, live_s, tau_s: float):
    """Accidental coincidences: 2 tau R_a R_b for a coincidence window +-tau."""
    live = np.asarray(live_s, dtype=float)
    return 2.0 * tau_s * (np.asarray(n_a) / live) * (np.asarray(n_b) / live)


@dataclass
class RateModel:
    a: float
    beta_per_hpa: float
    gamma_per_c: float
    p0: float
    t0: float
    cov: np.ndarray
    n_intervals: int
    n_counts: int
    deviance_per_dof: float
    use_pressure: bool
    use_temperature: bool

    @property
    def rate_per_hour(self) -> float:
        return 3600.0 * math.exp(self.a)

    @property
    def rate_rel_se(self) -> float:
        return math.sqrt(self.cov[0, 0])

    @property
    def barometric_pct_per_hpa(self) -> float:
        return 100.0 * self.beta_per_hpa

    def se(self, name: str) -> float:
        i = {"a": 0, "beta": 1, "gamma": 2}[name]
        return math.sqrt(self.cov[i, i])


def _design(df: pd.DataFrame, p0: float, t0: float, use_p: bool, use_t: bool) -> np.ndarray:
    p = (df["pressure_hpa"].to_numpy(float) - p0) if use_p else np.zeros(len(df))
    t = (df["temperature_c"].to_numpy(float) - t0) if use_t else np.zeros(len(df))
    return np.column_stack([np.ones(len(df)), np.nan_to_num(p), np.nan_to_num(t)])


def fit_rate_model(df: pd.DataFrame, min_span_hpa: float = 2.0, min_span_c: float = 1.0) -> RateModel:
    """Poisson regression of the coincidence count on pressure and temperature
    (iteratively reweighted least squares). A covariate that is absent, or
    spans less than ``min_span``, is left out (its coefficient is 0)."""
    n = df["n_coinc"].to_numpy(float)
    live = df["live_s"].to_numpy(float)
    p, t = df["pressure_hpa"].to_numpy(float), df["temperature_c"].to_numpy(float)
    use_p = bool(np.isfinite(p).all() and np.ptp(p) >= min_span_hpa)
    use_t = bool(np.isfinite(t).all() and np.ptp(t) >= min_span_c)
    p0 = float(np.mean(p)) if use_p else 0.0
    t0 = float(np.mean(t)) if use_t else 0.0
    x = _design(df, p0, t0, use_p, use_t)
    keep = [0] + ([1] if use_p else []) + ([2] if use_t else [])
    xs = x[:, keep]
    coef = np.zeros(len(keep))
    coef[0] = math.log(max(n.sum(), 0.5) / live.sum())
    for _ in range(50):
        mu = live * np.exp(xs @ coef)
        step = np.linalg.solve(xs.T @ (xs * mu[:, None]), xs.T @ (n - mu))
        coef += step
        if np.max(np.abs(step)) < 1e-10:
            break
    mu = live * np.exp(xs @ coef)
    cov_s = np.linalg.inv(xs.T @ (xs * mu[:, None]))
    full, cov = np.zeros(3), np.zeros((3, 3))
    full[keep] = coef
    cov[np.ix_(keep, keep)] = cov_s
    with np.errstate(divide="ignore", invalid="ignore"):
        dev = 2.0 * np.sum(np.where(n > 0, n * np.log(n / mu), 0.0) - (n - mu))
    dof = max(1, len(n) - len(keep))
    return RateModel(float(full[0]), float(full[1]), float(full[2]), p0, t0, cov, len(n),
                     int(n.sum()), float(dev / dof), use_p, use_t)


def predict(model: RateModel, df: pd.DataFrame) -> np.ndarray:
    """Expected coincidences per interval under the burn-in model."""
    x = _design(df, model.p0, model.t0, model.use_pressure, model.use_temperature)
    return df["live_s"].to_numpy(float) * np.exp(x @ np.array([model.a, model.beta_per_hpa,
                                                              model.gamma_per_c]))


@dataclass
class Detection:
    alarm: bool
    t_alarm: pd.Timestamp | None
    delay_hours: float | None          # from the staged change, if its time was given
    process: np.ndarray                # A_t per monitored interval
    threshold: float
    observed_drop: float               # 1 - observed/expected after the change (or over monitoring)
    observed_drop_se: float


def detect_drop(df: pd.DataFrame, model: RateModel, drop_frac: float, alpha: float = 0.05,
                t_change: pd.Timestamp | None = None, horizon_intervals: int | None = None) -> Detection:
    """Sequential test for a rate drop of ``drop_frac`` on the intervals of
    ``df`` (the monitoring period, after the burn-in). See the module docstring."""
    if not 0.0 < drop_frac < 1.0:
        raise ValueError("drop_frac must be in (0, 1)")
    mu0 = predict(model, df)
    n = df["n_coinc"].to_numpy(float)
    log_lr = n * math.log1p(-drop_frac) + mu0 * drop_frac
    m = len(n)
    h = horizon_intervals or m
    a_t = np.zeros(m)
    a = 0.0
    for i in range(m):
        w = 1.0 / h if i < h else 0.0
        a = (a + w) * math.exp(min(log_lr[i], 700.0))
        a_t[i] = a
    thr = 1.0 / alpha
    over = np.flatnonzero(a_t >= thr)
    t_alarm = df["t_end_utc"].iloc[int(over[0])] if len(over) else None
    after = df.index >= t_change if t_change is not None else np.ones(m, dtype=bool)
    obs, exp = n[after].sum(), mu0[after].sum()
    drop = 1.0 - obs / exp if exp > 0 else float("nan")
    se = math.sqrt(obs) / exp if exp > 0 else float("nan")
    delay = None
    if t_alarm is not None and t_change is not None:
        delay = (t_alarm - t_change).total_seconds() / 3600.0
    return Detection(bool(len(over)), t_alarm, delay, a_t, thr, float(drop), float(se))
