"""Model validation + JSON round-trip + schema checks (contract §3)."""

import json
from pathlib import Path

import pytest

from vega4d import BLOCK_HALF_MM, SCHEMA_VERSION
from vega4d.scenes import (
    Bar,
    Defect,
    Scene,
    SceneMeta,
    SceneValidationError,
    Segment,
    World,
    default_rebar_cage,
    load_scene,
    save_scene,
    scene_json_bytes,
    validate_scene_dict,
)
from vega4d.scenes.io import SCENE_SCHEMA

REPO = Path(__file__).resolve().parents[1]


def make_scene(**kw) -> Scene:
    meta = SceneMeta("traj_0001", "traj_0001_t00", 0.0, 0, 42, "healthy")
    defaults = dict(meta=meta, world=World(), rebar=default_rebar_cage(), defects=())
    defaults.update(kw)
    return Scene(**defaults)


# --- dataclass validation -----------------------------------------------------


def test_segments_must_partition_block():
    with pytest.raises(SceneValidationError):  # gap
        Bar(0, 0.0, 0.0, (Segment(-500, 0, 15, 15), Segment(10, 500, 15, 15)))
    with pytest.raises(SceneValidationError):  # overlap
        Bar(0, 0.0, 0.0, (Segment(-500, 10, 15, 15), Segment(0, 500, 15, 15)))
    with pytest.raises(SceneValidationError):  # wrong start
        Bar(0, 0.0, 0.0, (Segment(-400, 500, 15, 15),))
    with pytest.raises(SceneValidationError):  # wrong end
        Bar(0, 0.0, 0.0, (Segment(-500, 400, 15, 15),))
    # valid split partition, unordered input is accepted
    bar = Bar(0, 0.0, 0.0, (Segment(0, 500, 14, 16), Segment(-500, 0, 15, 15)))
    assert bar.segment_at(-1.0).r_steel_mm == 15
    assert bar.segment_at(0.0).r_steel_mm == 14
    assert bar.segment_at(500.0).r_rust_mm == 16  # top edge owned by last segment


def test_radius_ordering_enforced():
    with pytest.raises(SceneValidationError):
        Segment(-500, 500, -1.0, 5.0)  # r_steel < 0
    with pytest.raises(SceneValidationError):
        Segment(-500, 500, 15.0, 14.0)  # r_rust < r_steel
    s = Segment(-500, 500, 0.0, 0.0)  # fully dissolved bar is legal
    assert s.r_rust_mm == 0.0


def test_defect_allowed_sets():
    ok = Defect(0, "crack", "box", "AIR", (0, 0, 0), (10, 1, 10))
    assert ok.rot_deg == (0.0, 0.0, 0.0)
    with pytest.raises(SceneValidationError):
        Defect(0, "pothole", "box", "AIR", (0, 0, 0), (1, 1, 1))
    with pytest.raises(SceneValidationError):
        Defect(0, "crack", "cone", "AIR", (0, 0, 0), (1, 1, 1))
    with pytest.raises(SceneValidationError):
        Defect(0, "crack", "box", "KRYPTONITE", (0, 0, 0), (1, 1, 1))
    with pytest.raises(SceneValidationError):
        Defect(0, "crack", "box", "AIR", (0, 0, 0), (0.0, 1, 1))  # half <= 0


def test_meta_and_world_validation():
    with pytest.raises(SceneValidationError):
        SceneMeta("t", "s", 0.0, 0, 1, "rusting")  # bad kind
    with pytest.raises(SceneValidationError):
        World(material="MUD")
    with pytest.raises(SceneValidationError):
        World(moisture_saturation=1.5)


# --- round trip ----------------------------------------------------------------


def test_save_load_round_trip(tmp_path):
    scene = make_scene(
        defects=(
            Defect(0, "moisture", "box", "CONCRETE_WET", (400, 0, 0), (100, 500, 500)),
            Defect(1, "honeycomb", "ellipsoid", "CONCRETE_HONEY", (0, 100, -200),
                   (80, 60, 90), (10, 0, 45)),
        ),
        rebar=(Bar(0, 0.0, 0.0, (Segment(-500, 0, 13.5, 16.2), Segment(0, 500, 15, 15))),),
    )
    p = save_scene(scene, tmp_path / "sub" / "scene.json")
    loaded = load_scene(p)
    assert loaded == scene
    assert loaded.to_dict() == scene.to_dict()
    # canonical bytes are stable
    assert p.read_bytes() == scene_json_bytes(scene)


def test_load_rejects_incompatible_schema_version(tmp_path):
    scene = make_scene()
    d = scene.to_dict()
    d["schema_version"] = "9.9.0"
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(d))
    with pytest.raises(SceneValidationError, match="schema_version"):
        load_scene(p)


def test_validate_scene_dict_catches_structural_errors():
    d = make_scene().to_dict()
    validate_scene_dict(d)  # sanity: valid passes
    bad = json.loads(json.dumps(d))
    del bad["meta"]["seed"]
    with pytest.raises(SceneValidationError):
        validate_scene_dict(bad)
    bad2 = json.loads(json.dumps(d))
    bad2["defects"] = [{"defect_id": 0, "type": "crack"}]
    with pytest.raises(SceneValidationError):
        validate_scene_dict(bad2)
    bad3 = json.loads(json.dumps(d))
    bad3["world"]["material"] = "MUD"
    with pytest.raises(SceneValidationError):
        validate_scene_dict(bad3)


# --- schema file ----------------------------------------------------------------


def test_schema_file_in_sync_with_embedded_schema():
    """schemas/scene.schema.json is generated from io.SCENE_SCHEMA."""
    on_disk = json.loads((REPO / "schemas" / "scene.schema.json").read_text())
    assert on_disk == SCENE_SCHEMA
    assert on_disk["$schema"] == "http://json-schema.org/draft-07/schema#"


def test_example_from_contract_validates():
    """The literal example from CONTRACTS.md §3 must pass validation."""
    d = {
        "schema_version": SCHEMA_VERSION,
        "meta": {"trajectory_id": "traj_0001", "scene_id": "traj_0001_t05",
                 "t_days": 730.0, "step_index": 5, "seed": 12345,
                 "degradation_kind": "corrosion", "notes": ""},
        "world": {"block_half_mm": 500.0, "material": "CONCRETE",
                  "moisture_saturation": 0.0, "chloride_front_mm": 32.1},
        "rebar": [
            {"bar_id": 0, "x_mm": -450.0, "y_mm": -450.0,
             "segments": [{"z0_mm": -500.0, "z1_mm": 500.0,
                           "r_steel_mm": 15.0, "r_rust_mm": 15.0}]}
        ],
        "defects": [
            {"defect_id": 0, "type": "delamination", "shape": "box",
             "material": "AIR", "center_mm": [0.0, 0.0, 120.0],
             "half_mm": [400.0, 400.0, 9.0], "rot_deg": [0, 0, 0]}
        ],
    }
    validate_scene_dict(d)
    scene = Scene.from_dict(d)
    assert scene.meta.scene_id == "traj_0001_t05"
    assert scene.world.block_half_mm == BLOCK_HALF_MM
