"""Scene JSON serialization (contract §3) and schema validation.

``SCENE_SCHEMA`` is the single source of truth; ``schemas/scene.schema.json``
in the repository is generated from it (see :func:`write_schema_file`; a unit
test keeps the two in sync). Validation uses ``jsonschema`` when it happens
to be installed, but ALWAYS runs the hand-rolled structural check, so the
package has no hard dependency on jsonschema (contract §11 dependency list).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from vega4d import SCHEMA_VERSION
from vega4d.scenes.model import (
    DEFECT_SHAPES,
    DEFECT_TYPES,
    MATERIALS,
    Scene,
    SceneValidationError,
)

_MATERIAL_ENUM = sorted(MATERIALS)
_TYPE_ENUM = sorted(DEFECT_TYPES)
_SHAPE_ENUM = sorted(DEFECT_SHAPES)

_VEC3 = {
    "type": "array",
    "items": {"type": "number"},
    "minItems": 3,
    "maxItems": 3,
}

#: JSON Schema draft-07 for scene files (contract §3).
SCENE_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "$id": "https://vega4d.example/schemas/scene.schema.json",
    "title": "Vega-4D scene",
    "description": (
        "One degradation state of the 1 m^3 reinforced-concrete block at a "
        "given time step (contract section 3). Units: mm, days."
    ),
    "type": "object",
    "required": ["schema_version", "meta", "world", "rebar", "defects"],
    "additionalProperties": False,
    "properties": {
        "schema_version": {"type": "string", "pattern": r"^\d+\.\d+\.\d+$"},
        "meta": {
            "type": "object",
            "required": [
                "trajectory_id",
                "scene_id",
                "t_days",
                "step_index",
                "seed",
                "degradation_kind",
            ],
            "additionalProperties": False,
            "properties": {
                "trajectory_id": {"type": "string"},
                "scene_id": {"type": "string"},
                "t_days": {"type": "number", "minimum": 0},
                "step_index": {"type": "integer", "minimum": 0},
                "seed": {"type": "integer"},
                "degradation_kind": {
                    "type": "string",
                    "enum": [
                        "corrosion",
                        "crack",
                        "delamination",
                        "healthy",
                        "honeycomb_static",
                        "moisture",
                    ],
                },
                "notes": {"type": "string"},
            },
        },
        "world": {
            "type": "object",
            "required": ["block_half_mm", "material"],
            "additionalProperties": False,
            "properties": {
                "block_half_mm": {"type": "number", "exclusiveMinimum": 0},
                "material": {"type": "string", "enum": _MATERIAL_ENUM},
                "moisture_saturation": {"type": "number", "minimum": 0, "maximum": 1},
                "chloride_front_mm": {"type": "number", "minimum": 0},
            },
        },
        "rebar": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["bar_id", "x_mm", "y_mm", "segments"],
                "additionalProperties": False,
                "properties": {
                    "bar_id": {"type": "integer", "minimum": 0},
                    "x_mm": {"type": "number"},
                    "y_mm": {"type": "number"},
                    "segments": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "required": ["z0_mm", "z1_mm", "r_steel_mm", "r_rust_mm"],
                            "additionalProperties": False,
                            "properties": {
                                "z0_mm": {"type": "number"},
                                "z1_mm": {"type": "number"},
                                "r_steel_mm": {"type": "number", "minimum": 0},
                                "r_rust_mm": {"type": "number", "minimum": 0},
                            },
                        },
                    },
                },
            },
        },
        "defects": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "defect_id",
                    "type",
                    "shape",
                    "material",
                    "center_mm",
                    "half_mm",
                ],
                "additionalProperties": False,
                "properties": {
                    "defect_id": {"type": "integer", "minimum": 0},
                    "type": {"type": "string", "enum": _TYPE_ENUM},
                    "shape": {"type": "string", "enum": _SHAPE_ENUM},
                    "material": {"type": "string", "enum": _MATERIAL_ENUM},
                    "center_mm": _VEC3,
                    "half_mm": {
                        "type": "array",
                        "items": {"type": "number", "exclusiveMinimum": 0},
                        "minItems": 3,
                        "maxItems": 3,
                    },
                    "rot_deg": _VEC3,
                },
            },
        },
    },
}


def write_schema_file(path: str | Path) -> Path:
    """Write ``SCENE_SCHEMA`` as pretty JSON (used to generate
    schemas/scene.schema.json; a test asserts the repo file is in sync)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(SCENE_SCHEMA, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return p


def _structural_check(d: Mapping[str, Any]) -> None:
    """Hand-rolled schema check (always runs; no jsonschema dependency)."""

    def fail(msg: str) -> None:
        raise SceneValidationError(f"scene dict invalid: {msg}")

    if not isinstance(d, Mapping):
        fail("top level must be an object")
    for key in ("schema_version", "meta", "world", "rebar", "defects"):
        if key not in d:
            fail(f"missing required key {key!r}")
    if not isinstance(d["schema_version"], str):
        fail("schema_version must be a string")

    meta = d["meta"]
    if not isinstance(meta, Mapping):
        fail("meta must be an object")
    for key, typ in (
        ("trajectory_id", str),
        ("scene_id", str),
        ("t_days", (int, float)),
        ("step_index", int),
        ("seed", int),
        ("degradation_kind", str),
    ):
        if key not in meta:
            fail(f"meta missing {key!r}")
        if not isinstance(meta[key], typ) or isinstance(meta[key], bool):
            fail(f"meta.{key} has wrong type {type(meta[key]).__name__}")

    world = d["world"]
    if not isinstance(world, Mapping):
        fail("world must be an object")
    for key in ("block_half_mm", "material"):
        if key not in world:
            fail(f"world missing {key!r}")
    if world["material"] not in MATERIALS:
        fail(f"world.material {world['material']!r} not allowed")

    if not isinstance(d["rebar"], list):
        fail("rebar must be an array")
    for b in d["rebar"]:
        for key in ("bar_id", "x_mm", "y_mm", "segments"):
            if key not in b:
                fail(f"bar missing {key!r}")
        if not isinstance(b["segments"], list) or not b["segments"]:
            fail(f"bar {b.get('bar_id')}: segments must be a non-empty array")
        for s in b["segments"]:
            for key in ("z0_mm", "z1_mm", "r_steel_mm", "r_rust_mm"):
                if key not in s:
                    fail(f"segment missing {key!r}")
                if not isinstance(s[key], (int, float)) or isinstance(s[key], bool):
                    fail(f"segment.{key} must be a number")

    if not isinstance(d["defects"], list):
        fail("defects must be an array")
    for x in d["defects"]:
        for key in ("defect_id", "type", "shape", "material", "center_mm", "half_mm"):
            if key not in x:
                fail(f"defect missing {key!r}")
        if x["type"] not in DEFECT_TYPES:
            fail(f"defect.type {x['type']!r} not allowed")
        if x["shape"] not in DEFECT_SHAPES:
            fail(f"defect.shape {x['shape']!r} not allowed")
        if x["material"] not in MATERIALS:
            fail(f"defect.material {x['material']!r} not allowed")
        for key in ("center_mm", "half_mm") + (("rot_deg",) if "rot_deg" in x else ()):
            v = x[key]
            if not isinstance(v, list) or len(v) != 3 or not all(
                isinstance(c, (int, float)) and not isinstance(c, bool) for c in v
            ):
                fail(f"defect.{key} must be an array of 3 numbers")


def validate_scene_dict(d: Mapping[str, Any]) -> None:
    """Validate a raw scene dict against contract §3.

    Always runs the structural check; additionally runs full JSON-Schema
    validation via ``jsonschema`` if that package is importable (it is NOT a
    declared dependency of vega4d). Raises :class:`SceneValidationError`.
    """
    _structural_check(d)
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return
    try:
        jsonschema.validate(instance=d, schema=SCENE_SCHEMA)
    except jsonschema.ValidationError as exc:  # pragma: no cover - mirrors structural check
        raise SceneValidationError(f"jsonschema validation failed: {exc.message}") from exc


def scene_json_bytes(scene: Scene) -> bytes:
    """Canonical, deterministic JSON encoding (same scene -> same bytes)."""
    return (json.dumps(scene.to_dict(), indent=2, sort_keys=False) + "\n").encode("utf-8")


def save_scene(scene: Scene, path: str | Path) -> Path:
    """Write a scene to ``path`` as canonical JSON. Creates parent dirs."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    d = scene.to_dict()
    validate_scene_dict(d)
    p.write_bytes(scene_json_bytes(scene))
    return p


def load_scene(path: str | Path) -> Scene:
    """Read a scene JSON, check schema_version compatibility, validate and
    return a :class:`Scene`.

    Compatibility rule: major.minor of the file's schema_version must equal
    this package's SCHEMA_VERSION major.minor (patch may differ).
    """
    p = Path(path)
    d = json.loads(p.read_text(encoding="utf-8"))
    ver = d.get("schema_version")
    if not isinstance(ver, str):
        raise SceneValidationError(f"{p}: missing schema_version")
    if ver.split(".")[:2] != SCHEMA_VERSION.split(".")[:2]:
        raise SceneValidationError(
            f"{p}: schema_version {ver!r} incompatible with {SCHEMA_VERSION!r}"
        )
    validate_scene_dict(d)
    return Scene.from_dict(d)
