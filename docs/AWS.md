# AWS Batch campaigns (condensed)

Full walkthrough with IAM/CE creation commands: `aws/README.md`. This is the
operator's crib sheet.

## The five commands

```bash
# 0. once: build + push the image (docker/README.md), create bucket/CE/queue/roles
docker build -f docker/Dockerfile -t vega4d:latest .        # 30–60+ min, ~6–8 GB
# push to ECR, then edit aws/aws_config.yaml (region, bucket, image, queue, job role)

# 1. scenes (local)
vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes

# 2. sanity: prints sync plan / tasks / job definition / submit payloads, no AWS calls
python aws/submit_campaign.py --manifest data/scenes/campaign_manifest.json \
  --config aws/aws_config.yaml --dry-run

# 3. submit (S3 sync + job definition + ARRAY job over scene×window)
python aws/submit_campaign.py --manifest data/scenes/campaign_manifest.json \
  --config aws/aws_config.yaml

# 4. fetch + verify (pairs, gzip, meta keys), then featurize locally
python aws/fetch_results.py --config aws/aws_config.yaml --dest data/hits
vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets
```

Mechanics: one Batch array child per `(scene, window)`; children share one
environment, so each picks its task from an S3 task manifest via
`AWS_BATCH_JOB_ARRAY_INDEX` (entrypoint mode `batch`); seeds are
`base_seed + task_index`, outputs are the contract-named
`hits_{scene_id}_w{www}.csv.gz` + `.meta.json` under
`s3://bucket/results/<campaign>/`. Campaigns > 10,000 tasks are chunked into
multiple array jobs automatically; spot interruptions are retried
(`batch.retries`) — windows are idempotent.

## Cost table

Anchor (measured, paper 1): **900 volumes × 5,000 muons = 4.5 M muons ≈ $30**
on 1-vCPU/2-GB spot Batch jobs ⇒ **≈ $6.7 per million muons**. Scale linearly
in total primaries (`scenes × windows × muons_per_window`):

| campaign | scenes × windows | muons/window | total muons | linear est. | expected (spot) |
|---|---|---|---|---|---|
| demo | 16 | 2,000 | 3.2 × 10⁴ | $0.2 | < $1 |
| pilot (20 traj × 12 steps × 4 w) | 960 | 5,000 | 4.8 × 10⁶ | $32 | $15 – 65 |
| mid (100 × 12 × 4) | 4,800 | 10,000 | 4.8 × 10⁷ | $320 | $150 – 650 |
| full (300 × 12 × 4) | 14,400 | 20,000 | 2.88 × 10⁸ (64× anchor) | $1,920 | **$500 – 2,000** |

Assumptions (details in `aws/README.md` §8): linear scaling from the measured
anchor; full-spectrum muons cost up to ~1.5–2× more CPU each while newer spot
capacity is cheaper per core-hour (effects partially cancel — the range covers
both plus spot variance); overhead amortized at ≥ 5k muons/window; excludes
ECR/S3 storage, logs, and ~$5–10 egress if results are downloaded out of AWS.

Pre-flight rule: dry-run prints total primaries — **multiply by $6.7/million
before submitting.**
