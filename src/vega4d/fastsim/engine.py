"""Fast-engine driver: scene -> per-window contract section 6 hits files.

Output naming (contract section 6, exact):
    {out_dir}/hits_{scene_id}_w{window:03d}.csv.gz
    {out_dir}/hits_{scene_id}_w{window:03d}.meta.json

Determinism: per-window RNG is seeded with
``np.random.default_rng([seed, crc32(scene_id), window])`` and the gzip stream
is written with ``mtime=0`` and no filename header, so identical inputs give
byte-identical outputs (and, a fortiori, identical decompressed CSV bytes).

Geometry injection: the transport receives a ``material_fn`` callable. When a
scene path/object is given we *lazily* resolve Agent B's ``vega4d.scenes`` API
(preferring the vectorised ``material_ids_at(scene, pts)`` + ``MATERIAL_IDS``
over scalar ``Scene.material_at(x, y, z)``); tests can bypass vega4d.scenes
entirely by passing ``material_fn=`` explicitly.
"""

from __future__ import annotations

import gzip
import json
import zlib
from pathlib import Path

import numpy as np

from .. import SCHEMA_VERSION, SOURCE_HALF_MM
from ..physics import flux
from . import transport

__all__ = ["simulate_scene", "resolve_material_fn", "hits_basename"]

_CSV_FLOAT_FORMAT = "%.6g"


def hits_basename(scene_id: str, window: int) -> str:
    return f"hits_{scene_id}_w{window:03d}"


def _scene_id_from_json(scene_path: Path) -> str:
    try:
        with open(scene_path) as fh:
            meta = json.load(fh).get("meta", {})
        sid = meta.get("scene_id")
        if sid:
            return str(sid)
    except (OSError, json.JSONDecodeError):
        pass
    return scene_path.stem


def resolve_material_fn(scene):
    """Resolve (material_fn, material_ids) for a Scene-like object.

    Preference order:
    1. vectorised ``vega4d.scenes.material_ids_at(scene, pts) -> uint8`` with the
       package's ``MATERIAL_IDS`` mapping (fast path, Agent B API);
    2. scalar ``scene.material_at(x, y, z) -> str`` (slow adapter path).

    vega4d.scenes is imported lazily HERE only — never at module import time —
    so the transport stack stays importable/standalone-testable without it.
    """
    try:
        from .. import scenes as scenes_mod  # lazy

        ids_at = getattr(scenes_mod, "material_ids_at", None)
        mat_ids = getattr(scenes_mod, "MATERIAL_IDS", None)
        if ids_at is not None and mat_ids is not None:
            probe = np.zeros((1, 3))
            ids_at(scene, probe)  # smoke-test the fast path
            return (lambda pts: ids_at(scene, pts)), mat_ids
    except Exception:
        pass
    if hasattr(scene, "material_at"):
        return scene.material_at, None
    raise TypeError(
        "scene object exposes neither vega4d.scenes.material_ids_at compatibility "
        "nor a material_at(x, y, z) method"
    )


def _load_scene_object(scene_path: Path):
    from ..scenes import load_scene  # lazy import (Agent B API)

    return load_scene(scene_path)


def hits_csv_bytes(df) -> bytes:
    """The hits table exactly as it is written to ``hits_*.csv.gz`` (before gzip)."""
    return df.to_csv(index=False, float_format=_CSV_FLOAT_FORMAT, lineterminator="\n").encode()


def simulate_window(
    material_fn,
    material_ids,
    sid: str,
    w: int,
    n_muons: int,
    seed: int,
    generator: str = "gaisser_plane",
    *,
    step_mm: float = 10.0,
    e_range_gev: tuple[float, float] = (0.2, 500.0),
    zen_max_deg: float = 70.0,
    e_cutoff_mev: float = 10.0,
    with_secondaries: bool = True,
    secondary_params: dict | None = None,
    batch: int | None = None,
):
    """One window in memory: ``(hits DataFrame, sidecar dict)``.

    ``batch`` = None: the whole window from ``default_rng([seed, crc32(sid), w])``
    (the stream ``simulate_scene`` has always used). With ``batch`` = b >= 0 the
    stream is ``[seed, crc32(sid), w, b]``: a window too large for memory is
    simulated as a sequence of batches by the campaign runner."""
    source_area_cm2 = (2.0 * SOURCE_HALF_MM / 10.0) ** 2
    scene_key = zlib.crc32(sid.encode("utf-8"))
    key = [int(seed), int(scene_key), int(w)] + ([] if batch is None else [int(batch)])
    rng = np.random.default_rng(key)
    df, stats = transport.transport_primaries(
        rng,
        int(n_muons),
        material_fn,
        generator=generator,
        e_range_gev=e_range_gev,
        zen_max_deg=zen_max_deg,
        step_mm=step_mm,
        e_cutoff_mev=e_cutoff_mev,
        with_secondaries=with_secondaries,
        secondary_params=secondary_params,
        material_ids=material_ids,
    )
    meta = {
        "n_primaries": int(n_muons),
        "seed": int(seed),
        "engine": "fastsim",
        "generator": generator,
        "equivalent_livetime_days": flux.equivalent_livetime_days(
            int(n_muons), source_area_cm2,
            e_range_gev=e_range_gev, zen_max_deg=zen_max_deg,
        ),
        # livetime bookkeeping (flux.py): integral of the generated spectrum
        # over the generated window, and the thrown-per-day it implies
        "flux_window_per_cm2_min": flux.flux_window_per_cm2_min(e_range_gev, zen_max_deg),
        "thrown_per_day": flux.thrown_per_day(source_area_cm2, e_range_gev, zen_max_deg),
        "site_normalisation": 1.0,
        "schema_version": SCHEMA_VERSION,
        # informative extras (not required by the contract):
        "scene_id": sid,
        "window": w,
        "stats": stats,
    }
    return df, meta


def simulate_scene(
    scene,
    out_dir,
    n_muons: int,
    n_windows: int = 1,
    seed: int = 12345,
    generator: str = "gaisser_plane",
    *,
    material_fn=None,
    material_ids=None,
    step_mm: float = 10.0,
    e_range_gev: tuple[float, float] = (0.2, 500.0),
    zen_max_deg: float = 70.0,
    e_cutoff_mev: float = 10.0,
    with_secondaries: bool = True,
    secondary_params: dict | None = None,
    scene_id: str | None = None,
) -> list[Path]:
    """Simulate ``n_windows`` observation windows of ``n_muons`` primaries each.

    ``scene`` may be a path to a contract section 3 scene JSON (loaded through
    vega4d.scenes) or a Scene-like object. If ``material_fn`` is given it takes
    precedence and vega4d.scenes is never imported (unit-test path).

    Returns the list of written file paths (csv.gz and meta.json, per window).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if isinstance(scene, (str, Path)):
        scene_path = Path(scene)
        sid = scene_id or _scene_id_from_json(scene_path)
        if material_fn is None:
            scene_obj = _load_scene_object(scene_path)
            material_fn, ids = resolve_material_fn(scene_obj)
            material_ids = material_ids if material_ids is not None else ids
    else:
        sid = scene_id or str(
            getattr(scene, "scene_id", None)
            or getattr(getattr(scene, "meta", None), "scene_id", None)
            or (scene.meta.get("scene_id") if isinstance(getattr(scene, "meta", None), dict) else None)
            or "scene"
        )
        if material_fn is None:
            material_fn, ids = resolve_material_fn(scene)
            material_ids = material_ids if material_ids is not None else ids

    written: list[Path] = []

    for w in range(n_windows):
        df, meta = simulate_window(
            material_fn, material_ids, sid, w, int(n_muons), int(seed), generator,
            step_mm=step_mm, e_range_gev=e_range_gev, zen_max_deg=zen_max_deg,
            e_cutoff_mev=e_cutoff_mev, with_secondaries=with_secondaries,
            secondary_params=secondary_params,
        )
        base = hits_basename(sid, w)
        csv_path = out_dir / f"{base}.csv.gz"
        with open(csv_path, "wb") as fh:
            # mtime=0 + empty filename => reproducible gzip bytes
            with gzip.GzipFile(fileobj=fh, mode="wb", mtime=0, filename="") as gz:
                gz.write(hits_csv_bytes(df))
        meta_path = out_dir / f"{base}.meta.json"
        with open(meta_path, "w") as fh:
            json.dump(meta, fh, indent=2, sort_keys=True)
            fh.write("\n")
        written += [csv_path, meta_path]
    return written
