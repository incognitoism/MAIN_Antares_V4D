# Running Vega-4D Geant4 campaigns on AWS Batch

Scenes are generated locally, simulated in parallel on AWS Batch (one array
child per `(scene, window)`), and the hits pulled back for local
featurization. Condensed version with the same cost table: `docs/AWS.md`.

```
laptop                        AWS                                laptop
------                        ---                                ------
vega4d-genscenes ──► submit_campaign.py ──► S3 scenes/ ─┐
                                │                       ▼
                                └──► Batch ARRAY job ──► container `batch` mode:
                                     (scene × window)    scene ↓, vega4d_sim, hits ↑
                                                        │
                     fetch_results.py ◄── S3 results/ ◄─┘
                     vega4d-featurize ──► traj_*.h5
```

## 0. Prerequisites

- Image built and pushed to ECR (`docker/README.md`; ~6–8 GB, Geant4 build
  30–60+ min — do it once, then only `sim/`/python changes rebuild fast).
- An S3 bucket for the campaign (same region as the Batch queue).
- `pip install boto3 pyyaml` locally, AWS credentials configured
  (`aws configure` / SSO). `--dry-run` needs neither credentials nor boto3.

## 1. IAM (once)

`aws/iam_policy_min.json` is the union of everything needed, with the
placeholders `__BUCKET__` / `__REGION__` / `__ACCOUNT__` (IAM rejects the raw
file — substitute first; `scripts/aws_batch_setup.sh` does this for the job
role). Split by principal:

| statements                          | attach to                                            |
|-------------------------------------|------------------------------------------------------|
| `S3CampaignBucket*`                 | submitting user **and** the Batch **job role**       |
| `BatchSubmitAndInspect`, `PassJobRoleToBatch` | submitting user (never the account root)   |
| `EcrAuthToken`, `EcrPullVega4d`     | compute-environment **instance role** (`ecsInstanceRole`) |
| `LogsWrite`                         | instance role                                        |
| `LogsRead`                          | submitting user (optional, to tail logs)             |

Create the job role (containers assume it via ECS task role) and put its ARN
in `aws_config.yaml` → `batch.job_role_arn`:

```bash
# scripts/aws_batch_setup.sh does all of this; by hand:
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
sed -e "s/__BUCKET__/vega4d-campaigns/g" -e "s/__REGION__/us-east-1/g" -e "s/__ACCOUNT__/$ACCOUNT/g" \
    aws/iam_policy_min.json > /tmp/vega4d-policy.json
aws accessanalyzer validate-policy --policy-type IDENTITY_POLICY --policy-document file:///tmp/vega4d-policy.json
aws iam create-role --role-name vega4d-batch-job-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
    "Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam put-role-policy --role-name vega4d-batch-job-role \
  --policy-name vega4d-s3 --policy-document file:///tmp/vega4d-policy.json
# (for the job role, trim to the two S3 statements — the script does)
```

## 2. Compute environment + queue (once)

Spot **Graviton (arm64)** — it must match the image architecture that
`scripts/aws_bootstrap.sh` builds, or every child dies with "exec format
error"; `scripts/aws_batch_setup.sh` creates all of this for you. 1-vCPU/2-GB
children pack densely onto whatever spot capacity is cheapest:

```bash
aws batch create-compute-environment \
  --compute-environment-name vega4d-spot-ce \
  --type MANAGED \
  --compute-resources type=SPOT,allocationStrategy=SPOT_PRICE_CAPACITY_OPTIMIZED,\
minvCpus=0,maxvCpus=256,desiredvCpus=0,instanceTypes=c7g,m7g,c6g,m6g,\
subnets=subnet-XXXX,securityGroupIds=sg-XXXX,\
instanceRole=arn:aws:iam::YOUR_ACCOUNT_ID:instance-profile/ecsInstanceRole \
  --service-role arn:aws:iam::YOUR_ACCOUNT_ID:role/aws-service-role/batch.amazonaws.com/AWSServiceRoleForBatch

aws batch create-job-queue --job-queue-name vega4d-queue --priority 1 \
  --compute-environment-order order=1,computeEnvironment=vega4d-spot-ce
```

Notes: `maxvCpus` caps parallelism (256 ⇒ 256 concurrent windows); instances
need ≥ 30 GB EBS or ECS AMI defaults to hold the ~7 GB image; spot
interruptions are absorbed by `batch.retries` (each window is idempotent —
fixed seed, same output name).

## 3. Configure

Edit `aws/aws_config.yaml`: `region`, `s3.bucket`, `ecr_image`,
`batch.job_queue`, `batch.job_definition`, `batch.job_role_arn`, and the
campaign block (`name`, `windows` K, `muons_per_window` N, `base_seed`).

## 4. Generate scenes locally

```bash
vega4d-genscenes --config configs/campaign_demo.yaml --out data/scenes
# -> data/scenes/campaign_manifest.json + {scene_id}.json + {scene_id}_gt.npz
```

## 5. Submit

```bash
# Always dry-run first: prints sync plan, task list, job definition and
# submit payloads. No AWS calls, no boto3 needed.
python aws/submit_campaign.py --manifest data/scenes/campaign_manifest.json \
  --config aws/aws_config.yaml --dry-run

python aws/submit_campaign.py --manifest data/scenes/campaign_manifest.json \
  --config aws/aws_config.yaml
```

What it does: syncs scene JSONs to `s3://bucket/scenes/<campaign>/`, uploads a
task manifest (one entry per scene×window: `scene_id, scene_s3, out_s3,
window, seed = base_seed + task_index, nmuons`), registers a job-definition
revision for the ECR image, submits an ARRAY job (chunked if > 10,000 tasks;
plain job if exactly 1). Each child runs `docker/entrypoint.sh batch`, picks
its task via `AWS_BATCH_JOB_ARRAY_INDEX` (+ `VEGA4D_TASK_OFFSET`), and uploads
`hits_{scene_id}_w{www}.csv.gz` + `.meta.json` to
`s3://bucket/results/<campaign>/`. (AWS Batch array children share one
environment, so "per-child variables" are realized with the array-index +
task-manifest pattern.) The job definition also carries `parameters`
(`scene, out, nmuons, window, seed`) so a single ad-hoc window can be run with
`aws batch submit-job --parameters scene=s3://...,out=s3://...,...` using the
default `single` command.

## 6. Monitor

```bash
aws batch describe-jobs --jobs <jobId>
aws batch list-jobs --array-job-id <jobId> --job-status FAILED
aws logs tail /aws/batch/job --follow          # container stdout/stderr
```

## 7. Fetch + featurize

```bash
python aws/fetch_results.py --config aws/aws_config.yaml --dest data/hits
# exit 2 + report if any hits/meta pair is missing, truncated, or invalid
vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets
```

## 8. Cost math

**Anchor (measured, paper 1):** 900 volumes × 5,000 muons = **4.5 M muons ≈
$30** on 1-vCPU / 2-GB AWS Batch jobs (spot, `optimal` mix) ⇒ **≈ $6.7 per
million muons, all-in**. Everything below scales that anchor linearly in total
primaries: `cost ≈ $6.7e-6 × N_scenes × K_windows × N_muons`.

| campaign | trajectories × steps × windows | muons/window | total muons | × paper-1 | linear est. | expected range (spot) |
|---|---|---|---|---|---|---|
| demo (`configs/campaign_demo.yaml`) | 2 × 4 × 2 = 16 | 2,000 | 3.2 × 10⁴ | 0.007× | $0.2 | < $1 |
| pilot | 20 × 12 × 4 = 960 | 5,000 | 4.8 × 10⁶ | 1.1× | $32 | $15 – 65 |
| mid | 100 × 12 × 4 = 4,800 | 10,000 | 4.8 × 10⁷ | 10.7× | $320 | $150 – 650 |
| full (paper 2 target) | 300 × 12 × 4 = 14,400 | 20,000 | 2.88 × 10⁸ | 64× | $1,920 | **$500 – 2,000** |

Assumptions (all explicit — re-derive if any changes):

1. **Linear scaling in muons** from the measured $30 anchor; per-muon CPU cost
   comparable to paper 1. The full Gaisser spectrum (0.2–500 GeV) tracks more
   energetic muons and larger showers than paper-1's 4 GeV mode — up to
   ~1.5–2× per muon — while newer spot instance generations are typically
   cheaper per delivered core-hour than the paper-1 mix; the two effects
   partially cancel. The range brackets both plus spot-price variance.
2. 1 vCPU / 2 GB children; per-child overhead (scene download, S3 upload,
   process start) is amortized for ≥ 5,000 muons/window; image pull is
   per-instance, not per-child.
3. `retries: 2` re-runs of spot-interrupted children: budget a few % extra.
4. Excluded fixed costs: ECR storage (~$0.70/month for a 7 GB image), S3
   storage (full campaign results are tens of GB, ~$0.02/GB-month), CloudWatch
   logs (a few $), and download egress (~$0.09/GB ⇒ roughly $5–10 for a full
   campaign if you pull results out of AWS; $0 if you featurize in-region).
5. The 14,400-task full campaign fits in two array jobs (10,000-child limit);
   `submit_campaign.py` chunks automatically.

Rule of thumb: **check the dry-run's "total primaries" line and multiply by
$6.7 per million** before submitting anything.
