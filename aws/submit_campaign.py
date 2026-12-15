#!/usr/bin/env python3
"""Submit a Vega-4D Geant4 simulation campaign to AWS Batch.

Reads the scene manifest written by ``vega4d-genscenes``
(``campaign_manifest.json``: ``trajectories[].scenes[]`` entries carrying
``scene_id`` + ``scene_file``) and ``aws/aws_config.yaml``, then:

1. uploads ("syncs", size-based skip) every scene JSON to
   ``s3://<bucket>/<scenes_prefix>/<campaign>/<scene_id>.json``;
2. builds one task per (scene x window) — ``{scene_id, scene_s3, out_s3,
   window, seed, nmuons}`` with ``seed = base_seed + task_index`` — and uploads
   the task manifest to
   ``s3://<bucket>/<campaigns_prefix>/<campaign>/tasks-<sha12>.json``;
3. registers an AWS Batch job definition (new revision) pointing at the ECR
   image, with parameters (scene / out / nmuons / window / seed) wired to the
   container's ``single`` mode as defaults;
4. submits ARRAY job(s) covering all tasks. Because AWS Batch array children
   share one environment, per-child work assignment uses the standard pattern:
   every child receives ``VEGA4D_TASKS_S3`` (+ ``VEGA4D_TASK_OFFSET`` for
   campaigns larger than the 10,000-child array limit, which are chunked into
   several array jobs) and selects its own task via
   ``AWS_BATCH_JOB_ARRAY_INDEX`` — see ``docker/entrypoint.sh`` mode ``batch``.

``--dry-run`` prints every payload (sync plan, tasks, register_job_definition,
submit_job) and makes **no** AWS calls; boto3 is not even imported.

Examples:
    python aws/submit_campaign.py --manifest data/scenes/campaign_manifest.json \\
        --config aws/aws_config.yaml --dry-run
    python aws/submit_campaign.py --manifest data/scenes/campaign_manifest.json \\
        --config aws/aws_config.yaml
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    raise SystemExit("pyyaml is required: pip install pyyaml")

ARRAY_MAX = 10_000  # AWS Batch limit on array job size
JOB_NAME_RE = re.compile(r"[^A-Za-z0-9_-]+")


def log(msg: str) -> None:
    print(f"[submit-campaign] {msg}", file=sys.stderr)


def heading(title: str) -> None:
    print(f"\n== {title} ==")


# ----------------------------------------------------------------------------
# Config + manifest loading
# ----------------------------------------------------------------------------

def load_config(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"config not found: {path}")
    cfg = yaml.safe_load(path.read_text())
    if not isinstance(cfg, dict):
        raise SystemExit(f"{path}: expected a YAML mapping")
    for key in ("region", "s3", "ecr_image", "batch", "campaign"):
        if key not in cfg:
            raise SystemExit(f"{path}: missing required key '{key}'")
    for key in ("bucket",):
        if key not in cfg["s3"]:
            raise SystemExit(f"{path}: missing required key 's3.{key}'")
    for key in ("job_queue", "job_definition"):
        if key not in cfg["batch"]:
            raise SystemExit(f"{path}: missing required key 'batch.{key}'")
    cfg["s3"].setdefault("scenes_prefix", "scenes")
    cfg["s3"].setdefault("results_prefix", "results")
    cfg["s3"].setdefault("campaigns_prefix", "campaigns")
    cfg["campaign"].setdefault("name", "campaign")
    cfg["campaign"].setdefault("windows", 4)
    cfg["campaign"].setdefault("muons_per_window", 20000)
    cfg["campaign"].setdefault("base_seed", 1)
    return cfg


def load_manifest(path: Path, *, allow_missing_scene_files: bool,
                  limit_trajectories: int | None = None) -> list[tuple[str, Path]]:
    """Return [(scene_id, local_scene_path), ...] from campaign_manifest.json.

    Primary shape is what ``vega4d-genscenes`` / ``scripts/genscenes_chunked.py``
    write: ``{"trajectories": [{"scenes": [{"scene_id", "scene_file", ...}]}]}``
    (``limit_trajectories`` keeps only the first N trajectories — pilot slices).
    Also tolerated: a top-level list, or a dict with a 'scenes' / 'entries'
    list; each entry a dict with 'scene_id' (or 'id') and a scene path under
    'scene_file' / 'scene' / 'scene_path' / 'path' / 'scene_json' / 'file', or
    a bare path string. Relative paths resolve against the manifest's
    directory first, then the CWD.
    """
    if not path.is_file():
        raise SystemExit(f"manifest not found: {path} (run vega4d-genscenes first)")
    data = json.loads(path.read_text())

    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict) and isinstance(data.get("trajectories"), list):
        # Layout written by vega4d-genscenes / scripts/genscenes_chunked.py:
        # trajectories[].scenes[] with 'scene_file' relative to the manifest dir.
        trajs = data["trajectories"]
        if limit_trajectories is not None:
            if limit_trajectories < 1:
                raise SystemExit("--limit-trajectories must be >= 1")
            trajs = trajs[:limit_trajectories]
        entries = [s for t in trajs for s in (t.get("scenes") or [])]
    elif isinstance(data, dict):
        if limit_trajectories is not None:
            raise SystemExit(f"{path}: --limit-trajectories needs the vega4d-genscenes "
                             "'trajectories' manifest layout")
        for key in ("scenes", "entries", "manifest", "items"):
            if isinstance(data.get(key), list):
                entries = data[key]
                break
        else:
            raise SystemExit(
                f"{path}: could not find a scene list (expected a 'trajectories' list "
                "as written by vega4d-genscenes, a top-level list, or a "
                "'scenes'/'entries' key)"
            )
    else:
        raise SystemExit(f"{path}: unexpected JSON type {type(data).__name__}")

    scenes: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for i, entry in enumerate(entries):
        if isinstance(entry, str):
            raw, scene_id = entry, Path(entry).stem
        elif isinstance(entry, dict):
            scene_id = entry.get("scene_id") or entry.get("id")
            raw = (entry.get("scene_file") or entry.get("scene") or entry.get("scene_path")
                   or entry.get("path") or entry.get("scene_json") or entry.get("file"))
            if scene_id is None and raw is not None:
                scene_id = Path(str(raw)).stem
            if raw is None and scene_id is not None:
                raw = f"{scene_id}.json"  # conventional: {scene_id}.json next to manifest
            if scene_id is None or raw is None:
                raise SystemExit(f"{path}: entry {i} lacks scene_id/scene path: {entry}")
        else:
            raise SystemExit(f"{path}: entry {i} has unexpected type {type(entry).__name__}")

        p = Path(str(raw))
        if not p.is_absolute():
            cand = path.parent / p
            p = cand if cand.exists() else (Path.cwd() / p)
        if not p.exists():
            msg = f"scene file for '{scene_id}' not found: {p}"
            if allow_missing_scene_files:
                log(f"WARNING (dry-run): {msg}")
            else:
                raise SystemExit(msg)
        if scene_id in seen:
            raise SystemExit(f"{path}: duplicate scene_id '{scene_id}'")
        seen.add(str(scene_id))
        scenes.append((str(scene_id), p))
    if not scenes:
        raise SystemExit(f"{path}: manifest contains no scenes")
    return scenes


# ----------------------------------------------------------------------------
# Payload builders (pure functions — used verbatim by --dry-run)
# ----------------------------------------------------------------------------

def build_tasks(scenes: list[tuple[str, Path]], cfg: dict, campaign: str,
                windows: int, muons: int, base_seed: int) -> list[dict]:
    bucket = cfg["s3"]["bucket"]
    scenes_prefix = cfg["s3"]["scenes_prefix"].strip("/")
    results_prefix = cfg["s3"]["results_prefix"].strip("/")
    tasks = []
    idx = 0
    for scene_id, _ in scenes:
        for w in range(windows):
            tasks.append({
                "index": idx,
                "scene_id": scene_id,
                "scene_s3": f"s3://{bucket}/{scenes_prefix}/{campaign}/{scene_id}.json",
                "out_s3": f"s3://{bucket}/{results_prefix}/{campaign}",
                "window": w,
                "seed": int(base_seed) + idx,
                "nmuons": int(muons),
            })
            idx += 1
    return tasks


def tasks_manifest_bytes(campaign: str, tasks: list[dict]) -> bytes:
    doc = {
        "schema_version": "0.1.0",
        "campaign": campaign,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "n_tasks": len(tasks),
        "tasks": tasks,
    }
    return json.dumps(doc, indent=1).encode()


def build_job_definition(cfg: dict, image: str, muons: int) -> dict:
    b = cfg["batch"]
    container = {
        "image": image,
        # Parameter form: submitting WITHOUT overrides runs one S3-backed
        # window via entrypoint mode `single` (docker/entrypoint.sh).
        "command": ["single", "Ref::scene", "Ref::out",
                    "Ref::nmuons", "Ref::window", "Ref::seed"],
        "resourceRequirements": [
            {"type": "VCPU", "value": str(b.get("vcpus", 1))},
            {"type": "MEMORY", "value": str(b.get("memory_mib", 2048))},
        ],
        "environment": [
            {"name": "AWS_DEFAULT_REGION", "value": cfg["region"]},
            {"name": "AWS_REGION", "value": cfg["region"]},
        ],
    }
    if b.get("job_role_arn"):
        container["jobRoleArn"] = b["job_role_arn"]
    if b.get("execution_role_arn"):
        container["executionRoleArn"] = b["execution_role_arn"]
    return {
        "jobDefinitionName": b["job_definition"],
        "type": "container",
        "parameters": {
            "scene": "s3://REPLACED-PER-JOB/scene.json",
            "out": "s3://REPLACED-PER-JOB/results",
            "nmuons": str(muons),
            "window": "0",
            "seed": "1",
        },
        "containerProperties": container,
        # Retry ONLY Spot reclamations (statusReason "Host EC2 (instance i-...)
        # terminated"); any other failure exits immediately, so a code bug does
        # not re-run 14,400 children `attempts` times. Pattern from the AWS Batch
        # user guide ("Automated job retries").
        "retryStrategy": {
            "attempts": int(b.get("retries", 3)),
            "evaluateOnExit": [
                {"onStatusReason": "Host EC2*", "action": "RETRY"},
                {"onReason": "*", "action": "EXIT"},
            ],
        },
        # Per-attempt wall-clock cap: a hung child must not run until Spot
        # reclaims the host. 2 h is ~8x a 20k-muon window at 25 muons/s/core.
        "timeout": {"attemptDurationSeconds": int(b.get("timeout_seconds", 7200))},
        "platformCapabilities": ["EC2"],
        "propagateTags": True,
        "tags": {"project": "vega4d"},
    }


def build_submissions(cfg: dict, campaign: str, n_tasks: int, tasks_s3: str,
                      job_definition: str, job_name: str) -> list[dict]:
    """One submit_job payload per chunk of <= ARRAY_MAX tasks.

    Array jobs must have size >= 2; a 1-task campaign is submitted as a plain
    job (the entrypoint falls back to VEGA4D_TASK_INDEX=0).
    """
    subs = []
    n_chunks = (n_tasks + ARRAY_MAX - 1) // ARRAY_MAX
    for chunk, offset in enumerate(range(0, n_tasks, ARRAY_MAX)):
        size = min(ARRAY_MAX, n_tasks - offset)
        name = job_name if n_chunks == 1 else f"{job_name}-c{chunk:02d}"
        env = [
            {"name": "VEGA4D_TASKS_S3", "value": tasks_s3},
            {"name": "VEGA4D_TASK_OFFSET", "value": str(offset)},
        ]
        sub = {
            "jobName": JOB_NAME_RE.sub("-", name)[:128],
            "jobQueue": cfg["batch"]["job_queue"],
            "jobDefinition": job_definition,
            "containerOverrides": {"command": ["batch"], "environment": env},
            "tags": {"project": "vega4d", "campaign": campaign},
        }
        if size >= 2:
            sub["arrayProperties"] = {"size": size}
        else:
            env.append({"name": "VEGA4D_TASK_INDEX", "value": "0"})
        subs.append(sub)
    return subs


def build_sync_plan(scenes: list[tuple[str, Path]], cfg: dict, campaign: str) -> list[tuple[Path, str]]:
    prefix = cfg["s3"]["scenes_prefix"].strip("/")
    return [(p, f"{prefix}/{campaign}/{sid}.json") for sid, p in scenes]


# ----------------------------------------------------------------------------
# AWS actions (boto3 imported lazily so --dry-run works without it)
# ----------------------------------------------------------------------------

def sync_scenes(s3, bucket: str, plan: list[tuple[Path, str]]) -> None:
    from botocore.exceptions import ClientError
    uploaded = skipped = 0
    for local, key in plan:
        try:
            head = s3.head_object(Bucket=bucket, Key=key)
            if head["ContentLength"] == local.stat().st_size:
                skipped += 1
                continue
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise
        s3.upload_file(str(local), bucket, key)
        uploaded += 1
    log(f"scene sync: {uploaded} uploaded, {skipped} up-to-date (size match)")


def preflight(session, cfg: dict, image: str, bucket: str) -> None:
    """Fail BEFORE any mutation if config, account and region disagree.

    Catches the classic split-brain: infrastructure created in the CLI's default
    region while aws_config.yaml points elsewhere, or a job role / image that
    belongs to another account.
    """
    account = session.client("sts").get_caller_identity()["Account"]
    for what, val in (("ecr_image", image),
                      ("batch.job_role_arn", cfg["batch"].get("job_role_arn", ""))):
        if val and account not in str(val):
            raise SystemExit(f"preflight: {what} '{val}' does not belong to account {account}")
    queue = cfg["batch"]["job_queue"]
    queues = session.client("batch").describe_job_queues(jobQueues=[queue])["jobQueues"]
    if not queues or queues[0].get("state") != "ENABLED" or queues[0].get("status") != "VALID":
        raise SystemExit(f"preflight: job queue '{queue}' is not ENABLED/VALID in region "
                         f"{cfg['region']} — was it created in another region? "
                         "(scripts/aws_batch_setup.sh reads the region from the same YAML)")
    try:
        session.client("s3").head_bucket(Bucket=bucket)
    except Exception as exc:  # noqa: BLE001 — any failure here means: do not proceed
        raise SystemExit(f"preflight: cannot access s3://{bucket}: {exc}")
    log(f"preflight ok: account {account}, region {cfg['region']}, queue {queue}, bucket {bucket}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", default="data/scenes/campaign_manifest.json",
                        help="campaign_manifest.json from vega4d-genscenes")
    parser.add_argument("--config", default="aws/aws_config.yaml",
                        help="aws_config.yaml (region, bucket, queue, ...)")
    parser.add_argument("--image", default=None,
                        help="override ecr_image from the config")
    parser.add_argument("--campaign", default=None,
                        help="override campaign.name (S3 namespacing)")
    parser.add_argument("--windows", type=int, default=None,
                        help="override campaign.windows (K per scene)")
    parser.add_argument("--muons", type=int, default=None,
                        help="override campaign.muons_per_window (N per window)")
    parser.add_argument("--seed", type=int, default=None,
                        help="override campaign.base_seed")
    parser.add_argument("--limit-trajectories", type=int, default=None,
                        help="use only the first N trajectories of the manifest "
                             "(pilot slices; combine with --campaign)")
    parser.add_argument("--job-name", default=None,
                        help="Batch job name (default: vega4d-<campaign>-<utc timestamp>)")
    parser.add_argument("--no-sync", action="store_true",
                        help="skip scene upload (assume already on S3)")
    parser.add_argument("--no-register", action="store_true",
                        help="do not register a new job-definition revision; "
                             "use the latest active one")
    parser.add_argument("--dry-run", action="store_true",
                        help="print all payloads; make no AWS calls")
    args = parser.parse_args(argv)

    cfg = load_config(Path(args.config))
    campaign = args.campaign or cfg["campaign"]["name"]
    windows = args.windows if args.windows is not None else int(cfg["campaign"]["windows"])
    muons = args.muons if args.muons is not None else int(cfg["campaign"]["muons_per_window"])
    base_seed = args.seed if args.seed is not None else int(cfg["campaign"]["base_seed"])
    image = args.image or cfg["ecr_image"]
    bucket = cfg["s3"]["bucket"]
    if windows < 1 or muons < 1:
        raise SystemExit("--windows and --muons must be >= 1")

    scenes = load_manifest(Path(args.manifest), allow_missing_scene_files=args.dry_run,
                           limit_trajectories=args.limit_trajectories)

    tasks = build_tasks(scenes, cfg, campaign, windows, muons, base_seed)
    manifest_bytes = tasks_manifest_bytes(campaign, tasks)
    digest = hashlib.sha256(manifest_bytes).hexdigest()[:12]
    campaigns_prefix = cfg["s3"]["campaigns_prefix"].strip("/")
    tasks_key = f"{campaigns_prefix}/{campaign}/tasks-{digest}.json"
    tasks_s3 = f"s3://{bucket}/{tasks_key}"

    sync_plan = build_sync_plan(scenes, cfg, campaign)
    job_def = build_job_definition(cfg, image, muons)
    job_name = args.job_name or f"vega4d-{campaign}-{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}"
    submissions = build_submissions(cfg, campaign, len(tasks), tasks_s3,
                                    job_def["jobDefinitionName"], job_name)

    log(f"campaign '{campaign}': {len(scenes)} scenes x {windows} windows "
        f"= {len(tasks)} tasks ({muons} muons each, "
        f"{len(tasks) * muons:,} primaries total)")

    if args.dry_run:
        heading("config")
        print(json.dumps({"config": args.config, "region": cfg["region"],
                          "bucket": bucket, "image": image,
                          "job_queue": cfg["batch"]["job_queue"]}, indent=2))
        heading(f"scene sync plan ({len(sync_plan)} files -> s3://{bucket}/...)")
        for local, key in sync_plan[:5]:
            print(f"  {local}  ->  s3://{bucket}/{key}")
        if len(sync_plan) > 5:
            print(f"  ... and {len(sync_plan) - 5} more")
        heading(f"tasks manifest -> {tasks_s3}")
        preview = tasks[:3] + ([tasks[-1]] if len(tasks) > 3 else [])
        print(json.dumps(preview, indent=2))
        print(f"  ({len(tasks)} tasks total)")
        heading("register_job_definition payload")
        print(json.dumps(job_def, indent=2))
        heading(f"submit_job payload(s) ({len(submissions)})")
        print(json.dumps(submissions, indent=2))
        print("\nDRY RUN: no AWS calls were made.")
        return 0

    if "123456789012" in image or "123456789012" in str(cfg["batch"].get("job_role_arn", "")):
        raise SystemExit(f"{args.config}: still contains the placeholder account id 123456789012 "
                         "in ecr_image / batch.job_role_arn — fill in the values printed by "
                         "scripts/aws_batch_setup.sh and scripts/aws_bootstrap.sh first")

    import boto3  # deferred so --dry-run never needs it
    session = boto3.session.Session(region_name=cfg["region"])
    s3 = session.client("s3")
    batch = session.client("batch")
    preflight(session, cfg, image, bucket)

    if args.no_sync:
        log("scene sync skipped (--no-sync)")
    else:
        sync_scenes(s3, bucket, sync_plan)

    s3.put_object(Bucket=bucket, Key=tasks_key, Body=manifest_bytes,
                  ContentType="application/json")
    log(f"task manifest uploaded: {tasks_s3}")

    if args.no_register:
        job_definition = job_def["jobDefinitionName"]
        log(f"using latest active revision of job definition '{job_definition}'")
    else:
        resp = batch.register_job_definition(**job_def)
        job_definition = f"{resp['jobDefinitionName']}:{resp['revision']}"
        log(f"registered job definition {job_definition}")

    job_ids = []
    for sub in submissions:
        sub["jobDefinition"] = job_definition
        resp = batch.submit_job(**sub)
        job_ids.append(resp["jobId"])
        arr = sub.get("arrayProperties", {}).get("size", 1)
        log(f"submitted {resp['jobName']} (jobId={resp['jobId']}, children={arr})")

    print(json.dumps({"campaign": campaign, "job_ids": job_ids,
                      "tasks": len(tasks), "tasks_s3": tasks_s3,
                      "results_s3": tasks[0]["out_s3"]}, indent=2))
    log("monitor:  aws batch list-jobs --job-queue "
        f"{cfg['batch']['job_queue']} --array-job-id {job_ids[0]}")
    log(f"fetch:    python aws/fetch_results.py --config {args.config} --campaign {campaign}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
