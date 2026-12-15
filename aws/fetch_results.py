#!/usr/bin/env python3
"""Fetch Vega-4D campaign results from S3 and verify their integrity.

Downloads (sync-style: size-based skip) everything under
``s3://<bucket>/<results_prefix>/<campaign>/`` into ``--dest`` (default
``data/hits``), then checks the contract invariants of CONTRACTS.md §6:

* every ``hits_{scene_id}_w{www}.csv.gz`` has its ``.meta.json`` sidecar
  (and vice versa — orphan sidecars are reported);
* hits files start with the gzip magic bytes;
* each meta JSON parses and carries ``n_primaries`` (int > 0), ``seed`` (int),
  ``engine`` in {geant4, fastsim}, ``generator`` (str),
  ``equivalent_livetime_days`` (number >= 0), ``schema_version``
  (warns if != 0.1.0).

Completeness: with ``--tasks`` (a tasks-*.json written by submit_campaign.py,
local path or s3:// URL; default: the newest ``campaign_runs/<campaign>-*.json``
run record, whose ``tasks_s3`` is fetched) every expected
``(scene_id, window)`` is checked against what came back. Missing or invalid
windows are listed and written to ``<dest>/_missing_tasks.json`` in the same
tasks-manifest format, so a repair run is one command:

    python aws/submit_campaign.py --config aws/aws_config.yaml \
        --manifest <scene manifest> --campaign <campaign> --resubmit-tasks data/hits/_missing_tasks.json

Exit codes: 0 = all good, 2 = integrity problems found, 3 = incomplete campaign.

Examples:
    python aws/fetch_results.py --config aws/aws_config.yaml
    python aws/fetch_results.py --config aws/aws_config.yaml --campaign full_v1 \\
        --dest data/hits_full
    python aws/fetch_results.py --no-download --dest data/hits   # verify only
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections import Counter
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    raise SystemExit("pyyaml is required: pip install pyyaml")

HITS_RE = re.compile(r"^hits_(?P<scene_id>.+)_w(?P<window>\d{3})\.csv\.gz$")
REQUIRED_ENGINES = {"geant4", "fastsim"}
SCHEMA_VERSION = "0.1.0"


def log(msg: str) -> None:
    print(f"[fetch-results] {msg}", file=sys.stderr)


def download(cfg: dict, campaign: str, dest: Path, prefix_override: str | None) -> int:
    import boto3  # lazy: --no-download works without boto3

    bucket = cfg["s3"]["bucket"]
    prefix = (prefix_override
              or f'{cfg["s3"].get("results_prefix", "results").strip("/")}/{campaign}/')
    if not prefix.endswith("/"):
        prefix += "/"
    s3 = boto3.session.Session(region_name=cfg["region"]).client("s3")
    dest.mkdir(parents=True, exist_ok=True)

    n_new = n_skip = n_total = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key, size = obj["Key"], obj["Size"]
            name = key[len(prefix):]
            if not name or name.endswith("/"):
                continue
            # results are written flat by the container; flatten defensively
            local = dest / Path(name).name
            if local.exists() and local.stat().st_size == size:
                n_skip += 1
            else:
                s3.download_file(bucket, key, str(local))
                n_new += 1
            n_total += 1
    log(f"s3://{bucket}/{prefix}: {n_total} objects ({n_new} downloaded, {n_skip} cached)")
    if n_total == 0:
        log("WARNING: no objects found under that prefix — is the campaign finished/named right?")
    return n_total


def check_meta(path: Path, problems: list[str], warnings: list[str]) -> dict | None:
    try:
        meta = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"{path.name}: unreadable meta JSON ({exc})")
        return None
    ok = True
    if not isinstance(meta.get("n_primaries"), int) or meta["n_primaries"] <= 0:
        problems.append(f"{path.name}: n_primaries missing/invalid: {meta.get('n_primaries')!r}")
        ok = False
    if not isinstance(meta.get("seed"), int):
        problems.append(f"{path.name}: seed missing/invalid: {meta.get('seed')!r}")
        ok = False
    if meta.get("engine") not in REQUIRED_ENGINES:
        problems.append(f"{path.name}: engine must be geant4|fastsim, got {meta.get('engine')!r}")
        ok = False
    if not isinstance(meta.get("generator"), str) or not meta.get("generator"):
        problems.append(f"{path.name}: generator missing")
        ok = False
    elt = meta.get("equivalent_livetime_days")
    if not isinstance(elt, (int, float)) or elt < 0:
        problems.append(f"{path.name}: equivalent_livetime_days missing/invalid: {elt!r}")
        ok = False
    if meta.get("schema_version") != SCHEMA_VERSION:
        warnings.append(f"{path.name}: schema_version {meta.get('schema_version')!r} "
                        f"!= {SCHEMA_VERSION!r}")
    return meta if ok else None


def verify_problem_files(dest: Path) -> list[str]:
    """Names of hits files that fail the integrity checks (used by completeness())."""
    bad: list[str] = []
    for h in sorted(dest.glob("hits_*.csv.gz")):
        stem = h.name[: -len(".csv.gz")]
        ok = True
        try:
            with gzip.open(h, "rb") as fh:
                fh.read(64)
        except OSError:
            ok = False
        sidecar = dest / f"{stem}.meta.json"
        if ok and sidecar.exists():
            probs: list[str] = []
            check_meta(sidecar, probs, [])
            ok = not probs
        else:
            ok = False
        if not ok:
            bad.append(h.name)
    return bad


def latest_tasks_s3(cfg: dict, campaign: str) -> str | None:
    """Newest ``<campaigns_prefix>/<campaign>/tasks-*.json`` in the bucket, or None."""
    import boto3  # lazy
    bucket = cfg["s3"]["bucket"]
    prefix = f'{cfg["s3"].get("campaigns_prefix", "campaigns").strip("/")}/{campaign}/tasks-'
    s3 = boto3.session.Session(region_name=cfg["region"]).client("s3")
    newest = None
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if newest is None or obj["LastModified"] > newest["LastModified"]:
                newest = obj
    return f"s3://{bucket}/{newest['Key']}" if newest else None


def check_completeness(dest: Path, tasks: list[dict], metas_ok: dict[str, dict],
                       problems: list[str]) -> list[dict]:
    """Every task needs its hits+meta pair with n_primaries == nmuons.

    Missing/short tasks are returned and written to ``<dest>/missing_tasks.json``
    so they can be re-submitted.
    """
    missing: list[dict] = []
    for t in tasks:
        stem = f"hits_{t['scene_id']}_w{int(t['window']):03d}"
        meta = metas_ok.get(stem)
        if meta is None or not (dest / f"{stem}.csv.gz").exists():
            missing.append(t)
        elif meta["n_primaries"] != int(t["nmuons"]):
            problems.append(f"{stem}: n_primaries {meta['n_primaries']} != task nmuons {t['nmuons']}")
            missing.append(t)
    if missing:
        problems.append(f"{len(missing)} of {len(tasks)} expected (scene, window) results missing/short")
        (dest / "missing_tasks.json").write_text(
            json.dumps({"n_missing": len(missing), "tasks": missing}, indent=1))
    return missing


def verify(dest: Path, tasks: list[dict] | None = None) -> int:
    problems: list[str] = []
    warnings: list[str] = []

    hits = sorted(dest.glob("hits_*.csv.gz"))
    metas = sorted(dest.glob("hits_*.meta.json"))
    meta_names = {m.name for m in metas}
    hit_stems = set()
    metas_ok: dict[str, dict] = {}

    n_primaries_total = 0
    livetime_total = 0.0
    engines: Counter[str] = Counter()
    scenes: set[str] = set()

    for h in hits:
        m = HITS_RE.match(h.name)
        if not m:
            warnings.append(f"{h.name}: does not match hits_{{scene_id}}_w{{www}}.csv.gz")
        else:
            scenes.add(m.group("scene_id"))
        stem = h.name[: -len(".csv.gz")]
        hit_stems.add(stem)

        try:
            with open(h, "rb") as fh:
                magic = fh.read(2)
            if magic != b"\x1f\x8b":
                problems.append(f"{h.name}: not gzip (magic {magic!r})")
            else:
                with gzip.open(h, "rb") as fh:
                    fh.read(64)  # decompress a little to catch truncation
        except OSError as exc:
            problems.append(f"{h.name}: gzip read failed ({exc})")

        sidecar = dest / f"{stem}.meta.json"
        if not sidecar.exists():
            problems.append(f"{h.name}: missing sidecar {sidecar.name}")
            continue
        meta = check_meta(sidecar, problems, warnings)
        if meta:
            n_primaries_total += meta["n_primaries"]
            livetime_total += float(meta["equivalent_livetime_days"])
            engines[meta["engine"]] += 1
            metas_ok[h.name[: -len(".csv.gz")]] = meta

    for m in metas:
        if m.name[: -len(".meta.json")] not in hit_stems:
            problems.append(f"{m.name}: orphan sidecar (no matching .csv.gz)")

    missing: list[dict] = []
    if tasks is not None:
        missing = check_completeness(dest, tasks, metas_ok, problems)

    print(f"\nintegrity summary for {dest}")
    print(f"  hits files        : {len(hits)}")
    print(f"  meta sidecars     : {len(meta_names)}")
    print(f"  distinct scenes   : {len(scenes)}")
    print(f"  engines           : {dict(engines) or '-'}")
    print(f"  total n_primaries : {n_primaries_total:,}")
    print(f"  total livetime    : {livetime_total:.6g} days (per CONTRACTS.md §5)")
    if tasks is not None:
        print(f"  expected tasks    : {len(tasks)}  (missing/short: {len(missing)}"
              + (f" -> {dest / 'missing_tasks.json'}" if missing else "") + ")")
    if warnings:
        print(f"  warnings ({len(warnings)}):")
        for w in warnings[:20]:
            print(f"    - {w}")
        if len(warnings) > 20:
            print(f"    ... and {len(warnings) - 20} more")
    if problems:
        print(f"  PROBLEMS ({len(problems)}):")
        for p in problems[:50]:
            print(f"    - {p}")
        if len(problems) > 50:
            print(f"    ... and {len(problems) - 50} more")
        return 2
    print("  no integrity problems found")
    return 0


def load_tasks(spec: str | None, campaign: str | None, cfg: dict | None) -> list[dict] | None:
    """Resolve the expected task list: explicit path/s3 URL, else the newest local run record."""
    if spec is None:
        runs = sorted(Path("campaign_runs").glob(f"{campaign}-*.json")) if campaign else []
        if not runs:
            return None
        record = json.loads(runs[-1].read_text())
        spec = record.get("tasks_s3")
        log(f"expected task set from run record {runs[-1]} -> {spec}")
        if not spec:
            return None
    if spec.startswith("s3://"):
        if cfg is None:
            raise SystemExit("--tasks s3:// needs the config (region)")
        import boto3
        bucket, key = spec[5:].split("/", 1)
        body = boto3.session.Session(region_name=cfg["region"]).client("s3").get_object(
            Bucket=bucket, Key=key)["Body"].read()
        doc = json.loads(body)
    else:
        doc = json.loads(Path(spec).read_text())
    return doc["tasks"]


def completeness(dest: Path, tasks: list[dict], problems_files: set[str]) -> int:
    """Compare the expected (scene_id, window) set with what is on disk and valid."""
    expected = {(t["scene_id"], int(t["window"])): t for t in tasks}
    have: set[tuple[str, int]] = set()
    for h in dest.glob("hits_*.csv.gz"):
        if h.name in problems_files:
            continue
        m = HITS_RE.match(h.name)
        if not m:
            continue
        key = (m.group("scene_id"), int(m.group("window")))
        task = expected.get(key)
        if task is not None and task.get("nmuons") is not None:
            # a window the engine stopped early is not a result (tree fix, 2026-10-23)
            try:
                n = int(json.loads((dest / (h.name[: -len(".csv.gz")] + ".meta.json")).read_text())
                        .get("n_primaries", -1))
            except (OSError, ValueError):
                n = -1
            if n != int(task["nmuons"]):
                continue
        have.add(key)
    missing = sorted(k for k in expected if k not in have)
    extra = sorted(k for k in have if k not in expected)
    print(f"\ncompleteness against the submitted task set")
    print(f"  expected windows  : {len(expected)}")
    print(f"  valid on disk     : {len(have & set(expected))}")
    print(f"  missing/invalid   : {len(missing)}")
    if extra:
        print(f"  unexpected files  : {len(extra)} (not in the task set; fine if from another run)")
    if missing:
        by_scene: Counter[str] = Counter(s for s, _ in missing)
        for scene_id, n in by_scene.most_common(15):
            print(f"    - {scene_id}: {n} window(s) missing")
        if len(by_scene) > 15:
            print(f"    ... and {len(by_scene) - 15} more scenes")
        out = dest / "_missing_tasks.json"
        out.write_text(json.dumps({"schema_version": "0.1.0", "campaign": "repair",
                                   "n_tasks": len(missing),
                                   "tasks": [expected[k] for k in missing]}, indent=1))
        print(f"  repair manifest   : {out}  (feed to submit_campaign.py --resubmit-tasks)")
        return 3
    print("  campaign complete: every submitted window is present and valid")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="aws/aws_config.yaml")
    parser.add_argument("--campaign", default=None,
                        help="campaign name (default: campaign.name from config)")
    parser.add_argument("--dest", default="data/hits",
                        help="local directory for hits/meta (featurize reads this)")
    parser.add_argument("--prefix", default=None,
                        help="override the full S3 key prefix (else results_prefix/<campaign>/)")
    parser.add_argument("--no-download", action="store_true",
                        help="skip S3 entirely; verify an existing local directory")
    parser.add_argument("--tasks", default=None,
                        help="expected task set: tasks-*.json path or s3:// URL "
                             "(default: newest campaign_runs/<campaign>-*.json record)")
    parser.add_argument("--no-completeness", action="store_true",
                        help="skip the expected-vs-present check")
    args = parser.parse_args(argv)

    dest = Path(args.dest)
    cfg = None
    campaign = args.campaign
    if Path(args.config).is_file():
        cfg = yaml.safe_load(Path(args.config).read_text())
        campaign = campaign or cfg.get("campaign", {}).get("name")
    if args.no_download:
        if not dest.is_dir():
            raise SystemExit(f"--no-download: directory not found: {dest}")
    else:
        if cfg is None:
            raise SystemExit(f"config not found: {args.config}")
        for key in ("region", "s3"):
            if key not in cfg:
                raise SystemExit(f"{args.config}: missing required key '{key}'")
        if not campaign and not args.prefix:
            raise SystemExit("need --campaign (or campaign.name in config, or --prefix)")
        download(cfg, campaign, dest, args.prefix)

    rc = verify(dest)
    if args.no_completeness:
        return rc
    tasks = load_tasks(args.tasks, campaign, cfg)
    if tasks is None and not args.verify_only and cfg is not None and campaign:
        spec = latest_tasks_s3(cfg, campaign)
        if spec:
            log(f"no local run record; completeness check against {spec}")
            tasks = load_tasks(spec, campaign, cfg)
    if tasks is None:
        log("no task set found (no --tasks and no campaign_runs/ record): completeness not checked")
        return rc
    bad = set(verify_problem_files(dest))
    rc2 = completeness(dest, tasks, bad)
    return max(rc, rc2)


if __name__ == "__main__":
    sys.exit(main())
