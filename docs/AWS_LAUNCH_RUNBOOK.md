# AWS Launch Runbook — from a clean account to the Geant4 gold tier

*Written 2026-10-20 after the deployment audit (5 blockers, 14 high). Every
command below was either run in a clean container against this repository
(Python, bash, C++ validator, dry runs) or is a standard AWS CLI call; the
Geant4 image build and the live Batch submission are the two things that can
only be verified on your side, and the runbook has a gate for each.*

**What goes to AWS and what does not.** AWS Batch runs the *Geant4* tier only:
six calibration blocks and the 72-scene gold slice (`configs/campaign_gold_geant4.yaml`).
The laptop pilot and the benchmark bulk run on the fast engine on your own
machine or one big EC2 box (`vega4d-simulate --jobs N`), never through Batch.
The December preprint's Figure 1 comes from the pilot, so **step 3 is the one
that cannot slip**; everything AWS-related can run in parallel with it.

Budget for the whole AWS part, measured in step 9 before you commit: roughly
$100–250 (throughput model) with a hard ceiling you set yourself in step 1.

---

## Step 0 — Merge this patch, run the tests (laptop, 10 min)

```bash
cd ~/project_antares/vega4d
git checkout -b aws-launch
git apply --check -p1 ../antares_2026-10-20.patch && git apply -p1 ../antares_2026-10-20.patch   # or: patch -p1 < ../antares_2026-10-20.patch
pip install -e ".[dev]"
pytest -q                                   # expect: 122 passed
bash scripts/test_cpp.sh                     # expect: ALL TESTS PASSED
bash scripts/validate_scenes.sh data_full/scenes   # expect: validated 3600 scene(s): 3600 ok, 0 rejected
git add -A && git commit -m "AWS launch: audit blockers fixed, tiered Batch campaigns, runbook"
```

What the patch fixed (audit numbering): **#1** submitter reads the nested
manifest; **#2** IAM template attachable, rendered per principal; **#3**
engine stdout no longer captured as the hits path, incomplete windows refused;
**#4** 64 crack/delamination scenes: defects are clipped to the block in Geant4
exactly as the Python ground truth is, validator accepts them; **#5** pilot
gate is a single command (step 3). High-severity: one region enforced, placeholder
and root-user refusal, architecture preflight, Spot-only retries, per-attempt
timeout, completeness check with a repair manifest, Geant4 thread pinning, run
records, and tests over the whole AWS path.

If the git tree already contains the Sept 22 patch, `git apply` will report
conflicts on the files both patches touch (`aws/submit_campaign.py`,
`src/vega4d/fastsim/cli.py`, `scripts/slice_manifest.py`,
`scripts/make_calibration_scenes.py`, `scripts/estimate_campaign.py`, the
three tier configs, `campaign_full.yaml`, `aws/aws_config.yaml`, `README.md`).
In that case unzip `project_antares_vega4d_2026-10-20.zip` over the tree
instead — it is the October state and supersedes September's.

---

## Step 1 — Account hygiene (AWS console, you alone, 30 min, tonight)

Do this before any script touches the account. Nothing here is optional.

1. **Delete the plaintext credentials file** the audit found in `~/Downloads`
   (`ls ~/Downloads | grep -i -E 'credential|accessKey|rootkey'`; shred it).
2. **Root user:** IAM → *My security credentials* → **delete** every root
   access key; enable **MFA** on root. You will not use root again.
3. **Unused admin key:** IAM → Users → the user with the admin key →
   *Security credentials* → **deactivate, then delete** the key.
4. **Create one admin identity for setup** (used only in steps 7–8):
   IAM user `vega4d-admin`, console + CLI access, `AdministratorAccess`, **MFA
   required**. Create an access key, store it only in `~/.aws/credentials`
   under profile `vega4d-admin` (`chmod 600`). Delete it after step 8.
5. **Create the day-to-day operator:** IAM user `vega4d-operator`, CLI access
   only. Its policy is rendered in step 7 (it cannot be attached before the
   bucket and job role exist). Store its key under profile `vega4d-operator`.
6. **Hard spending ceiling:** Billing → Budgets → *Create budget* → Cost
   budget, monthly, **$300**, alerts at 50/80/100 % to your email. Also Billing
   → *Billing preferences* → enable *Receive Free Tier / CloudWatch billing
   alerts*. (A budget alerts; it does not stop spend — the compute-environment
   `maxvCpus` and the job timeout are the actual brakes.)
7. **Region:** pick **us-east-1** (deepest Graviton Spot pools; the config is
   already set to it). `aws configure set region us-east-1 --profile vega4d-admin`
   and the same for `vega4d-operator`. One region for S3, ECR, Batch and CLI
   — the scripts refuse anything else.

Check: `aws sts get-caller-identity --profile vega4d-admin` returns an ARN
ending in `user/vega4d-admin`, not `:root`.

---

## Step 2 — Quota requests (console, 5 min, tonight — they take hours to days)

Service Quotas → Amazon EC2:

| quota                                                        | code         | default | request |
|--------------------------------------------------------------|--------------|---------|---------|
| All Standard (A, C, D, H, I, M, R, T, Z) **Spot** Instance Requests (vCPUs) | L-34B43A08 | 32 (new accounts) | **256** |
| Running **On-Demand** Standard instances (vCPUs)              | L-1216C47A   | often 5–32 | **32** (for the image builder in step 5) |

```bash
aws service-quotas get-service-quota --service-code ec2 --quota-code L-34B43A08 --profile vega4d-admin --query 'Quota.Value'
aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-34B43A08 --desired-value 256 --profile vega4d-admin
```

At 32 Spot vCPUs the gold tier still finishes — in ~8 days instead of ~1.
Nothing waits on this quota except the final launch.

---

## Step 3 — The laptop pilot (fast engine, no AWS; launch tonight, runs overnight)

This produces Figure 1 and the data the preprint's v1 is written from.

```bash
cd ~/project_antares/vega4d
python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json \
    --per-kind 2 --copy --out data_full/scenes_pilot/campaign_manifest.json
#   -> 12 trajectories, 144 scenes, scene JSON + GT copied into data_full/scenes_pilot/

vega4d-simulate --engine fastsim --scenes data_full/scenes_pilot \
    --manifest data_full/scenes_pilot/campaign_manifest.json \
    --config configs/campaign_pilot_fastsim.yaml --jobs 8 --out data_full/hits_pilot
#   144 scenes x 4 windows x 1,000,000 primaries; ~3-4 h on 8 cores

vega4d-featurize --scenes data_full/scenes_pilot --hits data_full/hits_pilot \
    --out data_full/datasets_pilot --config configs/campaign_pilot_fastsim.yaml
#   -> data_full/datasets_pilot/traj_0001.h5 ... traj_0012.h5
```

Pass criterion: 12 `traj_*.h5` files, each with `features_s1 [12, 4, 9, 20, 20, 20]`,
`features_s2 [12, 4, 40, 20, 20, 20]`, `labels`, `change` and `frac` `[12, 20, 20, 20]`
(verified end-to-end in the container at 2,000 muons; only the muon count
differs). Send me `traj_0002.h5` (delamination) and `traj_0006.h5` (healthy).

---

## Step 4 — Fill in `aws/aws_config.yaml` (laptop, 5 min)

```yaml
region: us-east-1
s3.bucket: vega4d-campaigns-<ACCOUNT_ID>      # bucket names are global; suffix the 12-digit id
ecr_image: <filled in step 5 — use the git-sha tag, not :latest>
batch.image_arch: arm64                       # Apple-Silicon or Graviton build
batch.job_role_arn: <printed by step 7>
batch.geant4_muons_per_sec: 25                # replaced by the measurement in step 6
```

Leave `campaign:` as it is (gold tier defaults). `--dry-run` works with
placeholders; a real submission refuses them.

---

## Step 5 — Build and push the Geant4 image (first time it has ever been built)

The build needs ~30 GB of Docker scratch and 30–60 min on 8–16 fast cores;
the push is ~7 GB. Two ways; **B is recommended** (faster push, no fight with
the laptop's disk, and the image is native arm64 for Graviton).

**A — on the Mac (Apple Silicon = native arm64).**
`docker system prune -af` first (the audit measured 58 GB reclaimable), then
`bash scripts/aws_bootstrap.sh us-east-1` with `AWS_PROFILE=vega4d-admin`.
Expect 30–60 min build + a long push on a home uplink.

**B — on a Graviton builder in us-east-1 (recommended, ~$2).**

1. EC2 → Launch instance: name `vega4d-builder`, AMI **Ubuntu Server 22.04
   LTS (arm64)**, type **c7g.4xlarge** (16 vCPU; use c7g.2xlarge if the
   On-Demand quota from step 2 is still 8), root volume **120 GB gp3**, an
   IAM instance profile with `AmazonEC2ContainerRegistryPowerUser` (so no
   access keys ever touch the box), your SSH key. On-Demand, not Spot (a
   reclaimed builder loses the build).
2. On the box:
   ```bash
   sudo apt-get update && sudo apt-get install -y docker.io git unzip python3-yaml
   sudo usermod -aG docker ubuntu && newgrp docker
   curl -sSL https://awscli.amazonaws.com/awscli-exe-linux-aarch64.zip -o awscli.zip && unzip -q awscli.zip && sudo ./aws/install
   aws configure set region us-east-1          # credentials come from the instance profile
   git clone <your repo URL> project_antares && cd project_antares/vega4d   # or scp the zip
   bash scripts/aws_bootstrap.sh us-east-1
   ```
   The script creates the ECR repo, builds `linux/arm64`, verifies the built
   architecture, tags `:latest` and `:<git-sha>`, pushes both, and prints the
   URIs. Put the **sha-tagged** URI into `aws/aws_config.yaml → ecr_image`.
3. **Do step 6 on the same box before terminating it**, then EC2 → *Terminate*
   `vega4d-builder` (a stopped instance still bills its 120 GB volume).

If the C++ does not compile against Geant4 11.2.2, paste the first error to
me or to Claude Code; `sim/` has never met a real Geant4 install and the fix
is usually an include or a CMake find_package line. The one piece of new C++
in this patch (`G4IntersectionSolid` clipping in `DetectorConstruction.cc`)
uses the same transform idiom as the existing `G4SubtractionSolid` calls.

---

## Step 6 — Smoke test and measure throughput (on the builder or the Mac, 20 min)

```bash
mkdir -p smoke && cp data_full/scenes/traj_0001_t00.json data_full/scenes/traj_0261_t10.json smoke/
# 1) a normal scene — the physics gate
time docker run --rm -v "$PWD/smoke:/work/smoke" vega4d:latest \
    sim --scene smoke/traj_0001_t00.json --out smoke/hits_traj_0001_t00_w000.csv.gz --nmuons 20000 --seed 1
# 2) one of the 64 formerly-rejected crack scenes — the clipping gate (must run, no overlap warnings)
docker run --rm -v "$PWD/smoke:/work/smoke" vega4d:latest \
    sim --scene smoke/traj_0261_t10.json --out smoke/hits_traj_0261_t10_w000.csv.gz --nmuons 2000 --seed 1
# 3) the container's own suite
docker run --rm vega4d:latest test -q
```

Record **muons per second** = 20,000 / (wall seconds of run 1 minus the
~20–40 s Geant4 start-up). Put it into `aws/aws_config.yaml →
batch.geant4_muons_per_sec`. Decision rule for the window size:

| measured μ/s | windows × primaries per scene (same 5 × 10⁶ exposure) | child wall time |
|--------------|---------------------------------------------------------|-----------------|
| ≥ 20         | 10 × 500,000 (config default)                           | ≤ 7 h           |
| 10–20        | 20 × 250,000                                            | ≤ 7 h           |
| < 10         | 40 × 125,000 — and tell me; the cost model changes      | ≤ 3.5 h         |

The submitter refuses a window whose predicted wall time exceeds 80 % of
`timeout_hours`, so this table is enforced, not advisory.

Pass criteria: run 1 writes `hits_traj_0001_t00_w000.csv.gz` **and**
`.meta.json` with `n_primaries: 20000`; run 2 exits 0 with no
`GeomNav`/overlap warnings; run 3 passes. Also run
`python3 scripts/estimate_campaign.py --engine geant4 --mups <measured> --trajectories 6 --steps 12 --windows 10 --muons 500000`
and keep the core-hour figure for the budget.

---

## Step 7 — Create the Batch environment (laptop, `vega4d-admin` profile, 15 min)

```bash
export AWS_PROFILE=vega4d-admin
bash scripts/aws_batch_setup.sh --dry-run         # read every command it will run
bash scripts/aws_batch_setup.sh                   # bucket, ecsInstanceRole, job role + rendered policy,
                                                  # Graviton Spot compute environment, queue
```

It prints `job role: arn:aws:iam::<ACCOUNT>:role/vega4d-batch-job-role` —
copy it into `aws/aws_config.yaml → batch.job_role_arn`. Then give the
operator its policy and stop using the admin profile:

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
python3 aws/render_iam_policy.py --bucket vega4d-campaigns-$ACCOUNT --region us-east-1 \
    --account $ACCOUNT --for operator > /tmp/vega4d-operator.json
aws iam put-user-policy --user-name vega4d-operator --policy-name vega4d-operator \
    --policy-document file:///tmp/vega4d-operator.json
export AWS_PROFILE=vega4d-operator
aws batch describe-job-queues --job-queues vega4d-queue --query 'jobQueues[0].[state,status]'   # ENABLED VALID
```

---

## Step 8 — Dry runs (laptop, 2 min, no AWS calls)

```bash
python3 scripts/make_calibration_scenes.py --out data_full/scenes_calib     # 6 blocks + calib_manifest.json
python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json --per-kind 1 \
    --out data_full/scenes/gold_manifest.json                                 # 72 scenes
bash scripts/validate_scenes.sh data_full/scenes_calib data_full/scenes       # 0 rejected

python3 aws/submit_campaign.py --config aws/aws_config.yaml --dry-run \
    --manifest data_full/scenes_calib/calib_manifest.json --campaign vega4d_rehearsal --windows 1 --muons 20000
python3 aws/submit_campaign.py --config aws/aws_config.yaml --dry-run \
    --manifest data_full/scenes_calib/calib_manifest.json --campaign vega4d_calib_v1 --windows 40 --muons 500000
python3 aws/submit_campaign.py --config aws/aws_config.yaml --dry-run \
    --manifest data_full/scenes/gold_manifest.json                             # campaign vega4d_gold_v1
```

Read the three `budget` lines. Model (a) is the one that applies at 500,000
primaries per child; model (b) is the paper-1 anchor, inflated by per-child
overhead at 5,000 muons. Step 9 settles it with a real bill.

---

## Step 9 — Rehearsal: 6 children, < $1 (the audit's "pilot gate")

```bash
export AWS_PROFILE=vega4d-operator
python3 aws/submit_campaign.py --config aws/aws_config.yaml \
    --manifest data_full/scenes_calib/calib_manifest.json --campaign vega4d_rehearsal --windows 1 --muons 20000
# -> prints job id(s); writes campaign_runs/vega4d_rehearsal-<digest>.json
aws batch list-jobs --job-queue vega4d-queue --job-status RUNNABLE          # first child moves within ~5 min
aws batch list-jobs --array-job-id <jobId> --job-status FAILED              # must stay empty
aws logs tail /aws/batch/job --follow --since 10m                           # '[vega4d] task done: ...' x 6
python3 aws/fetch_results.py --config aws/aws_config.yaml --campaign vega4d_rehearsal --dest data_full/hits_rehearsal
# expect: 'no integrity problems found' and 'campaign complete: every submitted window is present and valid'
```

Pass criteria: 6/6 children `SUCCEEDED`, exit 0 from `fetch_results.py`,
each sidecar `n_primaries: 20000`, and the child's log shows a runtime
consistent with step 6's μ/s. The next morning: Billing → Cost Explorer →
filter service *EC2-Instances (Spot)* for the day; divide by 120,000
primaries → your real $ per million. Replace both cost models with it.

If a child fails: `aws batch describe-jobs --jobs <childId> --query 'jobs[0].[status,statusReason,container.exitCode,container.reason]'`.
Exit 2 = scene rejected by the C++ validator (should not happen after step 0);
exit 1 with `engine exited` = Geant4 crash, read the log; `CannotPullContainerError`
= architecture or ECR permission; `exec format error` = image/compute-environment
architecture mismatch (step 7 with `VEGA4D_ARCH` matching the image).

---

## Step 10 — Calibration blocks: 240 children, ~$20–40 at 25 μ/s

```bash
python3 aws/submit_campaign.py --config aws/aws_config.yaml \
    --manifest data_full/scenes_calib/calib_manifest.json --campaign vega4d_calib_v1 --windows 40 --muons 500000
# ~1,300 core-hours: ~2 days at the 32-vCPU quota, ~6 h at 256
python3 aws/fetch_results.py --config aws/aws_config.yaml --campaign vega4d_calib_v1 --dest data_full/hits_calib
```

These six blocks are WP1.4/1.5 of the execution plan: per-material secondary
yields, the spectrum-mode scattering closure, and the absorbed fraction. Send
me the `hits_calib` directory (or its S3 path and a read-only key for a
*different*, listing-only user) and the measured μ/s; the fit into
`fastsim/secondaries.py` is my job.

---

## Step 11 — Gold tier: 720 children, ~$60–120 at 25 μ/s

Only after step 9 passed and step 10's bill matched the model.

```bash
python3 aws/submit_campaign.py --config aws/aws_config.yaml --manifest data_full/scenes/gold_manifest.json
# campaign vega4d_gold_v1: 72 scenes x 10 windows x 500,000; ~4,000-6,000 core-hours
#   at 256 Spot vCPUs: ~1 day wall; at 32: ~8 days
python3 aws/fetch_results.py --config aws/aws_config.yaml --campaign vega4d_gold_v1 --dest data_full/hits_gold
# exit 3 -> repair the missing windows with identical seeds:
python3 aws/submit_campaign.py --config aws/aws_config.yaml --manifest data_full/scenes/gold_manifest.json \
    --resubmit-tasks data_full/hits_gold/_missing_tasks.json
# then featurize against the gold slice:
python3 scripts/slice_manifest.py data_full/scenes/campaign_manifest.json --per-kind 1 --copy \
    --out data_full/scenes_gold/campaign_manifest.json
vega4d-featurize --scenes data_full/scenes_gold --hits data_full/hits_gold \
    --out data_full/datasets_gold --config configs/campaign_gold_geant4.yaml
```

The ten windows of a gold scene are ten exposure slices of the same structure
state; `vega4d-featurize` stores them along the window axis
(`features_s1 [12, 10, 9, 20, 20, 20]`, `features_s2 [12, 10, 40, 20, 20, 20]`).

---

## Step 12 — Park the account (5 min, whenever a campaign ends)

```bash
aws batch update-compute-environment --compute-environment vega4d-spot-ce --state DISABLED   # or set maxvCpus 0
aws s3 ls s3://vega4d-campaigns-$ACCOUNT --recursive --summarize | tail -2                 # storage you pay for
aws ec2 describe-instances --filters Name=instance-state-name,Values=running --query 'Reservations[].Instances[].InstanceId'  # must be empty
```

Delete `vega4d-admin`'s access key once steps 7–8 are done; keep the user
with MFA for the console. Re-enable the compute environment with
`--state ENABLED` for the next campaign.

---

## Order and parallelism, in one line each

- **Tonight (20 Oct):** step 1 (hygiene), step 2 (quotas), step 3 (pilot, overnight).
- **Tomorrow:** step 0 (merge, tests), step 4 (config), step 5 B (builder), step 6 (measure μ/s) — one sitting, ~2 h of attention.
- **Day 3:** steps 7–9 — environment, dry runs, rehearsal; check the bill the morning after.
- **Day 4:** step 10 (calibration), and step 11 (gold) the moment the rehearsal bill matches the model.
- Send me: the two pilot `.h5` files, the measured μ/s, the rehearsal bill, and
  later the calibration hits. From those I produce Figure 1, the shower
  calibration (WP1.4), the absorption closure (WP1.5), the targeted generator
  (WP1.2) that the bulk tier waits for, and the `T^(-3/2)` extension of `bound.py`.
