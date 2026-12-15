#!/usr/bin/env python3
"""Write the uniform-material calibration blocks for the Geant4 gold tier.

Six contract-valid scenes (schemas/scene.schema.json), each the standard 1 m^3
block filled with ONE material and no defects, plus the healthy reference cage:

    calib_CONCRETE        world = CONCRETE,       no rebar
    calib_CONCRETE_WET    world = CONCRETE_WET,   no rebar   (moisture end-member)
    calib_CONCRETE_HONEY  world = CONCRETE_HONEY, no rebar   (honeycomb end-member)
    calib_STEEL           world = STEEL,          no rebar   (rebar end-member, Z = 26)
    calib_RUST            world = RUST,           no rebar   (corrosion product, Zeff ~ 17)
    calib_CAGE            world = CONCRETE + the contract 7x7 cage, r_steel = r_rust = 15 mm

Why: the fast engine's Stream-2 (secondary shower) model is an explicit
placeholder (src/vega4d/fastsim/secondaries.py), and the paper's most quotable
hypothesis — "scattering sees geometry; showers see chemistry" — needs the
per-material secondary yield, energy spectrum and attenuation MEASURED in
Geant4 and fitted back into the fast engine (docs/ANTARES_EXECUTION_PLAN.md,
WP1.4). Uniform blocks give those yields cleanly (no geometry to unfold), with
the healthy cage as the mixed-material check. The same runs give the
spectrum-mode scattering closure vs. the Highland engine (kappa in
docs/THEORY.md) and the absorbed/stopped-muon fraction per material.

Usage:
    python3 scripts/make_calibration_scenes.py --out data_full/scenes_calib
    # Geant4 on AWS Batch (docs/AWS_LAUNCH_RUNBOOK.md steps 8-9), 40 x 500k each:
    python3 aws/submit_campaign.py --manifest data_full/scenes_calib/calib_manifest.json \
        --config aws/aws_config.yaml --campaign vega4d_calib_v1 --windows 40 --muons 500000
    # same blocks through the fast engine for the closure comparison:
    vega4d-simulate --engine fastsim --scenes data_full/scenes_calib \
        --manifest data_full/scenes_calib/calib_manifest.json --muons 20000000 --out data_full/hits_calib_fast

These scenes carry NO ground-truth .npz (nothing to label) and are analysed at
the hits level — do not point vega4d-featurize at them.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

SCHEMA_VERSION = "0.1.0"
BLOCK_HALF_MM = 500.0
R0_MM = 15.0
CAGE_XY_MM = [-450.0, -300.0, -150.0, 0.0, 150.0, 300.0, 450.0]

UNIFORM = ["CONCRETE", "CONCRETE_WET", "CONCRETE_HONEY", "STEEL", "RUST"]


def cage_rebar() -> list[dict]:
    bars = []
    bar_id = 0
    for x in CAGE_XY_MM:
        for y in CAGE_XY_MM:
            bars.append({
                "bar_id": bar_id, "x_mm": x, "y_mm": y,
                "segments": [{"z0_mm": -BLOCK_HALF_MM, "z1_mm": BLOCK_HALF_MM,
                              "r_steel_mm": R0_MM, "r_rust_mm": R0_MM}],
            })
            bar_id += 1
    return bars


def scene(scene_id: str, material: str, rebar: list[dict], seed: int, note: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "meta": {
            "trajectory_id": scene_id, "scene_id": f"{scene_id}_t00",
            "t_days": 0.0, "step_index": 0, "seed": seed,
            "degradation_kind": "healthy",
            "notes": f"calibration block: {note}",
        },
        "world": {"block_half_mm": BLOCK_HALF_MM, "material": material,
                  "moisture_saturation": 1.0 if material == "CONCRETE_WET" else 0.0},
        "rebar": rebar,
        "defects": [],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data_full/scenes_calib", help="output directory")
    ap.add_argument("--seed", type=int, default=20260921, help="base seed written into meta.seed")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    scenes = []
    for i, mat in enumerate(UNIFORM):
        scenes.append(scene(f"calib_{mat}", mat, [], args.seed + i, f"uniform {mat} block, no rebar"))
    scenes.append(scene("calib_CAGE", "CONCRETE", cage_rebar(), args.seed + len(UNIFORM),
                        "healthy reference: CONCRETE + contract 7x7 cage"))

    try:
        from vega4d.scenes import load_scene  # type: ignore
    except Exception:  # pragma: no cover - package not installed
        load_scene = None

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "campaign": {"name": "vega4d_calib_v1", "seed": args.seed, "n_trajectories": len(scenes),
                     "steps_per_trajectory": 1, "t_span_days": 0.0, "degradation_kinds": ["healthy"]},
        "purpose": "Geant4 calibration blocks — hits-level analysis only, no ground truth",
        "trajectories": [],
    }
    for sc in scenes:
        sid = sc["meta"]["scene_id"]
        path = out / f"{sid}.json"
        path.write_text(json.dumps(sc, indent=1))
        if load_scene is not None:
            load_scene(path)  # raises on contract violations
        manifest["trajectories"].append({
            "trajectory_id": sc["meta"]["trajectory_id"], "degradation_kind": "healthy",
            "seed": sc["meta"]["seed"],
            "scenes": [{"scene_id": sid, "scene_file": path.name, "t_days": 0.0, "step_index": 0}],
        })
    (out / "calib_manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"wrote {len(scenes)} calibration scenes + calib_manifest.json to {out}"
          + (" (validated with vega4d.scenes.load_scene)" if load_scene else ""))


if __name__ == "__main__":
    main()
