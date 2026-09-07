"""Scene data model for Vega-4D (contract §3).

Frozen dataclasses mirroring ``schemas/scene.schema.json`` exactly. All
lengths in mm, times in days. Coordinate system: right-handed, z vertical
(up), origin at the center of the 1 m³ concrete block.

Validation performed at construction time:
  * per-bar ``segments`` partition [-BLOCK_HALF_MM, +BLOCK_HALF_MM] with no
    gaps/overlaps (tolerance ``PARTITION_TOL_MM``);
  * ``r_rust_mm >= r_steel_mm >= 0`` on every segment;
  * defect ``type`` / ``shape`` / ``material`` restricted to the contract
    (§2, §3) allowed sets.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from vega4d import BLOCK_HALF_MM, SCHEMA_VERSION

# --- Allowed sets (contract §2 / §3) ---------------------------------------

MATERIALS: frozenset[str] = frozenset(
    {"AIR", "CONCRETE", "CONCRETE_WET", "STEEL", "RUST", "WATER", "CONCRETE_HONEY"}
)
DEFECT_TYPES: frozenset[str] = frozenset(
    {"honeycomb", "shear", "corrosion_void", "delamination", "crack", "moisture"}
)
DEFECT_SHAPES: frozenset[str] = frozenset({"box", "ellipsoid"})
DEGRADATION_KINDS: frozenset[str] = frozenset(
    {"corrosion", "delamination", "crack", "moisture", "honeycomb_static", "healthy"}
)

#: Tolerance used when checking that segments tile the bar exactly (mm).
PARTITION_TOL_MM = 1e-6


class SceneValidationError(ValueError):
    """Raised when a scene (or component) violates contract §3."""


def _as_float3(v: Iterable[float], name: str) -> tuple[float, float, float]:
    t = tuple(float(x) for x in v)
    if len(t) != 3:
        raise SceneValidationError(f"{name} must have exactly 3 components, got {len(t)}")
    return t  # type: ignore[return-value]


# --- Components -------------------------------------------------------------


@dataclass(frozen=True)
class SceneMeta:
    """Bookkeeping for one (trajectory, time-step) scene."""

    trajectory_id: str
    scene_id: str
    t_days: float
    step_index: int
    seed: int
    degradation_kind: str
    notes: str = ""

    def __post_init__(self) -> None:
        if self.degradation_kind not in DEGRADATION_KINDS:
            raise SceneValidationError(
                f"degradation_kind {self.degradation_kind!r} not in {sorted(DEGRADATION_KINDS)}"
            )
        if self.t_days < 0:
            raise SceneValidationError(f"t_days must be >= 0, got {self.t_days}")
        if self.step_index < 0:
            raise SceneValidationError(f"step_index must be >= 0, got {self.step_index}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "trajectory_id": self.trajectory_id,
            "scene_id": self.scene_id,
            "t_days": float(self.t_days),
            "step_index": int(self.step_index),
            "seed": int(self.seed),
            "degradation_kind": self.degradation_kind,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "SceneMeta":
        return cls(
            trajectory_id=str(d["trajectory_id"]),
            scene_id=str(d["scene_id"]),
            t_days=float(d["t_days"]),
            step_index=int(d["step_index"]),
            seed=int(d["seed"]),
            degradation_kind=str(d["degradation_kind"]),
            notes=str(d.get("notes", "")),
        )


@dataclass(frozen=True)
class World:
    """The concrete block. ``material`` is the bulk medium outside all
    higher-priority primitives (contract §3 priority rules). Moisture ingress
    is represented by ``moisture`` defect prims; ``moisture_saturation`` and
    ``chloride_front_mm`` are scalar summary fields used by kinetics and QC,
    they do NOT alter geometry lookups."""

    block_half_mm: float = BLOCK_HALF_MM
    material: str = "CONCRETE"
    moisture_saturation: float = 0.0
    chloride_front_mm: float = 0.0

    def __post_init__(self) -> None:
        if self.material not in MATERIALS:
            raise SceneValidationError(f"world material {self.material!r} not in {sorted(MATERIALS)}")
        if self.block_half_mm <= 0:
            raise SceneValidationError("block_half_mm must be > 0")
        if not (0.0 <= self.moisture_saturation <= 1.0):
            raise SceneValidationError("moisture_saturation must be in [0, 1]")
        if self.chloride_front_mm < 0:
            raise SceneValidationError("chloride_front_mm must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        return {
            "block_half_mm": float(self.block_half_mm),
            "material": self.material,
            "moisture_saturation": float(self.moisture_saturation),
            "chloride_front_mm": float(self.chloride_front_mm),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "World":
        return cls(
            block_half_mm=float(d.get("block_half_mm", BLOCK_HALF_MM)),
            material=str(d.get("material", "CONCRETE")),
            moisture_saturation=float(d.get("moisture_saturation", 0.0)),
            chloride_front_mm=float(d.get("chloride_front_mm", 0.0)),
        )


@dataclass(frozen=True)
class Segment:
    """Axial slice of a rebar: z in [z0_mm, z1_mm), steel core radius
    ``r_steel_mm``, rust outer radius ``r_rust_mm`` (annulus is RUST)."""

    z0_mm: float
    z1_mm: float
    r_steel_mm: float
    r_rust_mm: float

    def __post_init__(self) -> None:
        if not self.z1_mm > self.z0_mm:
            raise SceneValidationError(f"segment requires z1 > z0, got [{self.z0_mm}, {self.z1_mm}]")
        if self.r_steel_mm < 0:
            raise SceneValidationError(f"r_steel_mm must be >= 0, got {self.r_steel_mm}")
        if self.r_rust_mm < self.r_steel_mm - 1e-12:
            raise SceneValidationError(
                f"r_rust_mm ({self.r_rust_mm}) must be >= r_steel_mm ({self.r_steel_mm})"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "z0_mm": float(self.z0_mm),
            "z1_mm": float(self.z1_mm),
            "r_steel_mm": float(self.r_steel_mm),
            "r_rust_mm": float(self.r_rust_mm),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Segment":
        return cls(
            z0_mm=float(d["z0_mm"]),
            z1_mm=float(d["z1_mm"]),
            r_steel_mm=float(d["r_steel_mm"]),
            r_rust_mm=float(d["r_rust_mm"]),
        )


@dataclass(frozen=True)
class Bar:
    """One vertical rebar (axis parallel to z) at (x_mm, y_mm)."""

    bar_id: int
    x_mm: float
    y_mm: float
    segments: tuple[Segment, ...]

    def __post_init__(self) -> None:
        segs = tuple(self.segments)
        object.__setattr__(self, "segments", segs)
        if not segs:
            raise SceneValidationError(f"bar {self.bar_id}: needs at least one segment")
        # Contract §3: segments partition [-500, 500] with no gaps/overlaps.
        ordered = sorted(segs, key=lambda s: s.z0_mm)
        if abs(ordered[0].z0_mm - (-BLOCK_HALF_MM)) > PARTITION_TOL_MM:
            raise SceneValidationError(
                f"bar {self.bar_id}: segments must start at {-BLOCK_HALF_MM}, got {ordered[0].z0_mm}"
            )
        if abs(ordered[-1].z1_mm - BLOCK_HALF_MM) > PARTITION_TOL_MM:
            raise SceneValidationError(
                f"bar {self.bar_id}: segments must end at {BLOCK_HALF_MM}, got {ordered[-1].z1_mm}"
            )
        for a, b in zip(ordered, ordered[1:]):
            if abs(b.z0_mm - a.z1_mm) > PARTITION_TOL_MM:
                kind = "gap" if b.z0_mm > a.z1_mm else "overlap"
                raise SceneValidationError(
                    f"bar {self.bar_id}: segment {kind} between z={a.z1_mm} and z={b.z0_mm}"
                )

    def segment_at(self, z_mm: float) -> Segment:
        """Segment containing z (half-open [z0, z1); the last segment also
        owns its upper edge z1 == +block_half)."""
        for s in self.segments:
            if s.z0_mm <= z_mm < s.z1_mm:
                return s
        last = max(self.segments, key=lambda s: s.z1_mm)
        if abs(z_mm - last.z1_mm) <= PARTITION_TOL_MM:
            return last
        raise SceneValidationError(f"bar {self.bar_id}: z={z_mm} outside [-500, 500]")

    def to_dict(self) -> dict[str, Any]:
        return {
            "bar_id": int(self.bar_id),
            "x_mm": float(self.x_mm),
            "y_mm": float(self.y_mm),
            "segments": [s.to_dict() for s in sorted(self.segments, key=lambda s: s.z0_mm)],
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Bar":
        return cls(
            bar_id=int(d["bar_id"]),
            x_mm=float(d["x_mm"]),
            y_mm=float(d["y_mm"]),
            segments=tuple(Segment.from_dict(s) for s in d["segments"]),
        )


@dataclass(frozen=True)
class Defect:
    """Defect primitive: axis-aligned ``box`` or ``ellipsoid``, optionally
    rotated by extrinsic Euler angles ``rot_deg`` = (rx, ry, rz) applied as
    Rz(rz) @ Ry(ry) @ Rx(rx) about the primitive center (full 3-D rotation is
    implemented in geometry.py for both shapes)."""

    defect_id: int
    type: str
    shape: str
    material: str
    center_mm: tuple[float, float, float]
    half_mm: tuple[float, float, float]
    rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        if self.type not in DEFECT_TYPES:
            raise SceneValidationError(f"defect type {self.type!r} not in {sorted(DEFECT_TYPES)}")
        if self.shape not in DEFECT_SHAPES:
            raise SceneValidationError(f"defect shape {self.shape!r} not in {sorted(DEFECT_SHAPES)}")
        if self.material not in MATERIALS:
            raise SceneValidationError(f"defect material {self.material!r} not in {sorted(MATERIALS)}")
        object.__setattr__(self, "center_mm", _as_float3(self.center_mm, "center_mm"))
        object.__setattr__(self, "half_mm", _as_float3(self.half_mm, "half_mm"))
        object.__setattr__(self, "rot_deg", _as_float3(self.rot_deg, "rot_deg"))
        if any(h <= 0 for h in self.half_mm):
            raise SceneValidationError(f"defect half_mm must be > 0, got {self.half_mm}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "defect_id": int(self.defect_id),
            "type": self.type,
            "shape": self.shape,
            "material": self.material,
            "center_mm": [float(v) for v in self.center_mm],
            "half_mm": [float(v) for v in self.half_mm],
            "rot_deg": [float(v) for v in self.rot_deg],
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Defect":
        return cls(
            defect_id=int(d["defect_id"]),
            type=str(d["type"]),
            shape=str(d["shape"]),
            material=str(d["material"]),
            center_mm=_as_float3(d["center_mm"], "center_mm"),
            half_mm=_as_float3(d["half_mm"], "half_mm"),
            rot_deg=_as_float3(d.get("rot_deg", (0.0, 0.0, 0.0)), "rot_deg"),
        )


@dataclass(frozen=True)
class Scene:
    """One degradation state of the block at a given time.

    Geometry priority (contract §3, innermost wins):
    STEEL core > RUST annulus > defect prims (later prims override earlier)
    > world material.
    """

    meta: SceneMeta
    world: World = field(default_factory=World)
    rebar: tuple[Bar, ...] = ()
    defects: tuple[Defect, ...] = ()
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "rebar", tuple(self.rebar))
        object.__setattr__(self, "defects", tuple(self.defects))
        ids = [b.bar_id for b in self.rebar]
        if len(set(ids)) != len(ids):
            raise SceneValidationError("duplicate bar_id in rebar list")
        dids = [d.defect_id for d in self.defects]
        if len(set(dids)) != len(dids):
            raise SceneValidationError("duplicate defect_id in defects list")

    # geometry API (implemented in geometry.py; method kept here for
    # ergonomic access — Agent C calls scene.material_at(...)).
    def material_at(self, x_mm: float, y_mm: float, z_mm: float) -> str:
        from vega4d.scenes import geometry

        return geometry.material_at(self, x_mm, y_mm, z_mm)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "meta": self.meta.to_dict(),
            "world": self.world.to_dict(),
            "rebar": [b.to_dict() for b in self.rebar],
            "defects": [d.to_dict() for d in self.defects],
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Scene":
        return cls(
            schema_version=str(d.get("schema_version", SCHEMA_VERSION)),
            meta=SceneMeta.from_dict(d["meta"]),
            world=World.from_dict(d.get("world", {})),
            rebar=tuple(Bar.from_dict(b) for b in d.get("rebar", [])),
            defects=tuple(Defect.from_dict(x) for x in d.get("defects", [])),
        )


def default_rebar_cage(r_mm: float | None = None) -> tuple[Bar, ...]:
    """Pristine 7×7 cage per contract §1: bar centers at
    x,y ∈ {-450,...,+450} mm, one full-height segment each, r_steel = r_rust
    = nominal radius (no rust annulus yet). bar_id = ix*7 + iy."""
    from vega4d import REBAR_R_MM, REBAR_XY_MM

    r = REBAR_R_MM if r_mm is None else float(r_mm)
    bars = []
    for ix, x in enumerate(REBAR_XY_MM):
        for iy, y in enumerate(REBAR_XY_MM):
            bars.append(
                Bar(
                    bar_id=ix * len(REBAR_XY_MM) + iy,
                    x_mm=float(x),
                    y_mm=float(y),
                    segments=(
                        Segment(z0_mm=-BLOCK_HALF_MM, z1_mm=BLOCK_HALF_MM,
                                r_steel_mm=r, r_rust_mm=r),
                    ),
                )
            )
    return tuple(bars)
