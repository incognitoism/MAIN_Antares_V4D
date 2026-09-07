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

Exit codes: 0 = all good, 2 = integrity problems found.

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


def verify(dest: Path) -> int:
    problems: list[str] = []
    warnings: list[str] = []

    hits = sorted(dest.glob("hits_*.csv.gz"))
    metas = sorted(dest.glob("hits_*.meta.json"))
    meta_names = {m.name for m in metas}
    hit_stems = set()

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

    for m in metas:
        if m.name[: -len(".meta.json")] not in hit_stems:
            problems.append(f"{m.name}: orphan sidecar (no matching .csv.gz)")

    print(f"\nintegrity summary for {dest}")
    print(f"  hits files        : {len(hits)}")
    print(f"  meta sidecars     : {len(meta_names)}")
    print(f"  distinct scenes   : {len(scenes)}")
    print(f"  engines           : {dict(engines) or '-'}")
    print(f"  total n_primaries : {n_primaries_total:,}")
    print(f"  total livetime    : {livetime_total:.6g} days (per CONTRACTS.md §5)")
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
    args = parser.parse_args(argv)

    dest = Path(args.dest)
    if args.no_download:
        if not dest.is_dir():
            raise SystemExit(f"--no-download: directory not found: {dest}")
    else:
        cfg = yaml.safe_load(Path(args.config).read_text())
        for key in ("region", "s3"):
            if key not in cfg:
                raise SystemExit(f"{args.config}: missing required key '{key}'")
        campaign = args.campaign or cfg.get("campaign", {}).get("name")
        if not campaign and not args.prefix:
            raise SystemExit("need --campaign (or campaign.name in config, or --prefix)")
        download(cfg, campaign, dest, args.prefix)

    return verify(dest)


if __name__ == "__main__":
    sys.exit(main())
