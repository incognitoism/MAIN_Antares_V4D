"""fetch_results: completeness against the submit task manifest (missing / short windows)."""
from __future__ import annotations

import gzip
import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _fetch():
    spec = importlib.util.spec_from_file_location("fetch_results", REPO / "aws" / "fetch_results.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _write_pair(dest: Path, stem: str, n_primaries: int) -> None:
    with gzip.open(dest / f"{stem}.csv.gz", "wb") as fh:
        fh.write(b"event_id,plane_id\n0,0\n")
    (dest / f"{stem}.meta.json").write_text(json.dumps({
        "n_primaries": n_primaries, "seed": 1, "engine": "geant4", "generator": "gaisser_plane",
        "equivalent_livetime_days": 0.0, "schema_version": "0.1.0"}))


def test_completeness_reports_missing_and_short_tasks(tmp_path):
    fetch = _fetch()
    _write_pair(tmp_path, "hits_s1_w000", 100)
    _write_pair(tmp_path, "hits_s1_w001", 50)   # short: engine stopped early
    tasks = [{"scene_id": "s1", "window": w, "seed": w, "nmuons": 100} for w in range(3)]
    assert fetch.verify(tmp_path, tasks) == 2
    missing = json.loads((tmp_path / "missing_tasks.json").read_text())["tasks"]
    assert [t["window"] for t in missing] == [1, 2]
    # complete subset -> clean
    assert fetch.verify(tmp_path, tasks[:1]) == 0
