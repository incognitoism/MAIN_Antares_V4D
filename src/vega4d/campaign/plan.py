"""Campaign YAML -> ordered window tasks (CONTRACTS section 12).

A campaign is a list of blocks in priority order. A block names scenes
(explicit ``scenes:`` ids, or ``trajectories:`` x ``states:`` of a scene
manifest), the windows per scene and the primaries per window, and may
override the engine settings. Tasks are unique per (tag, scene, window):
two blocks that ask for the same window of the same scene under the same
physics share one simulation.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import yaml

__all__ = ["Task", "Block", "Plan", "load_plan", "window_seed", "physics_tag"]

G4_DEFAULTS = {"binary": "sim/build/vega4d_sim", "physics": "FTFP_BERT", "cut_mm": 0.1,
               "em_option": 0, "env_script": None}


def window_seed(campaign_seed: int, scene_id: str, window: int) -> int:
    """Deterministic per-window seed from (campaign seed, scene, window).

    The scene id carries trajectory and state (``traj_0002_t04``), so this is
    the seed "from trajectory, state, window". 31-bit, never 0."""
    ss = np.random.SeedSequence([int(campaign_seed), zlib.crc32(scene_id.encode()), int(window)])
    return int(ss.generate_state(1)[0] & 0x7FFFFFFF) or 1


#: Geant4 generators with candidates != tracked primaries (contract §5, schema 0.2.0).
TARGETED_TAGS = {"gaisser_targeted": "_tgt", "gaisser_targeted_open": "_tgtopen"}


def physics_tag(engine: str, g4: dict[str, Any]) -> str:
    if engine == "fastsim":
        return "fastsim"
    tag = f"g4_cut{float(g4['cut_mm']):g}_em{int(g4['em_option'])}"
    if g4.get("physics", "FTFP_BERT") != "FTFP_BERT":
        tag += f"_{g4['physics']}"
    # a targeted run is a different sample of the same scene: its own tag, so its
    # windows never collide with untargeted ones under the same root
    gen = str(g4.get("generator", "gaisser_plane"))
    if gen != "gaisser_plane":
        if gen not in TARGETED_TAGS:
            raise ValueError(f"geant4 generator '{gen}' is not supported by the campaign runner "
                             f"(gaisser_plane, {', '.join(TARGETED_TAGS)})")
        tag += TARGETED_TAGS[gen]
    return tag


@dataclass(frozen=True)
class Task:
    block: str
    tag: str
    engine: str
    scene_id: str
    scene_path: str
    window: int
    n_muons: int
    seed: int
    campaign_seed: int
    keep_hits: float
    relative_speed: float
    g4: tuple = ()              # sorted (key, value) pairs of the Geant4 settings

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.tag, self.scene_id, self.window)

    @property
    def name(self) -> str:
        return f"{self.scene_id}_w{self.window:03d}"


@dataclass
class Block:
    name: str
    tag: str
    engine: str
    scenes_dir: Path
    labels_dir: Path | None
    windows: int
    n_muons: int
    keep_hits: float
    relative_speed: float
    g4: dict[str, Any]
    #: trajectory_id -> [(step_index, scene_id, t_days)], in time order
    groups: dict[str, list[tuple[int, str, float | None]]] = field(default_factory=dict)
    scene_order: list[str] = field(default_factory=list)
    is_trajectory: bool = True
    manifest: Path | None = None


@dataclass
class Plan:
    name: str
    seed: int
    root: Path
    features: dict[str, float]
    blocks: list[Block]
    tasks: list[Task]              # unique, in execution order
    config: dict[str, Any]

    def tasks_of(self, block: Block) -> list[tuple[str, int]]:
        return [(sid, w) for sid in block.scene_order for w in range(block.windows)]

    def to_json(self) -> str:
        return json.dumps({
            "name": self.name, "seed": self.seed, "root": str(self.root),
            "features": self.features,
            "blocks": [{"name": b.name, "tag": b.tag, "engine": b.engine,
                        "windows": b.windows, "n_muons": b.n_muons,
                        "keep_hits": b.keep_hits, "relative_speed": b.relative_speed,
                        "g4": b.g4, "scenes": b.scene_order} for b in self.blocks],
            "tasks": [asdict(t) for t in self.tasks]}, indent=1)


def _manifest_index(scenes_dir: Path, labels_dir: Path | None,
                    manifest: Path | None = None) -> dict[str, dict]:
    man = json.loads((manifest or scenes_dir / "campaign_manifest.json").read_text())
    out = {tr["trajectory_id"]: dict(tr) for tr in man["trajectories"]}
    if labels_dir and (labels_dir / "labels_manifest.json").exists():
        for tr in json.loads((labels_dir / "labels_manifest.json").read_text())["trajectories"]:
            out.setdefault(tr["trajectory_id"], {}).update(
                {k: v for k, v in tr.items() if k != "scenes"})
    return out


def load_plan(path: str | Path, base_dir: str | Path | None = None,
              overrides: dict[str, Any] | None = None) -> Plan:
    """Read a campaign YAML. Relative paths are resolved against ``base_dir``
    (default: the current directory, i.e. the repo root)."""
    cfg = yaml.safe_load(Path(path).read_text())
    return plan_from_config(cfg, base_dir, overrides, name=Path(path).stem)


def plan_from_config(cfg: dict[str, Any], base_dir: str | Path | None = None,
                     overrides: dict[str, Any] | None = None, name: str = "campaign") -> Plan:
    """``overrides``: ``keep_hits`` (default for blocks that do not set it),
    ``root`` (output root)."""
    overrides = overrides or {}
    cfg = dict(cfg)
    cfg["output"] = dict(cfg.get("output") or {})
    if overrides.get("keep_hits") is not None:
        cfg["output"]["keep_hits"] = float(overrides["keep_hits"])
    if overrides.get("root"):
        cfg["output"]["root"] = str(overrides["root"])
    base = Path(base_dir) if base_dir is not None else Path.cwd()

    def rel(p) -> Path:
        p = Path(p)
        return p if p.is_absolute() else base / p

    camp = cfg.get("campaign", {})
    seed = int(camp.get("seed", 0))
    out = cfg.get("output", {})
    default_engine = cfg.get("engine", "geant4")
    g4_default = dict(G4_DEFAULTS, **(cfg.get("geant4") or {}))
    feats = {"secondary_ekin_min_mev": 1.0, "photon_conversion_prob": 0.0}
    feats.update({k: float(v) for k, v in (cfg.get("features") or {}).items() if k in feats})
    win = cfg.get("windows", {})

    blocks: list[Block] = []
    tasks: list[Task] = []
    seen: dict[tuple, Task] = {}
    resolved_states: dict[str, list[int]] = {}
    for spec in cfg.get("blocks", []):
        engine = spec.get("engine", default_engine)
        g4 = dict(g4_default, **(spec.get("geant4") or {}))
        gen_type = str((cfg.get("generator") or {}).get("type", "gaisser_plane"))
        if engine == "geant4" and gen_type in TARGETED_TAGS:
            g4.setdefault("generator", gen_type)        # muons_per_window then counts candidates
        tag = physics_tag(engine, g4)
        scenes_dir = rel(spec.get("scenes_dir", cfg.get("paths", {}).get("scenes", "data/scenes")))
        labels = spec.get("labels_dir", cfg.get("paths", {}).get("labels"))
        labels_dir = rel(labels) if labels else None
        b = Block(
            name=str(spec["name"]), tag=tag, engine=engine, scenes_dir=scenes_dir,
            labels_dir=labels_dir,
            windows=int(spec.get("windows", win.get("per_step", 1))),
            n_muons=int(float(spec.get("muons_per_window", win.get("muons_per_window", 0)))),
            keep_hits=float(spec.get("keep_hits", out.get("keep_hits", 0.0))),
            relative_speed=float(spec.get("relative_speed", 1.0)), g4=g4)
        if b.n_muons <= 0 or b.windows <= 0:
            raise ValueError(f"block {b.name}: windows and muons_per_window must be positive")

        if "scenes" in spec:                       # explicit scene ids, one group per scene
            b.is_trajectory = False
            for sid in spec["scenes"]:
                tid = sid.rsplit("_t", 1)[0]
                b.groups.setdefault(tid, []).append((0, sid, None))
                b.scene_order.append(sid)
        else:
            b.manifest = rel(spec["manifest"]) if spec.get("manifest") else None
            index = _manifest_index(scenes_dir, labels_dir,
                                    rel(spec["manifest"]) if spec.get("manifest") else None)
            if spec.get("trajectories", "all") == "all":
                spec = dict(spec, trajectories=list(index))
            states_spec = spec.get("states", "all")
            if "states_from" in spec:
                states_spec = resolved_states[spec["states_from"]]
            per_traj: dict[str, list[tuple[int, str, float | None]]] = {}
            for tid in spec["trajectories"]:
                tr = index[tid]
                by_step = {int(e["step_index"]): e for e in tr["scenes"]}
                if states_spec == "all":
                    steps = sorted(by_step)
                else:
                    steps = []
                    for s in states_spec:
                        if s == "onset":
                            if tr.get("onset_step") is None:
                                raise ValueError(f"block {b.name}: {tid} has no onset step")
                            s = tr["onset_step"]
                        steps.append(int(s))
                    steps = sorted(set(steps))
                resolved_states.setdefault(b.name, steps)
                per_traj[tid] = [(s, by_step[s]["scene_id"], float(by_step[s]["t_days"]))
                                 for s in steps]
            b.groups = per_traj
            last = list(spec.get("last", []))
            first = [t for t in spec["trajectories"] if t not in last]
            if spec.get("order", "state_major") == "state_major":
                # state by state across the trajectories, so a run cut short
                # holds every kind to the same state; `last:` trajectories follow
                all_steps = sorted({s for t in first for s, _, _ in per_traj[t]})
                for s in all_steps:
                    for t in first:
                        b.scene_order += [sid for st, sid, _ in per_traj[t] if st == s]
            else:
                for t in first:
                    b.scene_order += [sid for _, sid, _ in per_traj[t]]
            for t in last:
                b.scene_order += [sid for _, sid, _ in per_traj[t]]

        for sid in b.scene_order:
            scene_path = scenes_dir / f"{sid}.json"
            if not scene_path.is_file():
                raise FileNotFoundError(f"block {b.name}: scene file not found: {scene_path}")
            for w in range(b.windows):
                t = Task(block=b.name, tag=tag, engine=engine, scene_id=sid,
                         scene_path=str(scene_path), window=w, n_muons=b.n_muons,
                         seed=window_seed(seed, sid, w), campaign_seed=seed,
                         keep_hits=b.keep_hits, relative_speed=b.relative_speed,
                         g4=tuple(sorted((k, v) for k, v in g4.items())))
                prev = seen.get(t.key)
                if prev is None:
                    seen[t.key] = t
                    tasks.append(t)
                elif prev.n_muons != t.n_muons:
                    raise ValueError(
                        f"blocks {prev.block} and {b.name} both want {t.name} under {tag} "
                        f"with different muons_per_window ({prev.n_muons} vs {t.n_muons})")
        blocks.append(b)

    return Plan(name=str(camp.get("name", name)), seed=seed,
                root=rel(out.get("root", "data/campaign")), features=feats,
                blocks=blocks, tasks=tasks, config=cfg)
