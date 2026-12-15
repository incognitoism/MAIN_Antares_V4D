"""Tests for the AWS/Docker deployment path (no AWS calls, no Docker).

The October 2026 audit found that nothing covered this path: the submitter
could not read the manifest vega4d-genscenes writes, the IAM template was not
attachable, retries re-ran deterministic failures, and nothing checked that
every submitted window came back. Each of those now has a test here.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


submit = _load("vega4d_submit_campaign", "aws/submit_campaign.py")
fetch = _load("vega4d_fetch_results", "aws/fetch_results.py")
render = _load("vega4d_render_iam_policy", "aws/render_iam_policy.py")


# --------------------------------------------------------------------------- manifest

def _nested_manifest(tmp_path: Path, n_traj: int = 2, n_steps: int = 3) -> Path:
    trajs = []
    for t in range(n_traj):
        scenes = []
        for s in range(n_steps):
            sid = f"traj_{t:04d}_t{s:02d}"
            (tmp_path / f"{sid}.json").write_text("{}")
            scenes.append({"scene_id": sid, "scene_file": f"{sid}.json", "gt_file": f"{sid}_gt.npz",
                           "t_days": 100.0 * s, "step_index": s})
        trajs.append({"trajectory_id": f"traj_{t:04d}", "degradation_kind": "crack",
                      "seed": 7 + t, "scenes": scenes})
    m = tmp_path / "campaign_manifest.json"
    m.write_text(json.dumps({"schema_version": "0.1.0", "campaign": {"name": "x"},
                             "subsample": None, "trajectories": trajs, "config_snapshot": {}}))
    return m


def test_submitter_reads_nested_genscenes_manifest(tmp_path: Path) -> None:
    m = _nested_manifest(tmp_path)
    scenes = submit.load_manifest(m, allow_missing_scene_files=False)
    assert [sid for sid, _ in scenes] == [f"traj_{t:04d}_t{s:02d}" for t in range(2) for s in range(3)]
    assert all(p.is_file() for _, p in scenes)


def test_submitter_reads_the_real_manifest_if_present() -> None:
    real = ROOT / "data_full" / "scenes" / "campaign_manifest.json"
    if not real.is_file():
        pytest.skip("data_full/scenes not present")
    scenes = submit.load_manifest(real, allow_missing_scene_files=True)
    assert len(scenes) == 3600
    assert scenes[0][0] == "traj_0001_t00"


def test_submitter_flat_manifest_still_works(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_text("{}")
    m = tmp_path / "m.json"
    m.write_text(json.dumps({"scenes": [{"scene_id": "a", "scene": "a.json"}]}))
    assert [s for s, _ in submit.load_manifest(m, allow_missing_scene_files=False)] == ["a"]


# --------------------------------------------------------------------------- payloads

def _cfg() -> dict:
    return submit.load_config(ROOT / "aws" / "aws_config.yaml")


def test_job_definition_retries_only_infrastructure_failures() -> None:
    jd = submit.build_job_definition(_cfg(), "123456789012.dkr.ecr.us-east-1.amazonaws.com/vega4d:x", 1000)
    rs = jd["retryStrategy"]
    assert rs["attempts"] >= 2
    rules = rs["evaluateOnExit"]
    assert rules[-1] == {"onReason": "*", "action": "EXIT"}
    assert any(r.get("onStatusReason", "").startswith("Host EC2") and r["action"] == "RETRY" for r in rules)
    assert jd["timeout"]["attemptDurationSeconds"] > 0
    env = {e["name"]: e["value"] for e in jd["containerProperties"]["environment"]}
    assert env["G4FORCENUMBEROFTHREADS"] == str(jd["containerProperties"]["resourceRequirements"][0]["value"])
    assert env["AWS_REGION"] == _cfg()["region"]


def test_tasks_are_deterministic_and_indexed() -> None:
    scenes = [("s0", Path("s0.json")), ("s1", Path("s1.json"))]
    tasks = submit.build_tasks(scenes, _cfg(), "camp", windows=2, muons=10, base_seed=100)
    assert [t["seed"] for t in tasks] == [100, 101, 102, 103]
    assert [t["index"] for t in tasks] == [0, 1, 2, 3]
    assert tasks[-1]["scene_s3"].endswith("/scenes/camp/s1.json")


def test_dry_run_on_real_manifest_makes_no_aws_calls(monkeypatch) -> None:
    real = ROOT / "data_full" / "scenes" / "campaign_manifest.json"
    if not real.is_file():
        pytest.skip("data_full/scenes not present")
    monkeypatch.setitem(sys.modules, "boto3", None)   # any import attempt would fail loudly
    rc = submit.main(["--manifest", str(real), "--config", str(ROOT / "aws" / "aws_config.yaml"),
                      "--dry-run", "--windows", "1", "--muons", "1000"])
    assert rc == 0


def test_config_has_architecture_and_timeout_fields() -> None:
    cfg = yaml.safe_load((ROOT / "aws" / "aws_config.yaml").read_text())
    assert cfg["batch"]["image_arch"] in ("arm64", "amd64")
    assert float(cfg["batch"]["timeout_hours"]) > 0
    assert cfg["region"] in cfg["ecr_image"], "ECR image must live in the campaign region"


# --------------------------------------------------------------------------- architecture preflight

class _FakeBatch:
    def __init__(self, instance_types):
        self.types = instance_types

    def describe_job_queues(self, jobQueues):
        return {"jobQueues": [{"jobQueueName": jobQueues[0], "state": "ENABLED", "status": "VALID",
                               "computeEnvironmentOrder": [{"order": 1, "computeEnvironment":
                                                            "arn:aws:batch:us-east-1:1:compute-environment/ce"}]}]}

    def describe_compute_environments(self, computeEnvironments):
        return {"computeEnvironments": [{"computeEnvironmentName": "ce",
                                         "computeResources": {"instanceTypes": self.types}}]}


@pytest.mark.parametrize("types,arch,ok", [
    (["c7g", "m7g"], "arm64", True),
    (["optimal"], "arm64", False),
    (["c6i", "m6i"], "arm64", False),
    (["c6i", "m6i"], "amd64", True),
    (["c7g", "c6i"], "arm64", False),
])
def test_architecture_preflight(types, arch, ok) -> None:
    cfg = _cfg()
    cfg["batch"]["image_arch"] = arch
    if ok:
        submit.preflight_architecture(_FakeBatch(types), cfg)
    else:
        with pytest.raises(SystemExit):
            submit.preflight_architecture(_FakeBatch(types), cfg)


# --------------------------------------------------------------------------- IAM

def test_iam_template_is_attachable_once_rendered() -> None:
    raw = json.loads((ROOT / "aws" / "iam_policy_min.json").read_text())
    assert set(raw) == {"Version", "Statement"}, "IAM rejects extra top-level keys"
    pol = render.render("vega4d-campaigns-123456789012", "us-east-1", "123456789012")
    text = json.dumps(pol)
    for bad in ("BUCKET_NAME", "REGION_NAME", "ACCOUNT_ID", "YOUR_"):
        assert bad not in text
    job = render.render("vega4d-campaigns-123456789012", "us-east-1", "123456789012", "job-role")
    assert {s["Sid"] for s in job["Statement"]} == {"S3CampaignBucketList", "S3CampaignObjectsRW"}
    with pytest.raises(SystemExit):
        render.render("vega4d-campaigns", "us-east-1", "12345")   # not a 12-digit account


# --------------------------------------------------------------------------- completeness

def _write_window(dest: Path, scene_id: str, w: int, valid: bool = True) -> None:
    stem = f"hits_{scene_id}_w{w:03d}"
    with gzip.open(dest / f"{stem}.csv.gz", "wt") as fh:
        fh.write("event_id\n0\n")
    if valid:
        (dest / f"{stem}.meta.json").write_text(json.dumps({
            "schema_version": "0.1.0", "n_primaries": 10, "seed": 1, "engine": "geant4",
            "generator": "gaisser_plane", "equivalent_livetime_days": 1e-6}))


def test_fetch_completeness_reports_missing_and_writes_repair_manifest(tmp_path: Path) -> None:
    dest = tmp_path / "hits"
    dest.mkdir()
    tasks = [{"index": i, "scene_id": "s0", "scene_s3": "s3://b/s0.json", "out_s3": "s3://b/r",
              "window": i, "seed": 100 + i, "nmuons": 10} for i in range(3)]
    _write_window(dest, "s0", 0)
    _write_window(dest, "s0", 1, valid=False)   # no sidecar -> invalid
    bad = set(fetch.verify_problem_files(dest))
    assert bad == {"hits_s0_w001.csv.gz"}
    rc = fetch.completeness(dest, tasks, bad)
    assert rc == 3
    repair = json.loads((dest / "_missing_tasks.json").read_text())
    assert sorted(t["window"] for t in repair["tasks"]) == [1, 2]
    assert [t["seed"] for t in repair["tasks"]] == [101, 102]   # seeds preserved for the re-run
    _write_window(dest, "s0", 1)
    _write_window(dest, "s0", 2)
    assert fetch.completeness(dest, tasks, set()) == 0


# --------------------------------------------------------------------------- C++ validator gate

@pytest.mark.skipif(shutil.which("g++") is None and shutil.which("c++") is None, reason="no C++ compiler")
def test_every_generated_scene_passes_the_cpp_validator() -> None:
    scenes = ROOT / "data_full" / "scenes"
    if not scenes.is_dir() or not any(scenes.glob("traj_*_t00.json")):
        pytest.skip("data_full/scenes not present")
    r = subprocess.run(["bash", str(ROOT / "scripts" / "validate_scenes.sh"), str(scenes)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "0 rejected" in r.stdout


@pytest.mark.skipif(shutil.which("g++") is None and shutil.which("c++") is None, reason="no C++ compiler")
def test_calibration_blocks_pass_the_cpp_validator(tmp_path: Path) -> None:
    out = tmp_path / "calib"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_calibration_scenes.py"), "--out", str(out)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    r = subprocess.run(["bash", str(ROOT / "scripts" / "validate_scenes.sh"), str(out)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0 and "6 ok, 0 rejected" in r.stdout, r.stdout + r.stderr
