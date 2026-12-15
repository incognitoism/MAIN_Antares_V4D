"""Degradation trajectory generation (contract §7 sampler) and ground truth.

A trajectory is a list of T :class:`Scene` snapshots of the same block at
increasing ages t_days in [0, t_span_days]. All randomness comes from ONE
``numpy.random.default_rng(seed)`` whose draws happen in a fixed order at
trajectory start, so the same (kind, seed, T, t_span_days, params) yields
byte-identical scene JSON and identical ground-truth arrays.

Kinds:
  * ``corrosion``       — chloride-initiated Faraday corrosion of a z-band on
                          a random subset of the outer bars nearest a random
                          exposed face; bar segments split into affected /
                          unaffected bands.
  * ``delamination``    — mild corrosion of the outer bars near a face; when
                          the rust annulus passes the hoop-stress proxy
                          threshold, a thin AIR box spawns at cover depth and
                          grows laterally (logistic).
  * ``crack``           — thin tilted AIR box with logistic half-length growth.
  * ``moisture``        — CONCRETE_WET box advancing from a face with the
                          erfc front depth.
  * ``honeycomb_static``— casting defect present from t=0, strictly static:
                          every state has the same geometry (the stable
                          control with a large defect).
  * ``healthy``         — pristine block at every step (control).

Ambiguities resolved (also see geometry.py):
  * Cover depth of outer bars: 500 - 450 - 15 = 35 mm to the block face.
  * When sampled chloride kinetics would initiate after
    ``max_init_frac * t_span``, kinetic parameters are re-sampled from the
    same rng (bounded retries, still fully seed-deterministic) so demo
    campaigns show visible degradation; the last draw is kept regardless.
  * Growing defects are omitted from the scene until their extent exceeds a
    small ``min_half_mm`` (a zero-size box is not representable).
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from vega4d import BLOCK_HALF_MM, REBAR_R_MM, REBAR_XY_MM, SCHEMA_VERSION
from vega4d.scenes import degradation as dk
from vega4d.scenes import geometry
from vega4d.scenes.model import (
    Bar,
    Defect,
    Scene,
    SceneMeta,
    Segment,
    World,
    default_rebar_cage,
)

TRAJECTORY_KINDS = (
    "corrosion",
    "delamination",
    "crack",
    "moisture",
    "honeycomb_static",
    "healthy",
)

FACES = ("+x", "-x", "+y", "-y")

#: Embedded defaults; configs/degradation.yaml mirrors these values (a unit
#: test keeps them in sync). All units in the YAML comments.
DEFAULT_PARAMS: dict[str, Any] = {
    "r0_mm": REBAR_R_MM,
    "cover_mm": 35.0,
    "chloride": {
        "D_ref_m2_s": 1.0e-12,
        "D_range_m2_s": [2.0e-12, 2.0e-11],
        "Cs_range_pct": [1.0, 2.0],
        "Ccrit_pct": 0.4,
        "dry_factor": 0.2,
    },
    "corrosion": {
        "icorr_range_uA_cm2": [0.1, 10.0],
        "rv_range": [2.0, 4.0],
        "n_bars_range": [3, 7],
        "band_half_mm_range": [100.0, 350.0],
        "band_center_mm_range": [-300.0, 300.0],
        "max_init_frac": 0.6,
        "max_resample": 20,
    },
    "delamination": {
        "thickness_threshold_mm": 0.05,
        "icorr_range_uA_cm2": [1.0, 10.0],
        "k_per_day_range": [0.002, 0.008],
        "L_max_mm_range": [250.0, 420.0],
        "L0_mm": 20.0,
        "slab_half_mm": 9.0,
        "depth_mm_range": [30.0, 45.0],
        "center_lateral_mm_range": [-100.0, 100.0],
        "min_half_mm": 5.0,
        "max_onset_frac": 0.7,
    },
    "crack": {
        "aperture_half_mm_range": [0.5, 2.0],
        "depth_half_mm_range": [50.0, 250.0],
        "L_max_mm_range": [150.0, 400.0],
        "L0_mm": 5.0,
        "k_per_day_range": [0.002, 0.01],
        "t_start_frac_range": [0.0, 0.3],
        "center_mm_range": [-250.0, 250.0],
        "tilt_deg_max": 30.0,
        "min_half_mm": 2.0,
    },
    "moisture": {
        "D_range_m2_s": [5.0e-11, 1.0e-9],
        "threshold": 0.5,
        "min_depth_mm": 1.0,
    },
    "honeycomb": {
        "half_mm_range": [60.0, 180.0],
        "center_mm_range": [-250.0, 250.0],
    },
}


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any] | None) -> dict[str, Any]:
    out = copy.deepcopy(dict(base))
    if not override:
        return out
    for k, v in override.items():
        if isinstance(v, Mapping) and isinstance(out.get(k), Mapping):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_degradation_defaults(path: str | Path | None = None) -> dict[str, Any]:
    """Defaults merged with configs/degradation.yaml (if a path is given or
    the repo config exists relative to this file's repo checkout)."""
    import yaml

    if path is None:
        candidate = Path(__file__).resolve().parents[3] / "configs" / "degradation.yaml"
        if not candidate.exists():
            return copy.deepcopy(DEFAULT_PARAMS)
        path = candidate
    with open(path, "r", encoding="utf-8") as fh:
        loaded = yaml.safe_load(fh) or {}
    loaded.pop("schema_version", None)
    return _deep_merge(DEFAULT_PARAMS, loaded)


def _times(T: int, t_span_days: float) -> list[float]:
    if T < 1:
        raise ValueError("T must be >= 1")
    if T == 1:
        return [0.0]
    return [t_span_days * i / (T - 1) for i in range(T)]


def _uniform(rng: np.random.Generator, rg: Sequence[float]) -> float:
    return float(rng.uniform(rg[0], rg[1]))


def _loguniform(rng: np.random.Generator, rg: Sequence[float]) -> float:
    lo, hi = np.log(rg[0]), np.log(rg[1])
    return float(np.exp(rng.uniform(lo, hi)))


def _outer_bar_ids(face: str) -> list[int]:
    """bar_id (= ix*7 + iy) of the 7 bars nearest an exposed face."""
    n = len(REBAR_XY_MM)
    if face == "+x":
        return [(n - 1) * n + iy for iy in range(n)]
    if face == "-x":
        return [0 * n + iy for iy in range(n)]
    if face == "+y":
        return [ix * n + (n - 1) for ix in range(n)]
    if face == "-y":
        return [ix * n + 0 for ix in range(n)]
    raise ValueError(f"unknown face {face!r}")


def _face_axis_sign(face: str) -> tuple[int, float]:
    axis = 0 if face[1] == "x" else 1
    sign = 1.0 if face[0] == "+" else -1.0
    return axis, sign


def _corroded_bar(bar: Bar, band: tuple[float, float], r0: float, rs: float, rr: float) -> Bar:
    """Split a pristine full-height bar into unaffected / corroding-band
    segments; degenerate (< 1e-9 mm) bands collapse to pristine."""
    z0b, z1b = band
    segs: list[Segment] = []
    if z0b > -BLOCK_HALF_MM + 1e-9:
        segs.append(Segment(-BLOCK_HALF_MM, z0b, r0, r0))
    segs.append(Segment(max(z0b, -BLOCK_HALF_MM), min(z1b, BLOCK_HALF_MM), rs, rr))
    if z1b < BLOCK_HALF_MM - 1e-9:
        segs.append(Segment(z1b, BLOCK_HALF_MM, r0, r0))
    return Bar(bar.bar_id, bar.x_mm, bar.y_mm, tuple(segs))


def _meta(trajectory_id: str, kind: str, seed: int, step: int, t: float, notes: str = "") -> SceneMeta:
    return SceneMeta(
        trajectory_id=trajectory_id,
        scene_id=f"{trajectory_id}_t{step:02d}",
        t_days=round(float(t), 6),
        step_index=step,
        seed=seed,
        degradation_kind=kind,
        notes=notes,
    )


def _sample_chloride(rng: np.random.Generator, p: Mapping[str, Any],
                     cover_mm: float, t_span_days: float,
                     max_init_frac: float, max_resample: int) -> tuple[float, float, float, float]:
    """Sample (D, Cs, Ccrit, t_init); re-sample (bounded, deterministic) if
    initiation would fall beyond max_init_frac * t_span."""
    ccrit = float(p["Ccrit_pct"])
    D = cs = t_init = 0.0
    for _ in range(max(1, int(max_resample))):
        D = _loguniform(rng, p["D_range_m2_s"])
        cs = _uniform(rng, p["Cs_range_pct"])
        t_init = dk.initiation_time_days(cover_mm, D, cs, ccrit)
        if t_init <= max_init_frac * t_span_days:
            break
    return D, cs, ccrit, t_init


# --- Kind builders (each returns list[Scene]) --------------------------------


def _gen_healthy(rng, trajectory_id, seed, T, t_span_days, p, info) -> list[Scene]:
    info.update(kinetics={}, onset_days={})
    cage = default_rebar_cage(p["r0_mm"])
    return [
        Scene(meta=_meta(trajectory_id, "healthy", seed, i, t), world=World(), rebar=cage)
        for i, t in enumerate(_times(T, t_span_days))
    ]


def _gen_corrosion(rng, trajectory_id, seed, T, t_span_days, p, info) -> list[Scene]:
    pc, pch = p["corrosion"], p["chloride"]
    r0, cover = float(p["r0_mm"]), float(p["cover_mm"])
    face = FACES[int(rng.integers(0, len(FACES)))]
    outer = _outer_bar_ids(face)
    n_lo, n_hi = pc["n_bars_range"]
    n_bars = int(rng.integers(int(n_lo), min(int(n_hi), len(outer)) + 1))
    chosen = set(int(outer[j]) for j in rng.choice(len(outer), size=n_bars, replace=False))
    zc = _uniform(rng, pc["band_center_mm_range"])
    zh = _uniform(rng, pc["band_half_mm_range"])
    band = (max(-BLOCK_HALF_MM, zc - zh), min(BLOCK_HALF_MM, zc + zh))
    icorr = _loguniform(rng, pc["icorr_range_uA_cm2"])
    rv = _uniform(rng, pc["rv_range"])
    D, cs, ccrit, t_init = _sample_chloride(
        rng, pch, cover, t_span_days, pc["max_init_frac"], pc["max_resample"]
    )
    info.update(
        kinetics={"face": face, "n_bars": n_bars, "bar_ids": sorted(chosen),
                  "band_z_mm": [band[0], band[1]], "icorr_uA_cm2": icorr, "rv": rv,
                  "D_m2_s": D, "Cs_pct": cs, "Ccrit_pct": ccrit, "cover_mm": cover,
                  "t_init_days": t_init},
        onset_days={"corrosion_initiation": t_init},
    )
    cage = default_rebar_cage(r0)
    scenes = []
    notes = f"face={face} n_bars={n_bars} icorr={icorr:.3g}uA/cm2 rv={rv:.3g} t_init={t_init:.1f}d"
    for i, t in enumerate(_times(T, t_span_days)):
        rs = dk.steel_radius_at(t, r0, t_init, icorr)
        rr = dk.rust_radius_from_volume_balance(r0, rs, rv)
        bars = tuple(
            _corroded_bar(b, band, r0, rs, rr) if (b.bar_id in chosen and t > t_init) else b
            for b in cage
        )
        world = World(chloride_front_mm=round(dk.chloride_front_depth(t, D, cs, ccrit), 6))
        scenes.append(Scene(meta=_meta(trajectory_id, "corrosion", seed, i, t, notes),
                            world=world, rebar=bars))
    return scenes


def _gen_delamination(rng, trajectory_id, seed, T, t_span_days, p, info) -> list[Scene]:
    pd, pch = p["delamination"], p["chloride"]
    r0, cover = float(p["r0_mm"]), float(p["cover_mm"])
    face = FACES[int(rng.integers(0, len(FACES)))]
    outer = set(_outer_bar_ids(face))
    icorr = _loguniform(rng, pd["icorr_range_uA_cm2"])
    rv = _uniform(rng, [2.0, 4.0])
    D, cs, ccrit, t_init = _sample_chloride(
        rng, pch, cover, t_span_days, pd["max_onset_frac"] * 0.5, 20
    )
    onset = dk.delamination_onset_time_days(
        r0, t_init, icorr, rv, pd["thickness_threshold_mm"]
    )
    k = _uniform(rng, pd["k_per_day_range"])
    L_max = _uniform(rng, pd["L_max_mm_range"])
    depth = _uniform(rng, pd["depth_mm_range"])
    c_lat1 = _uniform(rng, pd["center_lateral_mm_range"])
    c_lat2 = _uniform(rng, pd["center_lateral_mm_range"])
    axis, sign = _face_axis_sign(face)
    info.update(
        kinetics={"face": face, "icorr_uA_cm2": icorr, "rv": rv, "D_m2_s": D,
                  "Cs_pct": cs, "Ccrit_pct": ccrit, "cover_mm": cover,
                  "t_init_days": t_init, "k_per_day": k, "L_max_mm": L_max,
                  "depth_mm": depth, "center_lateral_mm": [c_lat1, c_lat2]},
        onset_days={"corrosion_initiation": t_init, "delamination": onset},
    )

    cage = default_rebar_cage(r0)
    band = (-BLOCK_HALF_MM, BLOCK_HALF_MM)
    scenes = []
    notes = f"face={face} onset={onset:.1f}d t_init={t_init:.1f}d icorr={icorr:.3g}"
    for i, t in enumerate(_times(T, t_span_days)):
        rs = dk.steel_radius_at(t, r0, t_init, icorr)
        rr = dk.rust_radius_from_volume_balance(r0, rs, rv)
        bars = tuple(
            _corroded_bar(b, band, r0, rs, rr) if (b.bar_id in outer and t > t_init) else b
            for b in cage
        )
        defects: list[Defect] = []
        L = dk.logistic_growth(t, onset, k, L_max, pd["L0_mm"])
        if L >= pd["min_half_mm"]:
            center = [0.0, 0.0, 0.0]
            half = [0.0, 0.0, 0.0]
            center[axis] = sign * (BLOCK_HALF_MM - depth)
            half[axis] = float(pd["slab_half_mm"])
            lat_axes = [a for a in (0, 1, 2) if a != axis]
            center[lat_axes[0]], center[lat_axes[1]] = c_lat1, c_lat2
            half[lat_axes[0]] = half[lat_axes[1]] = round(L, 6)
            defects.append(Defect(0, "delamination", "box", "AIR",
                                  tuple(center), tuple(half)))
        world = World(chloride_front_mm=round(dk.chloride_front_depth(t, D, cs, ccrit), 6))
        scenes.append(Scene(meta=_meta(trajectory_id, "delamination", seed, i, t, notes),
                            world=world, rebar=bars, defects=tuple(defects)))
    return scenes


def _gen_crack(rng, trajectory_id, seed, T, t_span_days, p, info) -> list[Scene]:
    pc = p["crack"]
    t_start = _uniform(rng, [pc["t_start_frac_range"][0] * t_span_days,
                             pc["t_start_frac_range"][1] * t_span_days])
    k = _uniform(rng, pc["k_per_day_range"])
    L_max = _uniform(rng, pc["L_max_mm_range"])
    aperture = _uniform(rng, pc["aperture_half_mm_range"])
    depth_half = _uniform(rng, pc["depth_half_mm_range"])
    center = tuple(_uniform(rng, pc["center_mm_range"]) for _ in range(3))
    tilt = float(pc["tilt_deg_max"])
    rot = (float(rng.uniform(-tilt, tilt)), float(rng.uniform(-tilt, tilt)),
           float(rng.uniform(0.0, 180.0)))
    info.update(
        kinetics={"t_start_days": t_start, "k_per_day": k, "L_max_mm": L_max,
                  "aperture_half_mm": aperture, "depth_half_mm": depth_half,
                  "center_mm": list(center), "rot_deg": list(rot)},
        onset_days={"crack": t_start},
    )
    cage = default_rebar_cage(p["r0_mm"])
    scenes = []
    notes = f"t_start={t_start:.1f}d Lmax={L_max:.0f}mm rot={tuple(round(r,1) for r in rot)}"
    for i, t in enumerate(_times(T, t_span_days)):
        defects: list[Defect] = []
        L = dk.crack_half_length(t, t_start, k, L_max, pc["L0_mm"])
        if L >= pc["min_half_mm"]:
            defects.append(Defect(0, "crack", "box", "AIR", center,
                                  (round(L, 6), aperture, depth_half), rot))
        scenes.append(Scene(meta=_meta(trajectory_id, "crack", seed, i, t, notes),
                            world=World(), rebar=cage, defects=tuple(defects)))
    return scenes


def _moisture_box(face: str, depth_mm: float) -> Defect | None:
    axis, sign = _face_axis_sign(face)
    d = min(depth_mm, 2.0 * BLOCK_HALF_MM)
    center = [0.0, 0.0, 0.0]
    half = [BLOCK_HALF_MM, BLOCK_HALF_MM, BLOCK_HALF_MM]
    center[axis] = sign * (BLOCK_HALF_MM - d / 2.0)
    half[axis] = d / 2.0
    return Defect(0, "moisture", "box", "CONCRETE_WET", tuple(center), tuple(half))


def _gen_moisture(rng, trajectory_id, seed, T, t_span_days, p, info) -> list[Scene]:
    pm = p["moisture"]
    face = FACES[int(rng.integers(0, len(FACES)))]
    D = _loguniform(rng, pm["D_range_m2_s"])
    info.update(
        kinetics={"face": face, "D_m2_s": D},
        # first time the wet layer is thick enough to be written into a scene
        onset_days={"moisture": dk.moisture_time_to_depth_days(
            pm["min_depth_mm"], D, pm["threshold"])},
    )
    cage = default_rebar_cage(p["r0_mm"])
    scenes = []
    notes = f"face={face} D={D:.3g}m2/s"
    for i, t in enumerate(_times(T, t_span_days)):
        depth = dk.moisture_front_depth(t, D, pm["threshold"])
        defects: list[Defect] = []
        if depth >= pm["min_depth_mm"]:
            box = _moisture_box(face, round(depth, 6))
            if box is not None:
                defects.append(box)
        sat = min(1.0, depth / (2.0 * BLOCK_HALF_MM))
        world = World(moisture_saturation=round(sat, 6))
        scenes.append(Scene(meta=_meta(trajectory_id, "moisture", seed, i, t, notes),
                            world=world, rebar=cage, defects=tuple(defects)))
    return scenes


def _gen_honeycomb_static(rng, trajectory_id, seed, T, t_span_days, p, info) -> list[Scene]:
    """Strictly static control: one casting defect, identical at every state.

    Until 2026-12-15 half of these trajectories also carried a moving
    "secondary" moisture front (``honeycomb.secondary_moisture_prob`` = 0.5),
    which made 24 of the 50 controls of the full campaign change. The kind
    now has no time-varying process at all; a config that still asks for one
    is refused. The honeycomb itself is drawn exactly as before (shape,
    centre, half-extents: the first seven draws of the trajectory's rng)."""
    ph = p["honeycomb"]
    if float(ph.get("secondary_moisture_prob", 0.0)) != 0.0:
        raise ValueError(
            "honeycomb_static is strictly static: honeycomb.secondary_moisture_prob "
            "must be absent or 0 (use the 'moisture' kind for a moving front)")
    shape = "ellipsoid" if rng.uniform() < 0.5 else "box"
    center = tuple(_uniform(rng, ph["center_mm_range"]) for _ in range(3))
    half = tuple(_uniform(rng, ph["half_mm_range"]) for _ in range(3))
    defects = (Defect(0, "honeycomb", shape, "CONCRETE_HONEY", center, half),)
    info.update(
        kinetics={"shape": shape, "center_mm": list(center), "half_mm": list(half)},
        onset_days={},
    )
    cage = default_rebar_cage(p["r0_mm"])
    world = World()
    notes = f"shape={shape} static"
    return [
        Scene(meta=_meta(trajectory_id, "honeycomb_static", seed, i, t, notes),
              world=world, rebar=cage, defects=defects)
        for i, t in enumerate(_times(T, t_span_days))
    ]


_BUILDERS = {
    "healthy": _gen_healthy,
    "corrosion": _gen_corrosion,
    "delamination": _gen_delamination,
    "crack": _gen_crack,
    "moisture": _gen_moisture,
    "honeycomb_static": _gen_honeycomb_static,
}


def generate_trajectory(
    kind: str,
    seed: int,
    T: int = 12,
    t_span_days: float = 3650.0,
    params: Mapping[str, Any] | None = None,
    kinetics_out: dict[str, Any] | None = None,
) -> list[Scene]:
    """Generate one deterministic degradation trajectory.

    ``kinetics_out``, when given, is filled with the sampled kinetics and the
    onset times (see :func:`_finish_info`); it never changes the scenes.

    Parameters
    ----------
    kind : one of ``TRAJECTORY_KINDS``.
    seed : trajectory RNG seed (recorded in every scene's meta).
    T : number of time steps (contract §7 default 12).
    t_span_days : total span (default 3650 = 10 years).
    params : overrides deep-merged over ``DEFAULT_PARAMS``; may carry
        ``trajectory_id`` (default ``traj_{seed % 10000:04d}``).
    """
    if kind not in _BUILDERS:
        raise ValueError(f"unknown trajectory kind {kind!r}; expected one of {TRAJECTORY_KINDS}")
    merged = _deep_merge(DEFAULT_PARAMS, params)
    trajectory_id = str(merged.pop("trajectory_id", f"traj_{seed % 10000:04d}"))
    rng = np.random.default_rng(seed)
    info: dict[str, Any] = {}
    scenes = _BUILDERS[kind](rng, trajectory_id, int(seed), int(T), float(t_span_days),
                             merged, info)
    assert len(scenes) == T
    if kinetics_out is not None:
        kinetics_out.clear()
        kinetics_out.update(_finish_info(kind, info, scenes))
    return scenes


#: The onset that defines "the structure started changing" for each kind.
PRIMARY_ONSET = {
    "corrosion": "corrosion_initiation",
    "delamination": "delamination",
    "crack": "crack",
    "moisture": "moisture",
    "honeycomb_static": None,
    "healthy": None,
}


def _finite_or_none(v: float | None) -> float | None:
    return None if v is None or not np.isfinite(v) else float(v)


def _finish_info(kind: str, info: Mapping[str, Any], scenes: Sequence[Scene]) -> dict[str, Any]:
    """JSON-safe kinetics record of one trajectory (CONTRACTS §4a).

    ``onset_days`` holds every process onset the kinetics define for the kind
    (``None`` = never within the model); ``t_onset_days`` is the primary one
    (``PRIMARY_ONSET``); ``onset_step`` is the first state strictly later than
    it (``None`` when it lies beyond the last state); ``onset_steps`` is the
    same for every process."""
    onsets = {k: _finite_or_none(v) for k, v in info.get("onset_days", {}).items()}
    key = PRIMARY_ONSET[kind]
    t_on = onsets.get(key) if key else None

    def first_step_after(t: float | None) -> int | None:
        if t is None:
            return None
        return next((s.meta.step_index for s in scenes if s.meta.t_days > t), None)

    step = first_step_after(t_on)
    steps = {k: first_step_after(v) for k, v in onsets.items()}
    kin = {k: (_finite_or_none(v) if isinstance(v, float) else v)
           for k, v in info.get("kinetics", {}).items()}
    kin["world_material"] = scenes[0].world.material
    return {"exposure_class": dk.exposure_class(kin),
            "kinetics": kin, "onset_days": onsets, "onset_steps": steps,
            "t_onset_days": t_on, "onset_step": step}


def trajectory_kinetics(kind: str, seed: int, T: int = 12, t_span_days: float = 3650.0,
                        params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Kinetics record of a trajectory without keeping its scenes."""
    out: dict[str, Any] = {}
    generate_trajectory(kind, seed, T=T, t_span_days=t_span_days, params=params,
                        kinetics_out=out)
    return out


def trajectory_ground_truth(scenes: Sequence[Scene], subsample: int = 4):
    """Yield (scene, labels, change_from_prev, frac_degraded) per step
    (contract §4; ``change_from_prev`` is zeros at step 0)."""
    prev_labels: np.ndarray | None = None
    for scene in scenes:
        labels, frac = geometry.voxelize(scene, subsample=subsample)
        if prev_labels is None:
            change = np.zeros_like(labels)
        else:
            change = (labels != prev_labels).astype(np.uint8)
        yield scene, labels, change, frac
        prev_labels = labels


def write_trajectory(
    scenes: Sequence[Scene],
    out_dir: str | Path,
    subsample: int = 4,
    label_config: Mapping[str, Any] | None = None,
    gtx_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Write scene JSONs, ``{scene_id}_gt.npz`` (contract §3, §4) and the
    extended ``{scene_id}_gtx.npz`` (§4a; into ``gtx_dir`` when given, e.g. the
    ``labels_ext`` directory of a relabelled campaign, else beside the gt).

    Returns manifest entries: one dict per step with scene/GT file names.
    """
    from vega4d.scenes import labels as labels_mod
    from vega4d.scenes.io import save_scene

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    gtx_out = Path(gtx_dir) if gtx_dir is not None else out
    gtx_out.mkdir(parents=True, exist_ok=True)
    entries = []
    gt = list(trajectory_ground_truth(scenes, subsample))
    cfg = dict(labels_mod.DEFAULT_LABEL_CONFIG, **(label_config or {}), subsample=subsample)
    gtx = labels_mod.extended_ground_truth(scenes, [g[1] for g in gt], cfg)
    for (scene, labels, change, frac), ext in zip(gt, gtx):
        sid = scene.meta.scene_id
        scene_path = out / f"{sid}.json"
        gt_path = out / f"{sid}_gt.npz"
        save_scene(scene, scene_path)
        np.savez_compressed(
            gt_path,
            labels=labels.astype(np.uint8),
            change_from_prev=change.astype(np.uint8),
            frac_degraded=frac.astype(np.float32),
        )
        gtx_path = gtx_out / f"{sid}_gtx.npz"
        labels_mod.write_gtx(gtx_path, ext)
        entries.append(
            {
                "scene_id": sid,
                "scene_file": scene_path.name,
                "gt_file": gt_path.name,
                **({"gtx_file": gtx_path.name} if gtx_out == out else {}),
                "t_days": scene.meta.t_days,
                "step_index": scene.meta.step_index,
            }
        )
    return entries
