> **SUPERSEDED on 2026-10-20 by `docs/AWS_LAUNCH_RUNBOOK.md`.** The campaign
> described here (14,400 Geant4 children of 20,000 primaries) was retired in
> September: it buys 21 seconds of detector exposure per window
> (`docs/ANTARES_EXECUTION_PLAN.md` §2), and the October audit found five
> blockers in the path below (manifest format, IAM template, entrypoint
> stdout, 64 rejected scenes, the pilot snippet). The new runbook carries the
> tiered design (rehearsal → calibration blocks → gold tier on Batch; pilot and
> bulk on the fast engine). Kept for history only; do not run sections 6–8.

# Full Campaign Runbook — vega4d_full_v1

288 M muons: 300 trajectories × 12 steps × 4 windows × 20,000 primaries.
Scenes + ground truth are already generated (`data_full/scenes/`, 3,600 scenes
+ GT + manifest). Everything below runs from the repo root on your machine.

**Gates: do not skip steps 3–5.** Step 4 is the first time the Geant4 C++
compiles; step 5 is the physics check that protects the campaign budget.

---

## 1. One-time: credentials, region, quota (you, ~10 min)

Run the campaign as a **scoped IAM identity, never the account root user**
(the scripts refuse root unless `VEGA4D_ALLOW_ROOT=1`). The `vega4d-admin`
IAM user already exists: give it an access key + MFA, attach the submitter
statements of `aws/iam_policy_min.json` (`S3CampaignBucket*`,
`BatchSubmitAndInspect`, `PassJobRoleToBatch`, `LogsRead`, placeholders
substituted), and delete any root access keys.

```bash
aws configure                 # vega4d-admin key + secret; region = the `region:` in aws/aws_config.yaml
aws sts get-caller-identity   # must print ...:user/vega4d-admin, not ...:root
```

Pick the region **once** in `aws/aws_config.yaml` (`region:`); every script
reads it from there. Then check the Spot vCPU quota in that region and request
256 before the campaign (1–2 business days; the default 32 means ~6 days of
wall time instead of ~19 h):

```bash
aws service-quotas get-service-quota --service-code ec2 --quota-code L-34B43A08 --query Quota.Value
aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-34B43A08 --desired-value 256
```

## 2. One-time: Batch environment (~3 min)

```bash
bash scripts/aws_batch_setup.sh --dry-run    # review what it will create
bash scripts/aws_batch_setup.sh              # bucket, IAM roles, Spot CE (Graviton), queue
```

Copy the printed **job role ARN** into `aws/aws_config.yaml` → `batch.job_role_arn`.

## 3. Build + push the image (~30–60 min, mostly unattended)

```bash
bash scripts/aws_bootstrap.sh                # ECR repo, docker build, push
```

Copy the printed **`<sha>` image URI** (not `:latest`) into
`aws/aws_config.yaml` → `ecr_image:` so every child of the campaign runs the
same build. Apple-Silicon note: this builds an **arm64** image (the script
asserts it); the compute environment from step 2 is Graviton (arm64) to match. If the Geant4 build fails, paste
the error into the Claude session — the C++ has never met a real Geant4 build.

## 4. Local smoke test (~5 min) — MANDATORY GATE

```bash
mkdir -p data_full/hits_smoke
time docker run --rm -v "$PWD/data_full:/data" vega4d:latest \
  sim --scene /data/scenes/traj_0001_t00.json \
      --out /data/hits_smoke/smoke.csv.gz --nmuons 5000 --seed 1
```

Record the elapsed seconds → `muons_per_sec = 5000 / elapsed`. Then:

```bash
python3 scripts/estimate_campaign.py --mups <measured>   # real cost/time table
```

## 5. Physics verification — MANDATORY GATE

Hand the smoke file back to the Claude session (it can read
`data_full/hits_smoke/` in your folder) for the three-way closure:
Geant4 vs fast-engine vs theory bound, plus the shower-multiplicity check.
Only proceed when that reports green.

## 6. Pilot slice on Batch (~$5–25, ~1 h) — MANDATORY before §7

```bash
# 4 trajectories x 12 steps x 4 windows = 192 tasks, under its own campaign name
python3 aws/submit_campaign.py --config aws/aws_config.yaml \
  --manifest data_full/scenes/campaign_manifest.json \
  --campaign vega4d_pilot_v1 --limit-trajectories 4 --dry-run   # inspect
# then without --dry-run; when jobs finish:
python3 aws/fetch_results.py --config aws/aws_config.yaml \
  --campaign vega4d_pilot_v1 --dest data_full/hits_pilot
```

Pilot acceptance (all three, or stop and debug):

0. For the Geant4 tier use `scripts/slice_manifest.py` and `docs/AWS_LAUNCH_RUNBOOK.md`
   instead of `--limit-trajectories`; the checks below still apply.
1. `fetch_results` exits 0: every expected (scene, window) pair present, no
   `_missing_tasks.json` written (it checks completeness against the uploaded
   task manifest).
2. `aws batch list-jobs --array-job-id <id> --job-status FAILED` is empty.
3. Mean child wall time × 14,400 / vCPUs agrees with the §4 estimate within 2×.

## 7. Full submission

```bash
python3 aws/submit_campaign.py --config aws/aws_config.yaml \
  --manifest data_full/scenes/campaign_manifest.json --dry-run
python3 aws/submit_campaign.py --config aws/aws_config.yaml \
  --manifest data_full/scenes/campaign_manifest.json
```

14,400 tasks → 2 array jobs (10k array-size limit). Monitor:
AWS console → Batch → job queue, or
`aws batch list-jobs --job-queue vega4d-queue --job-status RUNNING`.
Expected: ~19 h at 256 vCPUs, ~6 days at the default 32-vCPU Spot quota
(`scripts/estimate_campaign.py`; pin with the §4 measurement).

## 8. Fetch + featurize (~1–2 h local)

```bash
python3 aws/fetch_results.py --config aws/aws_config.yaml --dest data_full/hits
#   exit 3 => data_full/hits/_missing_tasks.json lists the (scene, window) tasks to re-run
#   (submit_campaign.py --resubmit-tasks data_full/hits/_missing_tasks.json; exit 2 = integrity problems)
source .venv/bin/activate      # Python >= 3.10 with the package installed (docs/BUILD.md §3)
vega4d-featurize --scenes data_full/scenes --hits data_full/hits --out data_full/datasets
```

Deliverable: 300 × `traj_*.h5` — the training set for the iteration-2 models,
and (cleaned) the public benchmark release.

## Budget guardrails

Spot compute estimate ≈ $60–150 at 25 μ/s/core (pin with step 4). Set a
billing alarm before step 7: AWS console → Billing → Budgets → e.g. $300.
Each child has a 2 h attempt timeout and is retried only on Spot reclamation
(job definition `timeout` / `evaluateOnExit`), so a code bug fails fast instead
of re-running 14,400 times. Kill switch: `aws batch terminate-job --job-id
<array id> --reason stop` (terminates all children), then disable the queue;
the Spot CE scales to minvCpus=0 when the queue drains — **verify the queue is
empty when done so you stop paying.**

## Local smoke runs, 2026-12-15 — LAPTOP, NOT GRAVITON

`vega4d_sim` built on the laptop (Apple M4, macOS, Geant4 11.3.2, FTFP_BERT,
default cuts, serial) from commit `77ce510` with no compile errors or
warnings; the app is as merged, before Phase 1 steps 1–4. Outputs are in
`data_full/hits_smoke/`. These are the Phase 3 smokes A–D of the Geant4-tier
brief with the same pass criteria; Smoke E waits for `--cut-mm`.

| Smoke | What | Result |
|---|---|---|
| A | `traj_0001_t00`, 20,000 primaries, seed 1 | exit 0; hits and sidecar written; no overlap, GeomNav, warning or exception lines |
| B | `traj_0261_t10` (formerly rejected crack), 2,000 primaries | exit 0; `Defect0` is a `G4IntersectionSolid` and its overlap check is OK; no overlap or GeomNav warnings |
| C | `traj_0261_t10`, 20,000 primaries, seed 7, twice | gzip bytes, CSV and sidecar identical; seed 8 differs |
| D | `pytest -q` and `scripts/test_cpp.sh` on the laptop (the image's `test` mode is `pytest -q`) | 190 passed; all C++ checks passed |

Measurements (`scripts/measure_run.py`), 200,000 primaries on `traj_0001_t00`
unless noted:

| Quantity | Geant4, laptop | Fast engine |
|---|---|---|
| Muons/s per core (**laptop, not Graviton**) | 12,600 (7,300 at 20,000 primaries, where the 1.3 s start-up shows) | 8,700 |
| Six-plane fraction | 9.37 ± 0.07 % | 9.77 % |
| Upper-only fraction | 11.44 % | 11.18 % |
| Secondary tracks on a plane per 10⁴ primaries | 1,203 (γ 715, e⁻ about 410, the rest ν from muon decay, e⁺, n) | 12.3 |
| Absorbed fraction | not in the sidecar yet (Phase 1 step 2) | 0.58 % |

Not changed on the strength of a laptop number: `batch.geant4_muons_per_sec`
(25) in `aws/aws_config.yaml`.

## Physics report and Smoke E, 2026-12-15 — LAPTOP, NOT GRAVITON

Why Geant4 is fast here: nothing is omitted. The run is serial
(`G4RunManagerType::SerialOnly`, one thread; the rate is primaries divided by
the wall time of the event loop on one core, start-up excluded).

| Setting | Value (from the run log and sidecar) |
|---|---|
| Physics list | `FTFP_BERT` |
| Constructors registered | `G4EmStandard`, `G4GammaLeptoNuclearPhys`, `Decay`, `hElasticWEL_CHIPS_XS`, `hInelastic FTFP_BERT`, `stopping`, `ionInelasticFTFP_BIC`, `neutronTrackingCut` |
| EM constructor | `G4EmStandard` (option 0) |
| Production cut as set | 0.7 mm, γ/e⁻/e⁺/proton, one region (`DefaultRegionForTheWorld`) |
| As Geant4 prints it: air | γ 990 eV, e⁻ 990 eV, e⁺ 990 eV, p 70 keV |
| As Geant4 prints it: concrete | γ 4.92 keV, e⁻ 433 keV, e⁺ 419 keV, p 70 keV |
| As Geant4 prints it: iron | γ 17.2 keV, e⁻ 955 keV, e⁺ 907 keV, p 70 keV |
| Tracking cuts, kills, `G4UserLimits`, step limiter | none in `sim/`. No stacking or stepping action. The tracking action only counts. The one cut that exists is the list's own `neutronTrackingCut` (standard: neutrons after 10 µs). Tracks are followed past the last plane until they leave the world. |
| Steps per primary (20,000 primaries, `traj_0001_t00`) | 35.2 by the primary muon, 117.0 by all tracks |
| Secondaries created per primary | 47.6 (97 % δ-electrons, most of them in air above 990 eV; 1.3 γ) |
| Primaries ending inside the block | 0.97 % |

Three quarters of the primaries thrown from the 2.4 m plane never touch a
tracking plane and cross only air, and about 12 % cross the block. 117 steps
per primary at 13,500 primaries/s is 1.6 million steps per second per core.

Smoke E, `calib_CAGE`, 200,000 primaries, seed 5, the three runs one after
another on an idle machine:

| Cut | e⁻ threshold in concrete | Muons/s per core | Charged secondary tracks on the lower planes per 10⁴ primaries (e⁻ / e⁺ / other) | Photons | Median θ² plane 2→3, mrad² |
|---|---|---|---|---|---|
| 0.7 mm | 433 keV | 13,600 | 195.8 (187.5 / 8.2 / 0.05) | 633 | 61.9 |
| 0.1 mm | 125 keV | 11,300 | 199.8 (192.3 / 7.5 / 0.10) | 601 | 59.7 |
| 0.05 mm | 83 keV | 10,300 | 195.1 (187.7 / 7.4 / 0.05) | 615 | 63.2 |
| fast engine | n/a | 8,700 | 4.8 (3.5 / 1.3 / 0) | 7.8 | 71.9 |

Each charged total rests on about 3,900 tracks (±1.6 %). The two lower cuts
agree within 2.4 % (charged) and 2.3 % (photons): **converged; 0.1 mm is the
converged cut and 11,300 muons/s per core the planning number (laptop).** The
0.7 mm default agrees with both within 2.5 % (charged) and 5 % (photons).
Six-plane fraction 9.29–9.32 %, absorbed 1.00 % at every cut.

Scattering against the fast engine (Highland), same block, by momentum at
plane 2 (median θ², mrad²; Geant4 at 0.1 mm / fast engine): above 10 GeV/c
2.0 / 2.6; 3–10 GeV/c 35.0 / 33.0; 1–3 GeV/c 316 / 324; **below 1 GeV/c
452 / 1,616**. The engines agree above 1 GeV/c and disagree by a factor 3.6
below it.
