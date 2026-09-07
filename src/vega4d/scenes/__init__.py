"""vega4d.scenes — degradation scene model, geometry queries, kinetics,
trajectory generation and the ``vega4d-genscenes`` CLI (contract §3, §4, §7).

Public API:
    Scene, SceneMeta, World, Bar, Segment, Defect, default_rebar_cage
    save_scene, load_scene, validate_scene_dict, SCENE_SCHEMA
    material_at, material_ids_at, class_ids_at, voxelize, MATERIAL_IDS
    generate_trajectory, write_trajectory, TRAJECTORY_KINDS
    degradation (kinetics module)
"""

from vega4d.scenes.model import (  # noqa: F401
    Bar,
    Defect,
    DEFECT_SHAPES,
    DEFECT_TYPES,
    MATERIALS,
    Scene,
    SceneMeta,
    SceneValidationError,
    Segment,
    World,
    default_rebar_cage,
)
from vega4d.scenes.io import (  # noqa: F401
    SCENE_SCHEMA,
    load_scene,
    save_scene,
    scene_json_bytes,
    validate_scene_dict,
)
from vega4d.scenes.geometry import (  # noqa: F401
    CLASS_IDS,
    MATERIAL_IDS,
    MATERIAL_NAMES,
    class_ids_at,
    material_at,
    material_ids_at,
    voxelize,
)
from vega4d.scenes.trajectories import (  # noqa: F401
    DEFAULT_PARAMS,
    TRAJECTORY_KINDS,
    generate_trajectory,
    load_degradation_defaults,
    trajectory_ground_truth,
    write_trajectory,
)

__all__ = [
    "Bar", "Defect", "DEFECT_SHAPES", "DEFECT_TYPES", "MATERIALS",
    "Scene", "SceneMeta", "SceneValidationError", "Segment", "World",
    "default_rebar_cage",
    "SCENE_SCHEMA", "load_scene", "save_scene", "scene_json_bytes",
    "validate_scene_dict",
    "CLASS_IDS", "MATERIAL_IDS", "MATERIAL_NAMES",
    "class_ids_at", "material_at", "material_ids_at", "voxelize",
    "DEFAULT_PARAMS", "TRAJECTORY_KINDS", "generate_trajectory",
    "load_degradation_defaults", "trajectory_ground_truth", "write_trajectory",
]
