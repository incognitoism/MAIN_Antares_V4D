#!/usr/bin/env python3
"""Tabletop pre-registration: coincidence rate of two scintillator paddles under
a concrete slab, and the fractional rate change when a steel plate is added.

    python3 scripts/tabletop_predict.py                  # both paddle sizes, plates 0/2/10 cm
    python3 scripts/tabletop_predict.py --json out.json  # machine-readable
    python3 scripts/tabletop_predict.py --mc 2000000     # independent Monte-Carlo check

Geometry (top to bottom): steel plate (0, 2, 10 cm) | concrete slab (25 cm) |
top paddle | air gap | bottom paddle. Paddles are coaxial squares (5 x 5 cm
default, 20 x 20 cm alternative), 1 cm thick, mid-planes 12 cm apart. Slab and
plate are taken as laterally infinite (they must overhang the paddles by at
least (stack height) x tan(theta_max); the script prints that number).

Model
-----
rate = eff^2 * Int dOmega cos(theta) A(theta, phi) Int_{E_min(theta)}^{E_max} Phi(E, theta) dE

* Phi: the Gaisser spectrum with the Guan et al. 2015 low-energy modification
  (vega4d.physics.flux.flux_gaisser_guan, the contract section 5 generator),
  inside the generator window E_total in [0.2, 500] GeV, zenith <= 70 deg.
* A(theta, phi) = (a - d tan(theta)|cos(phi)|)+ (a - d tan(theta)|sin(phi)|)+ : the
  area of the top paddle whose straight-line projection lands on the bottom one.
* E_min(theta): the muon must have CSDA range >= the overburden along its path
  (steel, then concrete, then the top paddle, each thickness / cos(theta)).
  Ranges are integrated here from the Bethe equation with the Sternheimer
  density correction, using the PDG/Groom-Mokhov-Striganov (2001) constants
  for iron, shielding concrete and polyvinyltoluene. Radiative losses are
  omitted (< 0.5 % of dE/dx below 5 GeV, and every threshold is below 0.6 GeV).

Not in the model (see docs/TABLETOP_PREDICTION.md): multiple scattering and
range straggling (checked by sim/tabletop/), the soft component (e+-, gamma),
which real paddles also count and a steel plate absorbs, accidental
coincidences, altitude/latitude/solar modulation of the low-energy flux.

Uncertainties propagated
------------------------
* spectrum normalisation +-10 %: scales every rate; CANCELS in the fractional change.
* range tables +-5 % (default): every range scaled by (1 -+ u).
* low-energy spectral shape +-20 % (default; NOT asked for in the brief, added
  because it is the term that does not cancel): the flux is tilted by
  (1 +- s (1 - E/1 GeV)) below 1 GeV total energy.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from vega4d.physics import flux  # noqa: E402

M_MU = 105.6583755      # MeV
M_E = 0.51099895        # MeV
K_BETHE = 0.307075      # MeV cm^2 / mol

E_WINDOW_GEV = (0.2, 500.0)   # generator window, total energy (contract section 5)
ZEN_MAX_DEG = 70.0
Z_ALPHA_05 = 1.6448536269514722   # one-sided alpha = 0.05
Z_BETA_20 = 0.8416212335729143    # power 0.80


@dataclass(frozen=True)
class Medium:
    """Bethe/Sternheimer constants (Groom, Mokhov & Striganov 2001; PDG tables)."""
    name: str
    z_over_a: float
    density: float      # g/cm^3
    i_ev: float
    a: float
    k: float
    x0: float
    x1: float
    cbar: float
    delta0: float = 0.0


IRON = Medium("iron (steel plate)", 0.46557, 7.874, 286.0, 0.14680, 2.9632, -0.0012, 3.1531, 4.2911, 0.12)
CONCRETE = Medium("shielding concrete", 0.50274, 2.300, 135.2, 0.07515, 3.5467, 0.1301, 3.0466, 3.9464)
PVT = Medium("polyvinyltoluene", 0.54141, 1.032, 64.7, 0.16101, 3.2393, 0.1464, 2.4855, 3.1997)


def dedx(medium: Medium, t_mev):
    """Mean electronic stopping power of a muon, MeV cm^2/g, kinetic energy in MeV."""
    t = np.asarray(t_mev, dtype=float)
    gamma = 1.0 + t / M_MU
    bg2 = gamma**2 - 1.0
    beta2 = bg2 / gamma**2
    tmax = 2.0 * M_E * bg2 / (1.0 + 2.0 * gamma * M_E / M_MU + (M_E / M_MU) ** 2)
    x = 0.5 * np.log10(bg2)
    delta = np.where(
        x >= medium.x1, 2.0 * math.log(10.0) * x - medium.cbar,
        np.where(x >= medium.x0,
                 2.0 * math.log(10.0) * x - medium.cbar + medium.a * np.clip(medium.x1 - x, 0, None) ** medium.k,
                 medium.delta0 * 10.0 ** (2.0 * (x - medium.x0))))
    i_mev = medium.i_ev * 1e-6
    arg = 2.0 * M_E * bg2 * tmax / i_mev**2
    return K_BETHE * medium.z_over_a / beta2 * (0.5 * np.log(arg) - beta2 - 0.5 * delta)


class RangeTable:
    """CSDA range R(T) [g/cm^2] and its inverse, from the Bethe stopping power."""

    def __init__(self, medium: Medium, scale: float = 1.0):
        self.medium = medium
        self.t = np.logspace(math.log10(0.5), 5.0, 6000)          # 0.5 MeV .. 100 GeV kinetic
        inv = 1.0 / dedx(medium, self.t)
        r = np.concatenate([[0.0], np.cumsum(0.5 * (inv[1:] + inv[:-1]) * np.diff(self.t))])
        # range below 0.5 MeV: ~T / (2 S) for S ~ 1/T^0.8; a few mg/cm^2, kept for completeness
        self.r = (r + 0.5 * self.t[0] * inv[0]) * scale

    def range(self, t_mev):
        return np.interp(t_mev, self.t, self.r)

    def energy(self, r_gcm2):
        return np.interp(r_gcm2, self.r, self.t)


@dataclass(frozen=True)
class Setup:
    paddle_cm: float = 5.0
    separation_cm: float = 12.0
    concrete_cm: float = 25.0
    steel_cm: float = 0.0
    paddle_thick_cm: float = 1.0
    efficiency: float = 1.0          # per paddle

    @property
    def theta_max(self) -> float:
        geo = math.atan(self.paddle_cm * math.sqrt(2.0) / self.separation_cm)
        return min(geo, math.radians(ZEN_MAX_DEG))


def e_min_total_gev(setup: Setup, cos_theta, range_scale: float = 1.0):
    """Minimum TOTAL energy [GeV] at the top of the stack to reach the bottom paddle."""
    c = np.asarray(cos_theta, dtype=float)
    t = np.zeros_like(c)
    for medium, thick in ((PVT, setup.paddle_thick_cm), (CONCRETE, setup.concrete_cm),
                          (IRON, setup.steel_cm)):          # bottom-up
        if thick <= 0:
            continue
        table = RangeTable(medium, range_scale)
        t = table.energy(table.range(t) + thick * medium.density / c)
    return (t + M_MU) / 1000.0


def overlap_area_cm2(a_cm: float, dx_cm, dy_cm):
    """Area of the top paddle whose image, shifted by (dx, dy), lies on the bottom paddle."""
    return np.clip(a_cm - np.abs(dx_cm), 0, None) * np.clip(a_cm - np.abs(dy_cm), 0, None)


def _tilt(e_gev, shape: float):
    return 1.0 + shape * np.clip(1.0 - e_gev / 1.0, 0.0, None)


def rate_per_hour(setup: Setup, range_scale: float = 1.0, shape: float = 0.0,
                  n_theta: int = 1500, n_phi: int = 720, n_e: int = 6000) -> dict:
    """Coincidence rate [1/h] by quadrature, plus the pieces a reader may want."""
    th = np.linspace(0.0, setup.theta_max, n_theta)
    c = np.cos(th)
    phi = np.linspace(0.0, 2.0 * math.pi, n_phi, endpoint=False)
    shift = setup.separation_cm * np.tan(th)[:, None]
    acc = overlap_area_cm2(setup.paddle_cm, shift * np.cos(phi)[None, :], shift * np.sin(phi)[None, :])
    a_theta = acc.sum(axis=1) * (2.0 * math.pi / n_phi)                       # cm^2 rad

    e = np.logspace(math.log10(E_WINDOW_GEV[0]), math.log10(E_WINDOW_GEV[1]), n_e)
    phi_e = flux.flux_gaisser_guan(e[None, :], c[:, None]) * _tilt(e, shape)[None, :]
    seg = 0.5 * (phi_e[:, 1:] + phi_e[:, :-1]) * np.diff(e)[None, :]
    above = np.concatenate([np.cumsum(seg[:, ::-1], axis=1)[:, ::-1], np.zeros((n_theta, 1))], axis=1)
    emin = np.clip(e_min_total_gev(setup, c, range_scale), E_WINDOW_GEV[0], E_WINDOW_GEV[1])
    integral = np.array([np.interp(math.log(emin[i]), np.log(e), above[i]) for i in range(n_theta)])

    integrand = np.sin(th) * c * a_theta * integral
    rate_s = float(np.sum(0.5 * (integrand[1:] + integrand[:-1]) * np.diff(th)))
    return {
        "rate_per_hour": rate_s * 3600.0 * setup.efficiency**2,
        "e_min_vertical_gev": float(emin[0]),
        "t_min_vertical_mev": float(emin[0] * 1000.0 - M_MU),
        "theta_max_deg": math.degrees(setup.theta_max),
    }


def window_flux_per_cm2_s(n_theta: int = 2000, n_e: int = 6000) -> float:
    """J = Int dOmega cos(theta) Int Phi dE over the generator window [cm^-2 s^-1]:
    muons per second through 1 cm^2 of horizontal area (normalises sim/tabletop)."""
    th = np.linspace(0.0, math.radians(ZEN_MAX_DEG), n_theta)
    e = np.logspace(math.log10(E_WINDOW_GEV[0]), math.log10(E_WINDOW_GEV[1]), n_e)
    phi_e = flux.flux_gaisser_guan(e[None, :], np.cos(th)[:, None])
    i_e = np.sum(0.5 * (phi_e[:, 1:] + phi_e[:, :-1]) * np.diff(e)[None, :], axis=1)
    g = 2.0 * math.pi * np.sin(th) * np.cos(th) * i_e
    return float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(th)))


def detection_hours(r0: float, r1: float, z: float) -> float:
    """Hours PER CONFIGURATION (equal time with and without the plate) for the
    difference of two Poisson counts to reach z standard deviations."""
    if r0 <= r1:
        return math.inf
    return z**2 * (r0 + r1) / (r0 - r1) ** 2


def monte_carlo(setup: Setup, n: int, seed: int = 20261215) -> tuple[float, float]:
    """Independent check of the quadrature: sample (E, theta) with the generator's
    own sampler, straight lines, same CSDA threshold. Returns (rate/h, 1-sigma)."""
    rng = np.random.default_rng(seed)
    e, th = flux.sample_energy_zenith(rng, n, E_WINDOW_GEV, ZEN_MAX_DEG)
    ph = rng.random(n) * 2.0 * math.pi
    shift = setup.separation_cm * np.tan(th)
    w = overlap_area_cm2(setup.paddle_cm, shift * np.cos(ph), shift * np.sin(ph))
    w = w * (e >= e_min_total_gev(setup, np.cos(th)))
    j = window_flux_per_cm2_s() * 3600.0 * setup.efficiency**2
    return float(j * w.mean()), float(j * w.std(ddof=1) / math.sqrt(n))


def geant4_rates(paths, efficiency: float = 1.0) -> dict:
    """Rates from sim/tabletop result files: {(paddle_cm, steel_cm): (rate/h, 1-sigma)}.

    rate = J * <w>, J = window_flux_per_cm2_s() (see sim/tabletop/tabletop.cc).
    The 1-sigma is the Monte-Carlo error of that run alone.
    """
    j = window_flux_per_cm2_s() * 3600.0 * efficiency**2
    out = {}
    for path in paths:
        d = json.loads(Path(path).read_text())
        n = d["n_primaries"]
        for q in d["paddles"]:
            mean = q["sum_w_cm2"] / n
            var = max(q["sum_w2_cm4"] / n - mean * mean, 0.0)
            out[(float(q["paddle_cm"]), float(d["steel_cm"]))] = (j * mean, j * math.sqrt(var / n))
    return out


def predict(paddle_cm: float, plates_cm, separation_cm: float, concrete_cm: float,
            paddle_thick_cm: float, efficiency: float, norm_unc: float, range_unc: float,
            shape_unc: float) -> dict:
    def run(steel, **kw):
        return rate_per_hour(Setup(paddle_cm, separation_cm, concrete_cm, steel,
                                   paddle_thick_cm, efficiency), **kw)

    base = {k: run(0.0, **kw)["rate_per_hour"] for k, kw in _VARIANTS(range_unc, shape_unc).items()}
    rows = []
    for steel in plates_cm:
        res = run(steel)
        r = res["rate_per_hour"]
        row = {"steel_cm": steel, **res, "rate_norm_unc_per_hour": r * norm_unc}
        if steel > 0:
            frac = {k: 1.0 - run(steel, **kw)["rate_per_hour"] / base[k]
                    for k, kw in _VARIANTS(range_unc, shape_unc).items()}
            d_range = 0.5 * abs(frac["range_hi"] - frac["range_lo"])
            d_shape = 0.5 * abs(frac["shape_hi"] - frac["shape_lo"])
            row.update({
                "fractional_change": frac["nominal"],
                "frac_unc_normalisation": 0.0,
                "frac_unc_range": d_range,
                "frac_unc_shape": d_shape,
                "frac_unc_total": math.hypot(d_range, d_shape),
                "hours_per_config_alpha05_power50": detection_hours(base["nominal"], r, Z_ALPHA_05),
                "hours_per_config_alpha05_power80": detection_hours(base["nominal"], r,
                                                                    Z_ALPHA_05 + Z_BETA_20),
            })
        rows.append(row)
    return {"paddle_cm": paddle_cm, "rows": rows}


def _VARIANTS(range_unc: float, shape_unc: float) -> dict:
    return {"nominal": {}, "range_lo": {"range_scale": 1.0 - range_unc},
            "range_hi": {"range_scale": 1.0 + range_unc},
            "shape_lo": {"shape": -shape_unc}, "shape_hi": {"shape": shape_unc}}


def _fmt_hours(h: float) -> str:
    if math.isinf(h):
        return "never"
    return f"{h:.1f} h" if h < 48 else f"{h / 24:.1f} d"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paddles-cm", type=float, nargs="+", default=[5.0, 20.0])
    ap.add_argument("--plates-cm", type=float, nargs="+", default=[0.0, 2.0, 10.0])
    ap.add_argument("--separation-cm", type=float, default=12.0)
    ap.add_argument("--concrete-cm", type=float, default=25.0)
    ap.add_argument("--paddle-thick-cm", type=float, default=1.0)
    ap.add_argument("--efficiency", type=float, default=1.0, help="per-paddle efficiency (default 1)")
    ap.add_argument("--norm-unc", type=float, default=0.10)
    ap.add_argument("--range-unc", type=float, default=0.05)
    ap.add_argument("--shape-unc", type=float, default=0.20)
    ap.add_argument("--mc", type=int, default=0, help="also run the Monte-Carlo check with N samples")
    ap.add_argument("--geant4", nargs="+", default=None,
                    help="result files of sim/tabletop (one per plate) to compare with")
    ap.add_argument("--json", default=None, help="write the full result to this file")
    args = ap.parse_args(argv)

    out = {
        "date": _dt.date.today().isoformat(),
        "spectrum": "Gaisser 1990 + Guan et al. 2015, E_total 0.2-500 GeV, zenith <= 70 deg",
        "window_flux_per_cm2_min": window_flux_per_cm2_s() * 60.0,
        "settings": {k: getattr(args, k) for k in ("separation_cm", "concrete_cm", "paddle_thick_cm",
                                                   "efficiency", "norm_unc", "range_unc", "shape_unc")},
        "stopping_power_minimum_MeV_cm2_g": {
            m.name: float(dedx(m, np.logspace(1.5, 3.5, 4000)).min()) for m in (IRON, CONCRETE, PVT)},
        "paddles": [predict(p, args.plates_cm, args.separation_cm, args.concrete_cm,
                            args.paddle_thick_cm, args.efficiency, args.norm_unc, args.range_unc,
                            args.shape_unc) for p in args.paddles_cm],
    }
    print(f"date {out['date']}; flux through a horizontal cm^2 inside the generator window: "
          f"{out['window_flux_per_cm2_min']:.4f} /cm^2/min")
    print("minimum dE/dx [MeV cm^2/g]: " + ", ".join(
        f"{k} {v:.3f}" for k, v in out["stopping_power_minimum_MeV_cm2_g"].items()))
    for pad in out["paddles"]:
        overhang = (args.concrete_cm + max(args.plates_cm) + args.paddle_thick_cm + 1.0) * math.tan(
            math.radians(pad["rows"][0]["theta_max_deg"]))
        print(f"\npaddles {pad['paddle_cm']:g} x {pad['paddle_cm']:g} cm, separation {args.separation_cm:g} cm, "
              f"concrete {args.concrete_cm:g} cm (theta_max {pad['rows'][0]['theta_max_deg']:.1f} deg; "
              f"slab and plate must overhang the paddles by >= {overhang:.0f} cm)")
        print(f"{'steel':>7} {'T_min vert':>11} {'rate/h':>10} {'+-norm':>8} {'frac. change':>13} "
              f"{'+-range':>8} {'+-shape':>8} {'T(50% pwr)':>11} {'T(80% pwr)':>11}")
        for r in pad["rows"]:
            line = (f"{r['steel_cm']:5g} cm {r['t_min_vertical_mev']:7.0f} MeV {r['rate_per_hour']:10.1f} "
                    f"{r['rate_norm_unc_per_hour']:8.1f}")
            if "fractional_change" in r:
                line += (f" {100 * r['fractional_change']:11.2f} % {100 * r['frac_unc_range']:6.2f} % "
                         f"{100 * r['frac_unc_shape']:6.2f} % "
                         f"{_fmt_hours(r['hours_per_config_alpha05_power50']):>11} "
                         f"{_fmt_hours(r['hours_per_config_alpha05_power80']):>11}")
            print(line)
            if args.mc:
                mc, err = monte_carlo(Setup(pad["paddle_cm"], args.separation_cm, args.concrete_cm,
                                            r["steel_cm"], args.paddle_thick_cm, args.efficiency), args.mc)
                r["mc_rate_per_hour"], r["mc_rate_err"] = mc, err
                print(f"{'':>10} Monte-Carlo check: {mc:.1f} +- {err:.1f} /h")
    if args.geant4:
        g4 = geant4_rates(args.geant4, args.efficiency)
        print("\nGeant4 check (sim/tabletop), same generator and window:")
        print(f"{'paddle':>7} {'steel':>7} {'Geant4 /h':>18} {'model /h':>10} {'G4/model':>9} "
              f"{'frac. change G4':>20} {'model':>8}")
        for pad in out["paddles"]:
            a_cm = pad["paddle_cm"]
            for r in pad["rows"]:
                key = (a_cm, r["steel_cm"])
                if key not in g4 or (a_cm, 0.0) not in g4:
                    continue
                rate, err = g4[key]
                r0, e0 = g4[(a_cm, 0.0)]
                r["geant4_rate_per_hour"], r["geant4_rate_err"] = rate, err
                line = (f"{a_cm:5g}cm {r['steel_cm']:5g}cm {rate:10.1f} +- {err:4.1f} "
                        f"{r['rate_per_hour']:10.1f} {rate / r['rate_per_hour']:9.4f}")
                if r["steel_cm"] > 0:
                    frac = 1.0 - rate / r0
                    ferr = math.hypot(err / r0, rate * e0 / r0**2)
                    r["geant4_fractional_change"], r["geant4_fractional_change_err"] = frac, ferr
                    line += f" {100 * frac:10.2f} +- {100 * ferr:4.2f} % {100 * r['fractional_change']:6.2f} %"
                print(line)
    print("\nT = hours PER CONFIGURATION (plate off and plate on, equal time), one-sided alpha = 0.05.")
    print("The +-10 % normalisation cancels exactly in the fractional change.")
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
