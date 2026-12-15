#!/usr/bin/env python3
"""Regenerate the trajectories of ONE degradation kind inside an existing scene
campaign, and prove that nothing else moved.

    python scripts/regenerate_kind.py --scenes data_full/scenes --kind honeycomb_static \
        --labels data_full/labels_ext --backup data_full/scenes_honeycomb_before_2026-12-15 \
        --reason "..." [--dry-run]

What it does, in order:
  1. sha256 of every scene JSON and gt npz in --scenes (checksums_before.txt in --backup);
  2. copies the files of the kind's trajectories, the manifest and their manifest
     parts into --backup (refuses to run if --backup already holds a backup);
  3. regenerates those trajectories from their manifest seeds with the current
     generator (each trajectory has its own rng, seeded from the manifest, so no
     other trajectory is touched), writing scene JSON + gt npz into --scenes and
     the extended ground truth into --labels;
  4. updates campaign_manifest.json: the regenerated trajectories' entries
     (kinetics, onsets), config_snapshot.degradation.<block> (the parameters
     used) and a `regenerations` record; and their _manifest_parts files;
  5. sha256 again (checksums_after.txt) and FAILS (exit 2) unless every file of
     every other trajectory is byte-identical.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vega4d.scenes.trajectories import (  # noqa: E402
    _deep_merge,
    generate_trajectory,
    load_degradation_defaults,
    write_trajectory,
)

#: degradation.yaml block that parameterises each kind (for the config snapshot)
KIND_BLOCK = {"honeycomb_static": "honeycomb", "corrosion": "corrosion",
              "delamination": "delamination", "crack": "crack", "moisture": "moisture"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def checksums(scenes_dir: Path, manifest: dict) -> dict[str, str]:
    out = {}
    for tr in manifest["trajectories"]:
        for e in tr["scenes"]:
            for name in (e["scene_file"], e["gt_file"]):
                out[name] = sha256(scenes_dir / name)
    return out


def write_sums(path: Path, sums: dict[str, str]) -> str:
    text = "".join(f"{v}  {k}\n" for k, v in sorted(sums.items()))
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scenes", required=True)
    ap.add_argument("--kind", required=True)
    ap.add_argument("--labels", required=True, help="directory for the *_gtx.npz files")
    ap.add_argument("--backup", required=True)
    ap.add_argument("--reason", required=True)
    ap.add_argument("--date", required=True, help="ISO date written into the record")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    scenes_dir, backup = Path(args.scenes), Path(args.backup)
    man_path = scenes_dir / "campaign_manifest.json"
    manifest = json.loads(man_path.read_text())
    camp = manifest["campaign"]
    mine = [tr for tr in manifest["trajectories"] if tr["degradation_kind"] == args.kind]
    others = [tr for tr in manifest["trajectories"] if tr["degradation_kind"] != args.kind]
    if not mine:
        print(f"no trajectories of kind {args.kind!r}", file=sys.stderr)
        return 1
    mine_files = {n for tr in mine for e in tr["scenes"] for n in (e["scene_file"], e["gt_file"])}
    print(f"[regen] {len(mine)} trajectories of kind {args.kind} ({len(mine_files)} files) to "
          f"regenerate; {len(others)} trajectories must stay byte-identical")
    if args.dry_run:
        print("[regen] dry run: nothing written")
        return 0
    if (backup / "campaign_manifest.json").exists():
        print(f"[regen] {backup} already holds a backup; refusing to overwrite it", file=sys.stderr)
        return 1

    before = checksums(scenes_dir, manifest)
    backup.mkdir(parents=True, exist_ok=True)
    digest_before = write_sums(backup / "checksums_before.txt", before)
    shutil.copy2(man_path, backup / "campaign_manifest.json")
    parts = scenes_dir / "_manifest_parts"
    for tr in mine:
        for name in (n for e in tr["scenes"] for n in (e["scene_file"], e["gt_file"])):
            shutil.copy2(scenes_dir / name, backup / name)
        part = parts / f"{tr['trajectory_id']}.json"
        if part.exists():
            (backup / "_manifest_parts").mkdir(exist_ok=True)
            shutil.copy2(part, backup / "_manifest_parts" / part.name)

    params = _deep_merge(load_degradation_defaults(),
                         manifest.get("config_snapshot", {}).get("degradation", {}))
    block = KIND_BLOCK.get(args.kind)
    for tr in mine:
        p = dict(params)
        p["trajectory_id"] = tr["trajectory_id"]
        info: dict = {}
        scenes = generate_trajectory(args.kind, tr["seed"], T=int(camp["steps_per_trajectory"]),
                                     t_span_days=float(camp["t_span_days"]), params=p,
                                     kinetics_out=info)
        entries = write_trajectory(scenes, scenes_dir, subsample=int(manifest.get("subsample", 4)),
                                   gtx_dir=args.labels)
        assert [e["scene_file"] for e in entries] == [e["scene_file"] for e in tr["scenes"]]
        tr["scenes"] = entries
        tr.update(info)
        part = parts / f"{tr['trajectory_id']}.json"
        if part.exists():
            part.write_text(json.dumps(
                {"trajectory_id": tr["trajectory_id"], "degradation_kind": args.kind,
                 "seed": tr["seed"], **info, "scenes": entries}) + "\n", encoding="utf-8")

    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                                cwd=Path(__file__).resolve().parents[1]).stdout.strip()
    except OSError:
        commit = ""
    snap = manifest.setdefault("config_snapshot", {})
    if block:
        snap.setdefault("degradation", {})[block] = params[block]
    manifest.setdefault("regenerations", []).append({
        "date": args.date, "kind": args.kind, "n_trajectories": len(mine),
        "trajectory_ids": [tr["trajectory_id"] for tr in mine], "reason": args.reason,
        "generator_commit_parent": commit, "backup": backup.name,
        "sha256_of_checksums_before": digest_before,
    })
    man_path.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n", encoding="utf-8")

    after = checksums(scenes_dir, manifest)
    digest_after = write_sums(backup / "checksums_after.txt", after)
    moved_others = sorted(n for n in before if n not in mine_files and before[n] != after.get(n))
    changed_mine = sorted(n for n in mine_files if before[n] != after[n])
    summary = {
        "kind": args.kind, "date": args.date,
        "files_total": len(before), "files_of_kind": len(mine_files),
        "files_of_kind_changed": len(changed_mine),
        "files_of_other_kinds": len(before) - len(mine_files),
        "files_of_other_kinds_changed": len(moved_others),
        "sha256_of_checksums_before": digest_before, "sha256_of_checksums_after": digest_after,
    }
    (backup / "regeneration_summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    if moved_others:
        print(f"[regen] FAILED: {len(moved_others)} files of other kinds changed, e.g. "
              f"{moved_others[:5]}", file=sys.stderr)
        return 2
    print("[regen] every file of every other trajectory is byte-identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
