"""AWS submission path: manifest handoff, task/chunk math, job definition, placeholder guard.

The manifest handoff (vega4d-genscenes -> aws/submit_campaign.py) is the one
contract nothing else exercises; this file is what would have caught the
nested-'trajectories' layout being unreadable by the submitter.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def submit():
    return _load("submit_campaign", "aws/submit_campaign.py")


@pytest.fixture(scope="module")
def demo_scenes(tmp_path_factory) -> Path:
    from vega4d.scenes.cli import main as genscenes

    out = tmp_path_factory.mktemp("scenes")
    assert genscenes(["--config", str(REPO / "configs" / "campaign_demo.yaml"), "--out", str(out)]) == 0
    return out


@pytest.fixture()
def placeholder_cfg(tmp_path) -> Path:
    cfg = yaml.safe_load((REPO / "aws" / "aws_config.yaml").read_text())
    cfg["ecr_image"] = "123456789012.dkr.ecr.us-east-1.amazonaws.com/vega4d:latest"
    cfg["batch"]["job_role_arn"] = "arn:aws:iam::123456789012:role/vega4d-batch-job-role"
    p = tmp_path / "aws_config.yaml"
    p.write_text(yaml.safe_dump(cfg))
    return p


def test_load_manifest_reads_genscenes_layout(submit, demo_scenes):
    scenes = submit.load_manifest(demo_scenes / "campaign_manifest.json", allow_missing_scene_files=False)
    assert len(scenes) == 2 * 4  # campaign_demo: 2 trajectories x 4 steps
    assert all(p.is_file() for _, p in scenes)
    assert scenes[0][0] == "traj_0001_t00"
    assert scenes[0][1].parent == demo_scenes


def test_limit_trajectories_slices_pilot(submit, demo_scenes):
    scenes = submit.load_manifest(demo_scenes / "campaign_manifest.json",
                                  allow_missing_scene_files=False, limit_trajectories=1)
    assert [s for s, _ in scenes] == [f"traj_0001_t{i:02d}" for i in range(4)]


@pytest.mark.skipif(not (REPO / "data_full/scenes/campaign_manifest.json").exists(),
                    reason="full campaign scenes not generated")
def test_full_campaign_manifest_loads(submit):
    scenes = submit.load_manifest(REPO / "data_full/scenes/campaign_manifest.json",
                                  allow_missing_scene_files=False)
    assert len(scenes) == 3600


def test_tasks_seeds_unique_and_array_chunking(submit, placeholder_cfg):
    cfg = submit.load_config(placeholder_cfg)
    scenes = [(f"s{i:04d}", Path(f"s{i:04d}.json")) for i in range(3600)]
    tasks = submit.build_tasks(scenes, cfg, "camp", 4, 20000, 100)
    assert len(tasks) == 14400
    assert len({t["seed"] for t in tasks}) == 14400
    subs = submit.build_submissions(cfg, "camp", len(tasks), "s3://b/t.json", "jd", "job")
    assert [s["arrayProperties"]["size"] for s in subs] == [10000, 4400]
    offsets = [next(e["value"] for e in s["containerOverrides"]["environment"]
                    if e["name"] == "VEGA4D_TASK_OFFSET") for s in subs]
    assert offsets == ["0", "10000"]
    assert all(s["containerOverrides"]["command"] == ["batch"] for s in subs)


def test_job_definition_has_timeout_and_spot_only_retry(submit, placeholder_cfg):
    cfg = submit.load_config(placeholder_cfg)
    jd = submit.build_job_definition(cfg, "1.dkr.ecr.x.amazonaws.com/vega4d:tag", 20000)
    assert jd["timeout"]["attemptDurationSeconds"] > 0
    rules = jd["retryStrategy"]["evaluateOnExit"]
    assert rules[0] == {"onStatusReason": "Host EC2*", "action": "RETRY"}
    assert rules[-1]["action"] == "EXIT"
    assert jd["containerProperties"]["command"][0] == "single"


def test_dry_run_on_genscenes_manifest(submit, demo_scenes, placeholder_cfg, capsys):
    cfg = submit.load_config(placeholder_cfg)
    rc = submit.main(["--manifest", str(demo_scenes / "campaign_manifest.json"),
                      "--config", str(placeholder_cfg), "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    n_tasks = 8 * int(cfg["campaign"]["windows"])  # 2 trajectories x 4 steps x K windows
    assert "DRY RUN" in out and f'"size": {n_tasks}' in out


def test_placeholder_account_aborts_before_any_aws_import(submit, demo_scenes, placeholder_cfg, monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", None)  # importing boto3 would raise ImportError
    with pytest.raises(SystemExit) as ei:
        submit.main(["--manifest", str(demo_scenes / "campaign_manifest.json"),
                     "--config", str(placeholder_cfg)])
    assert "placeholder" in str(ei.value)
