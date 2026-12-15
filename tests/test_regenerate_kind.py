"""scripts/regenerate_kind.py: one kind is rewritten, everything else is byte-identical."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import yaml

from vega4d.scenes.cli import main as genscenes

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "regenerate_kind.py"


def _sums(d: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in d.iterdir() if p.is_file() and p.name.startswith("traj_")}


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          capture_output=True, text=True)


def test_regenerates_one_kind_and_leaves_the_rest(tmp_path):
    cfg = {"schema_version": "0.1.0",
           "campaign": {"name": "t", "seed": 9, "n_trajectories": 6, "steps_per_trajectory": 3,
                        "t_span_days": 3650,
                        "degradation_kinds": ["moisture", "honeycomb_static", "healthy"]}}
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(cfg))
    scenes, labels, backup = tmp_path / "scenes", tmp_path / "labels", tmp_path / "backup"
    assert genscenes(["--config", str(tmp_path / "c.yaml"), "--out", str(scenes)]) == 0
    good = _sums(scenes)
    # an "old" honeycomb scene: a moving wet box in the last state of traj_0002
    victim = scenes / "traj_0002_t02.json"
    d = json.loads(victim.read_text())
    d["defects"].insert(0, {"defect_id": 7, "type": "moisture", "shape": "box",
                            "material": "CONCRETE_WET", "center_mm": [0, 400, 0],
                            "half_mm": [500, 100, 500], "rot_deg": [0, 0, 0]})
    victim.write_text(json.dumps(d))
    tampered = victim.read_bytes()

    common = ["--scenes", scenes, "--kind", "honeycomb_static", "--labels", labels,
              "--backup", backup, "--reason", "test", "--date", "2026-12-15"]
    dry = _run(*common, "--dry-run")
    assert dry.returncode == 0 and "2 trajectories" in dry.stdout and not backup.exists()
    r = _run(*common)
    assert r.returncode == 0, r.stderr
    after = _sums(scenes)
    gt_like = {k for k in good if k.endswith(".json") or k.endswith("_gt.npz")}
    assert {k: after[k] for k in gt_like} == {k: good[k] for k in gt_like}   # victim restored
    assert (backup / "traj_0002_t02.json").read_bytes() == tampered           # old file kept
    summary = json.loads((backup / "regeneration_summary.json").read_text())
    assert summary["files_of_other_kinds_changed"] == 0
    assert summary["files_of_kind"] == 12 and summary["files_of_other_kinds"] == 24
    assert summary["files_of_kind_changed"] >= 1
    man = json.loads((scenes / "campaign_manifest.json").read_text())
    reg = man["regenerations"][0]
    assert reg["kind"] == "honeycomb_static" and reg["trajectory_ids"] == ["traj_0002", "traj_0005"]
    assert "secondary_moisture_prob" not in man["config_snapshot"]["degradation"]["honeycomb"]
    assert (labels / "traj_0002_t02_gtx.npz").exists()
    # a second run must not overwrite the backup
    again = _run(*common)
    assert again.returncode == 1 and "already holds a backup" in again.stderr
