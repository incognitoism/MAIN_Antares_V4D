"""Shell-level tests of docker/entrypoint.sh with a fake engine and a fake S3 helper.

Guards the AWS Batch path: the engine's stdout chatter must not leak into the
captured hits path, failures must propagate, and the sidecar is mandatory.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ENTRYPOINT = REPO / "docker" / "entrypoint.sh"

FAKE_SIM = r"""#!/usr/bin/env bash
# fake vega4d_sim: parses --out/--nmuons/--seed, chatters on stdout, writes hits + sidecar
set -euo pipefail
out=""; nm=0; seed=0
while [[ $# -gt 0 ]]; do
  case "$1" in --out) out="$2"; shift 2;; --nmuons) nm="$2"; shift 2;; --seed) seed="$2"; shift 2;; *) shift;; esac
done
echo "vega4d_sim: scene 'x' - 49 bars (chatter on stdout)"
if [[ "${FAKE_SIM_FAIL:-0}" == 1 ]]; then echo "boom" >&2; exit 3; fi
printf 'event_id,plane_id\n0,0\n' | gzip -c > "$out"
printf '{"n_primaries": %s, "seed": %s, "engine": "geant4", "generator": "gaisser_plane", "equivalent_livetime_days": 0.0, "schema_version": "0.1.0"}\n' "$nm" "$seed" > "${out%.csv.gz}.meta.json"
echo "vega4d_sim: run finished"
"""

FAKE_S3UTIL = r"""#!/usr/bin/env bash
# fake vega4d-s3util: s3://bucket/key <-> $FAKE_S3_ROOT/bucket/key
set -euo pipefail
op="$1"; src="$2"; dst="$3"
map() { local u="${1#s3://}"; printf '%s/%s' "$FAKE_S3_ROOT" "$u"; }
if [[ "$op" == get ]]; then mkdir -p "$(dirname "$dst")"; cp "$(map "$src")" "$dst"
else d="$(map "$dst")"; mkdir -p "$(dirname "$d")"; cp "$src" "$d"; fi
"""


@pytest.fixture()
def env(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("vega4d_sim", FAKE_SIM), ("s3util", FAKE_S3UTIL)):
        p = bin_dir / name
        p.write_text(body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    s3root = tmp_path / "s3"
    (s3root / "b" / "scenes").mkdir(parents=True)
    (s3root / "b" / "scenes" / "traj_0001_t00.json").write_text("{}")
    e = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}",
             VEGA4D_S3UTIL=str(bin_dir / "s3util"), FAKE_S3_ROOT=str(s3root))
    return e, s3root


def _run(args, env):
    return subprocess.run(["bash", str(ENTRYPOINT), *args], env=env, capture_output=True, text=True)


def test_single_mode_uploads_hits_and_meta_without_stdout_leak(env):
    e, s3root = env
    r = _run(["single", "s3://b/scenes/traj_0001_t00.json", "s3://b/results/camp", "100", "0", "7"], e)
    assert r.returncode == 0, r.stderr
    res = s3root / "b" / "results" / "camp"
    assert (res / "hits_traj_0001_t00_w000.csv.gz").is_file()
    meta = json.loads((res / "hits_traj_0001_t00_w000.meta.json").read_text())
    assert meta["n_primaries"] == 100 and meta["seed"] == 7
    assert r.stdout.strip() == ""  # engine chatter must go to stderr


def test_batch_mode_selects_task_by_array_index_plus_offset(env):
    e, s3root = env
    tasks = [{"index": i, "scene_id": "traj_0001_t00", "scene_s3": "s3://b/scenes/traj_0001_t00.json",
              "out_s3": "s3://b/results/camp", "window": i, "seed": 1000 + i, "nmuons": 50} for i in range(3)]
    (s3root / "b" / "campaigns").mkdir()
    (s3root / "b" / "campaigns" / "tasks.json").write_text(json.dumps({"tasks": tasks}))
    e2 = dict(e, VEGA4D_TASKS_S3="s3://b/campaigns/tasks.json",
              AWS_BATCH_JOB_ARRAY_INDEX="1", VEGA4D_TASK_OFFSET="1")
    r = _run(["batch"], e2)
    assert r.returncode == 0, r.stderr
    meta = json.loads((s3root / "b/results/camp/hits_traj_0001_t00_w002.meta.json").read_text())
    assert meta["seed"] == 1002 and meta["n_primaries"] == 50


def test_engine_failure_propagates_and_uploads_nothing(env):
    e, s3root = env
    r = _run(["single", "s3://b/scenes/traj_0001_t00.json", "s3://b/results/camp", "100", "0", "7"],
             dict(e, FAKE_SIM_FAIL="1"))
    assert r.returncode != 0
    assert "vega4d_sim failed" in r.stderr
    assert not (s3root / "b" / "results").exists()
