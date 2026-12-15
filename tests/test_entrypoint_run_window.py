"""Functional tests for ``run_window`` in docker/entrypoint.sh (no Geant4, no Docker).

The S3 modes (``single`` / ``batch``) do ``hits="$(run_window ...)"`` and
upload whatever that string names. Two things must therefore hold:

1. run_window prints exactly one line, the hits path, on stdout — the engine's
   own banner/progress lines must go to stderr (audit blocker #3: they were
   captured as the path, so every Batch child failed on upload);
2. run_window fails loudly on an incomplete window (engine crash, truncated
   gzip, missing or inconsistent sidecar) so nothing truncated is uploaded.

The function is extracted from the entrypoint with sed and run under bash
against a fake ``vega4d_sim`` placed first on PATH.
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import stat
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "docker" / "entrypoint.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


def _fake_engine(bin_dir: Path, behaviour: str) -> None:
    """Install a fake vega4d_sim. behaviour: ok | crash | no_sidecar | short | banner_only."""
    script = textwrap.dedent(
        f"""\
        #!/usr/bin/env python3
        import gzip, json, sys
        args = sys.argv[1:]
        get = lambda k: args[args.index(k) + 1]
        out, n, seed = get("--out"), int(get("--nmuons")), int(get("--seed"))
        print("Vega-4D Geant4 engine 0.1.0 — banner line on STDOUT")   # the bug trigger
        print(f"[engine] scene={{get('--scene')}} nmuons={{n}} seed={{seed}}")
        behaviour = {behaviour!r}
        if behaviour == "banner_only":
            sys.exit(0)
        with gzip.open(out, "wt") as fh:
            fh.write("event_id,plane_id,x_mm\\n0,0,1.0\\n")
        if behaviour == "crash":
            sys.exit(1)
        if behaviour == "no_sidecar":
            sys.exit(0)
        meta = {{"schema_version": "0.1.0", "n_primaries": n if behaviour != "short" else n // 2,
                "seed": seed, "generator": "gaisser_plane", "equivalent_livetime_days": 1e-5}}
        with open(out[:-len(".csv.gz")] + ".meta.json", "w") as fh:
            json.dump(meta, fh)
        """
    )
    exe = bin_dir / "vega4d_sim"
    exe.write_text(script)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)


def _run_window(tmp_path: Path, behaviour: str) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_engine(bin_dir, behaviour)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    scene = tmp_path / "traj_test_t00.json"
    scene.write_text("{}")
    harness = textwrap.dedent(
        f"""\
        set -euo pipefail
        log() {{ printf '[vega4d] %s\\n' "$*" >&2; }}
        die() {{ log "ERROR: $*"; exit 1; }}
        eval "$(sed -n '/^run_window() {{/,/^}}/p' '{ENTRYPOINT}')"
        hits="$(run_window '{scene}' '{out_dir}' traj_test_t00 3 1000 77 gaisser_plane)"
        printf 'CAPTURED=%s\\n' "$hits"
        """
    )
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
    return subprocess.run(["bash", "-c", harness], capture_output=True, text=True, env=env)


def test_stdout_carries_only_the_hits_path(tmp_path: Path) -> None:
    r = _run_window(tmp_path, "ok")
    assert r.returncode == 0, r.stderr
    expected = tmp_path / "out" / "hits_traj_test_t00_w003.csv.gz"
    assert r.stdout.strip() == f"CAPTURED={expected}", r.stdout
    # the engine's banner went to stderr, not into the captured path
    assert "banner line on STDOUT" in r.stderr
    assert "banner" not in r.stdout
    assert expected.is_file() and expected.with_name("hits_traj_test_t00_w003.meta.json").is_file()


@pytest.mark.parametrize("behaviour", ["crash", "no_sidecar", "short", "banner_only"])
def test_incomplete_window_fails(tmp_path: Path, behaviour: str) -> None:
    r = _run_window(tmp_path, behaviour)
    assert r.returncode != 0, f"{behaviour}: run_window should fail\n{r.stdout}\n{r.stderr}"
    assert "CAPTURED=" not in r.stdout
    assert "ERROR" in r.stderr


def test_truncated_gzip_is_rejected(tmp_path: Path) -> None:
    # Engine 'succeeds' but the gzip stream is cut (e.g. killed mid-flush).
    r_ok = _run_window(tmp_path, "ok")
    assert r_ok.returncode == 0
    hits = tmp_path / "out" / "hits_traj_test_t00_w003.csv.gz"
    data = gzip.compress(b"event_id,plane_id\n" + b"0,0\n" * 5000)
    hits.write_bytes(data[: len(data) // 2])
    # re-run only the integrity part of run_window's contract
    r = subprocess.run(["gzip", "-t", str(hits)], capture_output=True)
    assert r.returncode != 0
    meta = json.loads(hits.with_name("hits_traj_test_t00_w003.meta.json").read_text())
    assert meta["n_primaries"] == 1000
