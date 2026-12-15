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

**Step-by-step with account hygiene: `docs/AWS_LAUNCH_RUNBOOK.md` steps 1–2.**

`aws/iam_policy_min.json` is a *template* with three placeholders
(`BUCKET_NAME`, `REGION_NAME`, `ACCOUNT_ID`); IAM rejects it as-is. Render it
per principal with `aws/render_iam_policy.py` (`scripts/aws_batch_setup.sh`
does this for the job role). Split by principal:

| statements                          | attach to                                            |
|-------------------------------------|------------------------------------------------------|
| `S3CampaignBucket*`                 | submitting user **and** the Batch **job role**       |
| `BatchSubmitAndInspect`, `PassJobRoleToBatch` | submitting user (never the account root)   |
| `EcrAuthToken`, `EcrPullVega4d`     | compute-environment **instance role** (`ecsInstanceRole`) |
| `LogsWrite`                         | instance role                                        |
| `LogsRead`                          | submitting user (optional, to tail logs)             |


| `--for`     | statements                                                        | attach to                                   |
|-------------|-------------------------------------------------------------------|---------------------------------------------|
| `job-role`  | `S3CampaignBucket*`                                               | the Batch **job role** (containers)         |
| `operator`  | `S3CampaignBucket*`, `BatchSubmitAndInspect`, `PassJobRoleToBatch`, `LogsRead` | the IAM user/role that submits and fetches |
| `instance`  | `EcrAuthToken`, `EcrPullVega4d`, `LogsWrite`                      | `ecsInstanceRole` (already covered by the AWS managed policy `AmazonEC2ContainerServiceforEC2Role`) |

`scripts/aws_batch_setup.sh` creates the job role and attaches the rendered
`job-role` policy itself. For the operator:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
python3 aws/render_iam_policy.py --bucket vega4d-campaigns-$ACCOUNT --region us-east-1 \
    --account $ACCOUNT --for operator > /tmp/vega4d-operator.json
aws iam put-user-policy --user-name vega4d-operator --policy-name vega4d-operator \
    --policy-document file:///tmp/vega4d-operator.json
```

Never run campaigns as the account root user: both `aws_batch_setup.sh` and
`submit_campaign.py` refuse to.

## 2. Compute environment + queue (once)

Use the script — it creates the bucket, the roles, the compute environment and
the queue idempotently, in the region of `aws/aws_config.yaml`, with instance
types that match `batch.image_arch` (Graviton for arm64 images built on
Apple Silicon or a Graviton builder; `VEGA4D_ARCH=amd64` for x86):

```bash
bash scripts/aws_batch_setup.sh --dry-run        # prints every command
bash scripts/aws_batch_setup.sh                  # region from the config; maxvCpus 256
```

Do **not** use the `instanceTypes=optimal` recipe from older versions of this
README: `optimal` is x86 and an arm64 image fails on it with `exec format
error` on every child. `submit_campaign.py` checks the image architecture
against the queue's compute environments before submitting.

Notes: `maxvCpus` caps parallelism but your **Spot vCPU quota** caps it first
(new accounts: 32; request 256 under Service Quotas → EC2 → *All Standard
Spot Instance Requests*, code L-34B43A08). Instances need ≥ 30 GB EBS (the
ECS-optimized AMI default) for the ~7 GB image. Spot interruptions are retried
(`evaluateOnExit` retries only infrastructure failures; a child that fails on
its own exits for good).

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
# exit 2: integrity problems (truncated gzip, bad/missing sidecar)
# exit 3: incomplete — some submitted (scene, window) pairs never came back;
#         the missing ones are written to data/hits/_missing_tasks.json
python aws/submit_campaign.py --config aws/aws_config.yaml --manifest <scene manifest> \
    --campaign <campaign> --resubmit-tasks data/hits/_missing_tasks.json   # same seeds -> same outputs
vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets
```

The expected task set comes from `campaign_runs/<campaign>-<digest>.json`,
written by `submit_campaign.py` at submission (or pass `--tasks s3://...`).

## 8. Cost math — two models, measure before you believe either

**Model (b), the paper-1 billed anchor:** 900 volumes × 5,000 muons = 4.5 M
muons ≈ $30, i.e. ≈ $6.7 per million primaries. At 5,000 muons per child that
figure is dominated by *per-child overhead* (image pull, container start,
Geant4 dataset initialisation — minutes each), not by physics. Scaling it
linearly to 10⁸–10⁹ primaries overstates the cost by an order of magnitude.

**Model (a), throughput:** at the paper-1 anchor of ~25 muons/s/core and
$0.015–0.03 per Graviton Spot core-hour, 1 M primaries cost ≈ $0.17–0.33 —
*if* the full Gaisser spectrum with showers really runs at 25 muons/s in this
app, which has never been measured.

`submit_campaign.py` prints both for every campaign. The rehearsal in
`docs/AWS_LAUNCH_RUNBOOK.md` (step 9) measures the real muons/s and the real
bill; put the measured throughput into `batch.geant4_muons_per_sec` and read
Cost Explorer the next day before launching the gold tier.

| campaign (Batch = Geant4 only)            | children | primaries | model (a)   | model (b) |
|-------------------------------------------|----------|-----------|-------------|-----------|
| rehearsal: 6 calib blocks × 1 × 20,000    | 6        | 1.2 × 10⁵ | < $1        | ~$1       |
| calibration: 6 blocks × 40 × 500,000      | 240      | 1.2 × 10⁸ | $20–40      | ~$800     |
| gold: 72 scenes × 10 × 500,000            | 720      | 3.6 × 10⁸ | $60–120     | ~$2,400   |
| ~~full_v1 Geant4 bulk~~ (superseded)      | 14,400   | 2.9 × 10⁸ | —           | —         |

Excluded fixed costs: ECR storage (~$0.70/month for a 7 GB image), S3
(tens of GB, ~$0.02/GB-month), CloudWatch logs (a few $), egress ~$0.09/GB if
you pull results out of AWS (~$2 for the gold tier; $0 if you featurize
in-region). The fast-engine bulk (`configs/campaign_bulk_fastsim.yaml`) does
not go through Batch at all.
