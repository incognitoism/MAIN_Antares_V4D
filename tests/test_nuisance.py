"""GMDN nuisance fit (prompt B (d)), exposure class (e), paddle counter (f)."""
import importlib.util
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from vega4d.nuisance import counter as C
from vega4d.nuisance import gmdn
from vega4d.scenes import degradation as dk
from vega4d.scenes.trajectories import generate_trajectory

REPO = Path(__file__).resolve().parents[1]


def _script(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ----------------------------------------------------------------------------- GMDN

BETA, SEASON, DIURNAL = -0.0013, 0.012, 0.002          # per hPa, fractional amplitudes


def gmdn_text(year, rng, level=2.9e6, drop_day=None, with_pressure=True):
    """A synthetic file in the archive's layout (header, asterisks, column line)."""
    idx = pd.date_range(f"{year}-01-01", f"{year}-12-31 23:00", freq="h", tz="UTC")
    t = (idx - pd.Timestamp("2000-01-01", tz="UTC")).total_seconds().to_numpy() / 3600.0
    p = (1000 + 6 * np.sin(2 * np.pi * t / (24 * 365.2422)) + 1.1 * np.sin(2 * np.pi * t / 12)
         + np.cumsum(rng.normal(0, 0.35, len(t))) * 0.3)
    p = p - p.mean() + 1000
    lnr = (math.log(level) + BETA * (p - 1000) + SEASON * np.cos(2 * np.pi * t / (24 * 365.2422))
           + DIURNAL * np.sin(2 * np.pi * t / 24))
    if drop_day is not None:
        day = (idx.day_of_year.to_numpy() - drop_day)
        lnr = lnr - 0.04 * np.where((day >= 0) & (day < 6), np.exp(-day / 2.0), 0.0)
    v = rng.poisson(np.exp(lnr)).astype(float)
    n = rng.poisson(np.exp(lnr) * 0.45).astype(float)
    v[100:130] = gmdn.MISSING                                   # a gap
    rows = []
    for i, ts in enumerate(idx):
        r = f"{ts.year} {ts.month:02d} {ts.day:02d} {ts.hour:02d} {int(v[i]):9d} {int(n[i]):9d}"
        rows.append(r + (f" {p[i]:10.3f}" if with_pressure else ""))
    head = ("GMDN synthetic test file\nCount rates are in units of counts per hour.\n"
            "A -999999 in any data field denotes a data gap.\n"
            + "year month day hour V N" + (" Pres." if with_pressure else "") + "\n"
            + "*" * 42 + "\n")
    return head + "\n".join(rows) + "\n"


def test_parse_gmdn_reads_header_gaps_and_pressure():
    rng = np.random.default_rng(0)
    f = gmdn.parse_gmdn(gmdn_text(2023, rng))
    assert list(f.columns) == ["V", "N", "pressure_hpa"] and len(f) == 8760
    assert str(f.index[0]) == "2023-01-01 00:00:00+00:00" and f.index.is_monotonic_increasing
    assert f["V"].isna().sum() == 30 and f["N"].isna().sum() == 0      # -999999 is a gap, not a count
    assert 980 < f["pressure_hpa"].mean() < 1020
    assert "pressure_hpa" not in gmdn.parse_gmdn(gmdn_text(2023, rng, with_pressure=False))
    with pytest.raises(ValueError, match="column line"):
        gmdn.parse_gmdn("no header here\n1 2 3\n")
    # column line below the asterisks is read as well
    txt = gmdn_text(2023, rng).splitlines()
    i = next(k for k, ln in enumerate(txt) if ln.startswith("year"))
    txt[i], txt[i + 1] = txt[i + 1], txt[i]
    assert len(gmdn.parse_gmdn("\n".join(txt) + "\n")) == 8760


def test_index_links_are_read_from_the_page_not_built():
    html = ('<a href="GMDN/Uncorrect/Nagoya/Nagoya2024_NC_v3.txt">2024</a>'
            '<a href="GMDN/Uncorrect/Nagoya/Nagoya2025_NC_v2.txt">2025</a>'
            '<a href="GMDN/Uncorrect/Kuwait/Kuwait2024_NC_v2.txt">k</a>'
            '<a href="GMDN/Uncorrect/SaoMartinho/Sao2010_NC_v3.txt">s</a>')
    idx = gmdn.parse_index(html, "Nagoya")
    assert idx == {2024: gmdn.ARCHIVE + "GMDN/Uncorrect/Nagoya/Nagoya2024_NC_v3.txt",
                   2025: gmdn.ARCHIVE + "GMDN/Uncorrect/Nagoya/Nagoya2025_NC_v2.txt"}
    assert list(gmdn.parse_index(html, "SaoMartinho")) == [2010]
    assert gmdn.parse_index(html, "Hobart") == {}


def test_fit_recovers_the_injected_nuisances_with_a_level_gap_between_files():
    rng = np.random.default_rng(1)
    frames = [gmdn.parse_gmdn(gmdn_text(2023, rng, drop_day=200)),
              gmdn.parse_gmdn(gmdn_text(2024, rng, level=2.9e6 * 1.03))]     # 3 % level gap
    fit = gmdn.fit_nuisance(frames, "V")
    assert fit["barometric_coeff_pct_per_hpa"] == pytest.approx(100 * BETA, abs=0.004)
    assert fit["barometric_coeff_se_pct_per_hpa"] < 0.002
    assert fit["seasonal_amp_pct"] == pytest.approx(100 * SEASON, rel=0.1)
    assert fit["diurnal_amp_pct"] == pytest.approx(100 * DIURNAL, rel=0.15)
    assert fit["pressure_semidiurnal_amp_hpa"] == pytest.approx(1.1, rel=0.1)
    assert fit["poisson_sd_pct_hourly"] == pytest.approx(100 / math.sqrt(2.94e6), rel=0.02)
    assert fit["residual_sd_pct_hourly"] < 3 * fit["poisson_sd_pct_hourly"] + 0.15
    assert fit["forbush_per_year"] == pytest.approx(0.5, abs=0.01)          # the one injected drop
    assert fit["n_hours"] == 8760 + 8784 - 60
    with pytest.raises(ValueError, match="pressure_hpa"):
        gmdn.fit_nuisance([gmdn.parse_gmdn(gmdn_text(2023, rng, with_pressure=False))])


def test_block_is_written_alone_and_into_a_campaign_yaml(tmp_path):
    rng = np.random.default_rng(2)
    fit = gmdn.fit_nuisance([gmdn.parse_gmdn(gmdn_text(2023, rng))])
    block = gmdn.nuisance_block(fit, "Nagoya", [2023], "uncorrected")
    gmdn.write_block(block, tmp_path / "n.yaml")
    n = yaml.safe_load((tmp_path / "n.yaml").read_text())["nuisance"]
    assert n["citation"] == gmdn.CITATION and "Nagoya" in n["source"]
    assert n["barometric_coeff_pct_per_hpa"] == pytest.approx(100 * BETA, abs=0.006)
    assert set(n) >= {"pressure", "rate", "forbush", "model"}
    camp = tmp_path / "c.yaml"
    camp.write_text("# my campaign\ncampaign:\n  name: x   # keep this comment\nengine: geant4\n")
    gmdn.write_block(block, camp, into_campaign=True)
    first = camp.read_text()
    assert first.startswith("# my campaign\ncampaign:\n  name: x   # keep this comment\n")
    block["nuisance"]["barometric_coeff_pct_per_hpa"] = -0.2
    gmdn.write_block(block, camp, into_campaign=True)               # replaced, not duplicated
    text = camp.read_text()
    assert text.count("nuisance:") == 1 and yaml.safe_load(text)["nuisance"]["barometric_coeff_pct_per_hpa"] == -0.2
    assert yaml.safe_load(text)["engine"] == "geant4"
    other = tmp_path / "o.yaml"
    other.write_text("nuisance:\n  x: 1\n")
    with pytest.raises(ValueError, match="unmarked"):
        gmdn.write_block(block, other, into_campaign=True)


def test_fetch_script_fits_local_files_without_the_network(tmp_path, capsys, monkeypatch):
    fetch = _script("fetch_gmdn")
    rng = np.random.default_rng(3)
    d = tmp_path / "gmdn" / "uncorrected" / "Nagoya"
    d.mkdir(parents=True)
    (d / "Nagoya2023_NC_v3.txt").write_text(gmdn_text(2023, rng))
    (d / "Nagoya2024_NC_v2.txt").write_text(gmdn_text(2024, rng, with_pressure=False))
    c = tmp_path / "gmdn" / "corrected" / "Nagoya"
    c.mkdir(parents=True)
    (c / "Nagoya2024_CP_v2.txt").write_text(gmdn_text(2024, np.random.default_rng(3)))
    monkeypatch.setattr(fetch, "_get", lambda *a, **k: pytest.fail("network used with --no-fetch"))
    rc = fetch.main(["--no-fetch", "--station", "Nagoya", "--years", "2023", "2024", "2025",
                     "--out", str(tmp_path / "gmdn"), "--block", str(tmp_path / "b.yaml")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "pressure taken from the corrected file" in out and "%/hPa" in out
    n = yaml.safe_load((tmp_path / "b.yaml").read_text())["nuisance"]
    assert "2023-2024" in n["source"]
    assert json.loads((tmp_path / "gmdn" / "nuisance_fit_Nagoya.json").read_text())["channel"] == "V"


# ----------------------------------------------------------------------------- exposure class

def test_exposure_class_from_chloride_parameters():
    assert dk.exposure_class({"Cs_pct": 0.6}) == "XD1"
    assert dk.exposure_class({"Cs_pct": 1.0}) == "XD2"
    assert dk.exposure_class({"Cs_pct": 1.49}) == "XD2"
    assert dk.exposure_class({"Cs_pct": 1.5}) == "XD3"
    assert dk.exposure_class({"Cs_pct": 1.7}, source="marine") == "XS3"
    assert dk.exposure_class({"D_m2_s": 1e-12}) == "no_chloride"
    assert dk.exposure_class({}) == dk.exposure_class(None) == "no_chloride"
    with pytest.raises(ValueError):
        dk.exposure_class({"Cs_pct": 1.0}, source="lake")


def test_every_trajectory_record_carries_its_exposure_class():
    for kind, want in (("corrosion", {"XD2", "XD3"}), ("delamination", {"XD2", "XD3"}),
                       ("crack", {"no_chloride"}), ("moisture", {"no_chloride"}),
                       ("honeycomb_static", {"no_chloride"}), ("healthy", {"no_chloride"})):
        info = {}
        generate_trajectory(kind, 11, T=3, kinetics_out=info)
        assert info["exposure_class"] in want
        assert info["exposure_class"] == dk.exposure_class(info["kinetics"])


def test_exposure_class_reaches_manifest_and_h5(tmp_path):
    import h5py

    from vega4d.fastsim.cli import main as simulate
    from vega4d.scenes.cli import main as genscenes

    cfg = {"schema_version": "0.1.0",
           "campaign": {"name": "e", "seed": 3, "n_trajectories": 2, "steps_per_trajectory": 2,
                        "t_span_days": 3650, "degradation_kinds": ["corrosion", "healthy"]},
           "windows": {"per_step": 1, "muons_per_window": 1500}}
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(cfg))
    assert genscenes(["--config", str(tmp_path / "c.yaml"), "--out", str(tmp_path / "s")]) == 0
    man = json.loads((tmp_path / "s" / "campaign_manifest.json").read_text())
    got = {t["degradation_kind"]: t["exposure_class"] for t in man["trajectories"]}
    assert got["healthy"] == "no_chloride" and got["corrosion"] in ("XD2", "XD3")
    assert simulate(["--scenes", str(tmp_path / "s"), "--out", str(tmp_path / "r"),
                     "--config", str(tmp_path / "c.yaml"), "--features-only", "--keep-hits", "0"]) == 0
    with h5py.File(tmp_path / "r" / "datasets" / "run" / "traj_0001.h5") as h:
        assert h.attrs["exposure_class"] == got["corrosion"]


# ----------------------------------------------------------------------------- counter

T0 = datetime(2027, 1, 1, tzinfo=timezone.utc)


def test_accumulator_makes_clock_aligned_rows_with_live_time_and_resets():
    acc = C.IntervalAccumulator(interval_s=60.0, note="baseline")
    rows = []
    na = nb = nc = 0
    for s in range(0, 185, 5):                                  # a reading every 5 s for 3 min
        na, nb, nc = na + 50, nb + 40, nc + 2
        if s == 100:
            na, nb, nc = 50, 40, 2                              # device reset
        rows += acc.feed(f"C {na} {nb} {nc}", T0 + timedelta(seconds=s))
        rows += acc.feed(f"S {1000 + s / 100:.2f} 21.5 40", T0 + timedelta(seconds=s))
    rows += acc.feed("garbage line", T0 + timedelta(seconds=184))
    assert [r["t_start_utc"] for r in rows] == ["2027-01-01T00:00:00Z", "2027-01-01T00:01:00Z",
                                                "2027-01-01T00:02:00Z"]
    assert rows[0]["live_s"] == 55.0 and rows[0]["n_coinc"] == 22          # first reading only sets the origin
    assert rows[1]["live_s"] == 60.0 and rows[1]["n_coinc"] == 24 and rows[1]["n_a"] == 600
    assert rows[1]["note"] == "baseline" and rows[0]["temperature_c"] == 21.5
    assert rows[0]["pressure_hpa"] == pytest.approx(1000.275, abs=1e-3)
    assert acc.garbage == 1 and acc.resets == 1
    last = acc.flush(T0 + timedelta(seconds=184))
    assert last["t_start_utc"] == "2027-01-01T00:03:00Z" and last["live_s"] == 5.0
    assert sum(r["live_s"] for r in rows) + last["live_s"] == 180.0     # every second counted once


def make_log(tmp_path, rng, hours=24 * 20, rate=400.0, beta=-0.0015, gamma=0.0,
             change_hour=None, drop=0.0, name="log.csv"):
    path = tmp_path / name
    for h in range(hours):
        p = 1005 + 8 * math.sin(2 * math.pi * h / (24 * 6)) + 1.2 * math.sin(2 * math.pi * h / 12)
        temp = 20 + 4 * math.sin(2 * math.pi * h / 24)
        mu = rate * math.exp(beta * (p - 1005) + gamma * (temp - 20))
        if change_hour is not None and h >= change_hour:
            mu *= 1 - drop
        live = 3600.0 if h % 50 else 1800.0                     # some half intervals
        C.append_row(path, {
            "t_start_utc": (T0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "t_end_utc": (T0 + timedelta(hours=h + 1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "live_s": live, "n_a": int(rng.poisson(40 * mu)), "n_b": int(rng.poisson(40 * mu)),
            "n_coinc": int(rng.poisson(mu * live / 3600.0)), "pressure_hpa": round(p, 3),
            "temperature_c": round(temp, 3), "humidity_pct": 40.0,
            "note": "plate on" if change_hour is not None and h >= change_hour else ""})
    return path


def test_log_round_trip_and_rate_model_recovers_the_barometric_coefficient(tmp_path):
    rng = np.random.default_rng(5)
    path = make_log(tmp_path, rng, hours=24 * 40, beta=-0.0020, gamma=0.001)
    assert path.read_text().splitlines()[0] == ",".join(C.COLUMNS)
    df = C.load_log(path)
    assert len(df) == 960 and df.index.is_monotonic_increasing and df.index.tz is not None
    m = C.fit_rate_model(df)
    assert m.use_pressure and m.use_temperature
    assert m.rate_per_hour == pytest.approx(400.0, rel=0.01)
    assert m.barometric_pct_per_hpa == pytest.approx(-0.20, abs=3 * 100 * m.se("beta"))
    assert 100 * m.se("beta") < 0.04
    assert m.gamma_per_c == pytest.approx(0.001, abs=3 * m.se("gamma"))
    assert 0.85 < m.deviance_per_dof < 1.15                      # Poisson
    assert np.sum(C.predict(m, df)) == pytest.approx(df["n_coinc"].sum(), rel=1e-6)
    # no pressure variation: the coefficient is left out, not fitted to noise
    flat = df.assign(pressure_hpa=1000.0, temperature_c=np.nan)
    m2 = C.fit_rate_model(flat)
    assert not m2.use_pressure and not m2.use_temperature and m2.beta_per_hpa == 0.0
    assert C.accidental_rate_per_s(1e6, 1e6, 1e4, 50e-9) == pytest.approx(2 * 50e-9 * 100 * 100)


def test_drop_is_detected_after_the_change_and_not_before(tmp_path):
    rng = np.random.default_rng(6)
    path = make_log(tmp_path, rng, hours=24 * 20, change_hour=24 * 12, drop=0.10)
    df = C.load_log(path)
    t_burn = pd.Timestamp(T0 + timedelta(days=10))
    t_change = pd.Timestamp(T0 + timedelta(days=12))
    m = C.fit_rate_model(df[df["t_end_utc"] <= t_burn])
    d = C.detect_drop(df[df.index >= t_burn], m, 0.10, 0.05, t_change)
    assert d.alarm and d.t_alarm > t_change and 0 < d.delay_hours < 72
    assert d.observed_drop == pytest.approx(0.10, abs=4 * d.observed_drop_se + 0.01)
    assert d.threshold == 20.0 and np.all(d.process >= 0)
    with pytest.raises(ValueError):
        C.detect_drop(df, m, 1.5)


def test_false_alarm_rate_of_the_drop_test_is_below_alpha(tmp_path):
    rng = np.random.default_rng(7)
    alarms = 0
    reps = 120
    for r in range(reps):
        df = C.load_log(make_log(tmp_path, rng, hours=24 * 30, name=f"null{r}.csv"))
        t_burn = pd.Timestamp(T0 + timedelta(days=15))
        m = C.fit_rate_model(df[df["t_end_utc"] <= t_burn])
        alarms += C.detect_drop(df[df.index >= t_burn], m, 0.10, 0.05).alarm
    assert alarms / reps <= 0.05 + 2 * math.sqrt(0.05 * 0.95 / reps)


def test_analysis_script_end_to_end(tmp_path, capsys):
    an = _script("paddle_analyze")
    rng = np.random.default_rng(8)
    path = make_log(tmp_path, rng, hours=24 * 20, change_hour=24 * 12, drop=0.10)
    rc = an.main([str(path), "--burn-in-until", "2027-01-11T00:00Z", "--change-at", "2027-01-13T00:00Z",
                  "--expected-drop", "0.10", "--tau-ns", "50", "--json", str(tmp_path / "r.json")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "ALARM" in out and "%/hPa" in out and "observed drop" in out
    r = json.loads((tmp_path / "r.json").read_text())
    assert r["monitoring"]["alarm"] and r["burn_in"]["accidental_fraction"] > 0
    assert r["burn_in"]["barometric_pct_per_hpa"] == pytest.approx(-0.15, abs=0.08)


def test_logger_script_simulated_run_writes_a_valid_log(tmp_path):
    lg = _script("paddle_logger")
    rc = lg.main(["--simulate", "36000", "--out", str(tmp_path / "log"), "--interval", "2",
                  "--duration", "7", "--note", "test"])
    assert rc == 0
    files = sorted((tmp_path / "log").glob("paddle_*.csv"))
    assert files
    df = C.load_log(files)
    assert len(df) >= 2 and (df["live_s"] <= 3.0).all() and (df["note"] == "test").all()
    assert df["n_coinc"].sum() > 10 and df["pressure_hpa"].iloc[:-1].notna().all()


# ----------------------------------------------------------------------------- drift and temperature

from vega4d.nuisance import temperature as T  # noqa: E402


def test_ar1_plus_white_recovers_drift_and_white_parts():
    rng = np.random.default_rng(5)
    n, phi, sd = 40000, 0.87, 0.008
    x = np.empty(n)
    x[0] = rng.normal(0, sd)
    e = rng.normal(0, sd * math.sqrt(1 - phi * phi), n)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + e[i]
    pure = gmdn.ar1_plus_white(x)
    assert pure["phi"] == pytest.approx(phi, abs=0.01) and pure["sd"] == pytest.approx(sd, rel=0.05)
    assert pure["innovation_sd"] == pytest.approx(sd * math.sqrt(1 - phi * phi), rel=0.05)
    assert pure["correlation_time"] == pytest.approx(-1 / math.log(phi), rel=0.1)
    assert pure["acf"][5] == pytest.approx(phi ** 5, abs=0.03)
    y = x + rng.normal(0, 0.004, n)
    y[rng.random(n) < 0.05] = np.nan                                  # gaps are skipped pairwise
    mixed = gmdn.ar1_plus_white(y)
    assert mixed["phi"] < phi - 0.1                                   # plain lag-one is diluted
    assert mixed["split_defined"] and mixed["split_phi"] == pytest.approx(phi, abs=0.02)
    assert mixed["split_drift_sd"] == pytest.approx(sd, rel=0.07)
    assert mixed["split_white_sd"] == pytest.approx(0.004, rel=0.1)
    white = gmdn.ar1_plus_white(rng.normal(0, 1, 5000))
    assert not white["split_defined"] or white["split_drift_sd"] < 0.3


def opendap_text(times_h, levels, lats, lons, air):
    out = ["Dataset {", "    Grid { } air;", "} x.nc;", "-" * 45,
           f"air.air[{len(times_h)}][{len(levels)}][{len(lats)}][{len(lons)}]"]
    for t in range(len(times_h)):
        for k in range(len(levels)):
            for i in range(len(lats)):
                out.append(f"[{t}][{k}][{i}], " + ", ".join(f"{v:.3f}" for v in air[t, k, i]))
    out.append("")
    for name, v in (("time", times_h), ("level", levels), ("lat", lats), ("lon", lons)):
        out += [f"air.{name}[{len(v)}]", ", ".join(str(float(q)) for q in v), ""]
    return "\n".join(out)


def test_opendap_parser_weights_and_interpolation():
    levels = np.array([1000.0, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100, 70, 50, 30, 20, 10])
    w = T.mass_weights(levels)
    assert w.sum() == pytest.approx(1.0) and (w > 0).all()
    assert w[0] == pytest.approx(0.0375) and w[-1] == pytest.approx(0.015)
    w950 = T.mass_weights(levels, 950.0)                              # 1000 hPa is below ground
    assert w950[0] == 0.0 and w950.sum() == pytest.approx(1.0)
    assert T.effective_temperature(levels, np.full((3, 17), 250.0)) == pytest.approx([250.0] * 3)
    assert T.grid_indices(35.15, 136.97) == (21, 22, 54, 55)
    url = T.year_url(2024, 35.15, 136.97)
    assert "air.2024.nc.ascii" in url and "%5B0:1463%5D" in url and "%5B21:22%5D%5B54:55%5D" in url
    t0 = (pd.Timestamp("2023-01-01", tz="UTC") - pd.Timestamp("1800-01-01", tz="UTC")).total_seconds() / 3600
    times = t0 + 6.0 * np.arange(4)
    lats, lons = np.array([37.5, 35.0]), np.array([135.0, 137.5])
    air = np.empty((4, 17, 2, 2))
    for t in range(4):
        for i in range(2):
            for j in range(2):
                air[t, :, i, j] = 220.0 + 0.03 * levels + t + 2.0 * i + 4.0 * j
    g = T.parse_opendap_ascii(opendap_text(times, levels, lats, lons, air))
    assert g["air"].shape == (4, 17, 2, 2) and g["time"][1] == pd.Timestamp("2023-01-01 06:00", tz="UTC")
    prof = T.bilinear(g, 36.25, 136.25)                               # centre of the cell
    assert prof[0] == pytest.approx(220.0 + 0.03 * levels + 1.0 + 2.0, abs=1e-3)
    s = T.teff_series([g], 36.25, 136.25)
    assert s.iloc[1] - s.iloc[0] == pytest.approx(1.0, abs=1e-3)
    hours = pd.date_range("2023-01-01", periods=30, freq="h", tz="UTC")
    h = T.to_hourly(s, hours)
    assert h.iloc[3] == pytest.approx(s.iloc[0] + 0.5, abs=1e-3)      # linear between profiles
    assert h.iloc[19:].isna().all() and h.iloc[:19].notna().all()     # nothing beyond the last profile
    with pytest.raises(ValueError, match="not an OPeNDAP"):
        T.parse_opendap_ascii("<html>error</html>")
    with pytest.raises(ValueError, match="incomplete"):
        T.parse_opendap_ascii(opendap_text(times, levels, lats, lons, air).replace("[3][16][1], ", "[3][16][9], "))


def test_fit_with_temperature_recovers_both_coefficients_and_block_carries_drift(tmp_path):
    rng = np.random.default_rng(9)
    idx = pd.date_range("2023-01-01", "2024-12-31 23:00", freq="h", tz="UTC")
    t = (idx - pd.Timestamp("2000-01-01", tz="UTC")).total_seconds().to_numpy() / 3600.0
    nd = len(idx) // 24
    wx = np.zeros(nd)                                                 # weather: pressure and temperature
    wt = np.zeros(nd)
    for i in range(1, nd):
        wx[i] = 0.8 * wx[i - 1] + rng.normal(0, 3.0)
        wt[i] = 0.9 * wt[i - 1] + rng.normal(0, 0.8)
    p = 1005 + np.repeat(wx, 24) + 1.0 * np.sin(2 * np.pi * t / 12)
    teff = 254 - 7.0 * np.cos(2 * np.pi * t / (24 * 365.2422)) + np.repeat(wt, 24)
    drift = np.zeros(nd)
    for i in range(1, nd):
        drift[i] = 0.87 * drift[i - 1] + rng.normal(0, 0.008 * math.sqrt(1 - 0.87 ** 2))
    alpha, beta = -0.0026, -0.0015
    lnr = math.log(2.9e6) + beta * (p - 1005) + alpha * (teff - 254) + np.repeat(drift, 24)
    f = pd.DataFrame({"V": rng.poisson(np.exp(lnr)).astype(float), "pressure_hpa": p}, index=idx)
    temp = pd.Series(teff, index=idx)
    fit = gmdn.fit_nuisance([f], "V", temperature=temp)
    # the drift makes the plain errors too small; the clustered ones cover the truth
    se_t, se_p = fit["temperature_coeff_se_robust_pct_per_k"], fit["barometric_coeff_se_robust_pct_per_hpa"]
    assert se_t > 3 * fit["temperature_coeff_se_pct_per_k"] and se_t < 0.05
    assert abs(fit["temperature_coeff_pct_per_k"] - 100 * alpha) < 3 * se_t
    assert abs(fit["barometric_coeff_pct_per_hpa"] - 100 * beta) < 3 * se_p + 0.002
    assert fit["drift_phi_daily"] == pytest.approx(0.87, abs=0.05)
    assert fit["drift_sd_pct"] == pytest.approx(0.8, rel=0.25)
    no_t = gmdn.fit_nuisance([f], "V")
    assert no_t["residual_sd_pct_daily"] > fit["residual_sd_pct_daily"]      # weather part of T left in
    assert "temperature_coeff_pct_per_k" not in no_t
    only_t = gmdn.fit_nuisance([f], "V", temperature=temp, annual=False)
    assert abs(only_t["temperature_coeff_pct_per_k"] - 100 * alpha) < 3 * only_t["temperature_coeff_se_robust_pct_per_k"]
    assert math.isnan(only_t["seasonal_amp_pct"])
    part = gmdn.fit_nuisance([f], "V", temperature=temp.iloc[: len(temp) // 2])
    assert part["n_hours"] == len(temp) // 2                          # hours without T_eff are left out
    block = gmdn.nuisance_block(fit, "Nagoya", [2023, 2024], "uncorrected", temperature_source="test")
    gmdn.write_block(block, tmp_path / "n.yaml")
    n = yaml.safe_load((tmp_path / "n.yaml").read_text())["nuisance"]
    assert "alpha (T_eff - T0)" in n["model"] and n["temperature"]["coeff_pct_per_k"] < 0
    assert set(n["drift"]) >= {"phi_daily", "stationary_sd_pct", "stationary_var_pct2",
                               "innovation_sd_pct", "correlation_time_days", "acf_daily", "split"}
    assert n["drift"]["stationary_var_pct2"] == pytest.approx(n["drift"]["stationary_sd_pct"] ** 2, rel=1e-3)
    assert n["seasonal"]["period_days"] == 365.2422
    plain = gmdn.nuisance_block(no_t, "Nagoya", [2023, 2024], "uncorrected")["nuisance"]
    assert "temperature" not in plain and "alpha" not in plain["model"] and "drift" in plain
