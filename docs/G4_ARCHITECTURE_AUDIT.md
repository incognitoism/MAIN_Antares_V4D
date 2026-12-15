# Vega-4D Geant4 architecture audit

Read-only audit of the Geant4 tier of Vega-4D (the `vega4d/` repo) as it stands on 2026-11-14, prepared ahead of the AWS account reconfiguration. No tracked file in the repo was changed. The only files written are this report, the gitignored test binary `sim/build-tests/test_scene_and_sampler` that the mandated `scripts/test_cpp.sh` run rebuilt, and scratch files under `/tmp`. No AWS call was made. No image was built and no engine was run.

**Evidence tags.** `[READ path:line]` = verified by reading the code at that location (paths relative to the repo root; a range is `path:L1-L2`). `[RAN]` = verified by executing a command; the exact command and output lines are given. `[UNKNOWN]` = not determinable from the repo; the text says what would determine it. Where two sources disagree, both locations are given and no winner is picked. Every citation in Sections 0 to 7 was re-opened by an independent checker; the four line-number or wording corrections it found were folded into this document, not into the repo. Inline search results written as `grep … → N hits`, `find`, `ls`, `git status` and `git diff` observations are `[RAN]` evidence gathered during this audit: the command is the one quoted and the output is the quoted hit list or count.

**How to read the section numbering.** Sections follow the brief's deliverable order: brief item 1 is the Summary, items 2 to 8 (Tasks 1 to 7) are Sections 1 to 7, and item 9 (Questions) is Section 8. Section 0 is additional: it holds the repo state, patch level and every executed check, because the Summary is capped at ten lines.

## Summary

1. **Branch and patch level.** `master`, one commit `0e2331b` (2026-09-07); 17 tracked files modified, `docs/RESEARCH_PLAN.md` staged, 16 untracked paths outside `data_full/` (AWS, Docker, campaign and theory work, listed in §0.1) plus `data_full/` with 7,501 untracked entries; no `CLAUDE.md` `[RAN]`. **September patch: 1 of 6 markers present** (only the nested-manifest handling; no `slice_manifest.py`, `make_calibration_scenes.py`, fast-engine `--manifest/--jobs`, pilot/bulk/gold configs or "superseded" header). **October patch: 3 of 8 marker rows present** (`evaluateOnExit` + timeout, completeness check and C++ defect clipping are in; `aws_iam_setup.sh`, `render_iam_policy.py`, `validate_scenes.sh`, `--resubmit-tasks` and GCC-13 tolerance are not). See §0.
2. **Tests.** `pytest -q`: **111 passed** (the brief expected 122 / 100; no repo file states either figure, §0.5) `[RAN]`; `scripts/test_cpp.sh`: **ALL TESTS PASSED (184368 checks)** with Apple clang 17, no Geant4 `[RAN]`; the scene-validator script is absent, so the repo's own validators were run by substitute over all 3,600 scenes: Python 3,600 ok; C++ working tree 3,600 ok; **C++ committed HEAD 3,536 ok / 64 rejected** for "bounding box extends outside the block" `[RAN]`.
3. **Architecture verdict: arm64 end to end** in the executable path (`scripts/aws_bootstrap.sh` builds `--platform linux/arm64` and aborts if the built image does not match the requested platform, which defaults to arm64 but is overridable via `VEGA4D_PLATFORM`; the compute environment is c7g/m7g/c6g/m6g Graviton), but unpinned at the job level: no `runtimePlatform.cpuArchitecture`, no submitter preflight against the ECR manifest, the shipped `ecr_image` is `:latest`, `docs/BUILD.md` and `docs/AWS.md` show a build command without `--platform`, and CI's `docker-build` job sets no `platforms:` at all (the runner's architecture is not stated anywhere in the repo). See §1.
4. **Region verdict: one region everywhere (us-east-1)**, single source `aws/aws_config.yaml:10`, but also hard-coded in the ECR URI placeholder, the README `sed` recipe and the `docker/README.md` login snippet; a move also needs a new ECR repo and bucket, Graviton Spot availability, the arm64 ECS AMI and the Spot vCPU quota in the new region. See §4.
5. **Dry runs `[RAN]`** (no AWS calls): rehearsal proxy 12 tasks (~$0); gold slice 72 scenes × 4 windows = 288 tasks (~$1); calibration proxy 72 × 40 × 500k muons = 2,880 tasks, 1.44 G primaries (~$360, 24,000 core-hours); full 3,600 × 4 = 14,400 tasks, 288 M primaries (~$72, 4,800 core-hours, 17.3 GB gz). Budgets are the estimator's at 25 muons/s and $0.015/vCPU-h; `aws/README.md`'s anchor gives ~$1,920 for the same full campaign (25× apart). No calibration manifest or slicer exists, so the rehearsal and calibration runs are proxies and the gold slice was hand-built. See §0 and §6.
6. **Risk 1: nothing on the Geant4 path has ever been exercised.** No image has been built (no local image `[RAN]`, no digest or `arm64-<sha>` recorded), the C++ has never met a real Geant4 build, no Batch job and no real S3 fetch have run; all AWS/Docker tests use a fake engine, a fake S3 helper and a blocked `boto3`. The image cannot even be built today: `docker/g4data/` holds only a `.gitkeep` and the Dockerfile aborts without the dataset tarballs. See §7.
7. **Risk 2: the fixed 7,200 s attempt timeout cannot run a calibration window.** 500,000 muons at 25 muons/s is 20,000 s per window; the timeout does not scale with `--muons`, and on expiry the `onReason "*"` EXIT rule may or may not stop the 3-attempt retry. See §6.
8. **Risk 3: the scene contract is split across HEAD and the working tree.** Committed C++ rejects any defect whose box protrudes past a block face; the uncommitted C++ accepts and clips it; Python never checks it; required keys (`moisture_saturation`, six `meta` fields) differ between C++, schema and Python, the segment-partition bound differs between C++ (`block_half_mm`) and Python (hard-coded 500), and there is no `schema_version` bump. An image built from committed HEAD would reject exactly 64 of the 3,600 production scenes `[RAN]`. See §0 and §3A.
9. **Risk 4: no repair path and weak fail-fast.** `fetch_results.py` writes `missing_tasks.json` but nothing consumes it; `sim/main.cc` returns 0 unconditionally after `BeamOn`, so an engine crash after the hits file opens may still look like success; the dry run passes with the placeholder account id; an absent `job_role_arn` is silently dropped from the job definition; a `:latest` image is not refused; the submitter-side IAM statements are substituted only by a hand `sed` with hard-coded bucket and region (the setup script renders just the job-role S3 statements). See §3C, §5 and §7.1.
10. **Risk 5: scripts and documents disagree on the deployment itself.** Compute-environment name, Spot allocation strategy, service role, retry count ("retries: 3" attempts vs "retries: 2" re-runs, consistent in substance, §4.4), pilot size, cost anchor and build command each have two values across `scripts/`, `aws/README.md`, `docs/AWS.md` and `docs/CAMPAIGN_RUNBOOK.md`; CI triggers on `main` while the repo is on `master` `[RAN]`. Both locations are given wherever this occurs (§0.6, §1.3, §4.4, §6). The Geant4 hit record also lacks creator-process and stopped-primary information, so WP1.4 and WP1.5 cannot be answered from it (§3B).


---

## 0. Repo state, patch level and executed checks

### Executed checks `[RAN]`

All commands were run from the repo root `/Users/<user>/project_antares /vega4d` (note the trailing space in the parent directory name) on 2026-11-14, macOS arm64, using the repo's `.venv` (Python 3.12.13). No AWS call was made at any point; no Docker build, pull or run was performed; no tracked file was modified (checked with `git status` after every run).

| Check | Command | Result |
|---|---|---|
| Branch | `git branch --show-current` | `master` |
| History | `git log --oneline -15` | one commit: `0e2331b Vega-4D workbench v0.1.0: Geant4 app + fast Highland engine + degradation scenes + features + AWS/Docker infra` |
| Working tree | `git status --short` | 17 tracked files modified, `docs/RESEARCH_PLAN.md` staged as added, 16 untracked paths outside `data_full/` (listed in §0.1), 7,501 untracked entries under `data_full/` |
| Python tests | `.venv/bin/python -m pytest -q` | `111 passed in 6.44s` (plan expected 122 with October in, 100 with September only) |
| C++ tests | `bash scripts/test_cpp.sh` | compiled with `g++ -std=c++17 -Wall -Wextra -Werror` (Apple clang 17.0.0, arm64); `ALL TESTS PASSED (184368 checks)`; no Geant4 required |
| Scene validator | `bash scripts/validate_scenes.sh data_full/scenes` | **not run: `scripts/validate_scenes.sh` does not exist** (searched by name and by content for `validate`). Substitute runs below: Python validator 3,600 ok / 0 rejected; C++ working-tree parser 3,600 ok / 0 rejected; **C++ committed-HEAD parser 3,536 ok / 64 rejected** |
| Local image | `docker image inspect` | **not run: no `vega4d` image exists locally** (Docker 29.8.0 is running; the only Geant4 image present, `t7-g4:11.4.2`, belongs to an unrelated project) |

### Scene validation by substitute `[RAN]`

The brief's `scripts/validate_scenes.sh` does not exist, so the audit ran the repo's own validators over the 3,600 generated scenes through two small read-only drivers written under `/tmp` (nothing in the repo was modified; no Geant4 is needed because `sim/src/SceneModel.cc` is Geant4-free, as `scripts/test_cpp.sh` already relies on).

| Validator | Command | Output |
|---|---|---|
| Python `validate_scene_dict` (structural check only: `jsonschema` is not installed in `.venv`, so `src/vega4d/scenes/io.py:244-247` skips the schema step) | `.venv/bin/python -I /private/tmp/claude-501/-Users-<user>/0cf8d961-4a27-4270-9711-eacf5162e58b/scratchpad/validate_all_py.py "$PWD/src" "$PWD/data_full/scenes"` | `files=3600 ok=3600 rejected=0` |
| C++ `vega4d::loadScene` (parse + `validateScene`), **working tree** `sim/src/SceneModel.cc` | `g++ -std=c++17 -O1 -I sim/include -I sim/vendor sim/src/SceneModel.cc <driver>/validate_all.cc -o validate_wt && (cd data_full/scenes && validate_wt traj_*_t*.json)` | `files=3600 ok=3600 rejected=0` |
| C++ `vega4d::loadScene`, **committed HEAD** `sim/src/SceneModel.cc` + `sim/include/SceneModel.hh` (extracted with `git show HEAD:…` into `/tmp`, compiled the same way) | as above with the HEAD copies first on the include path | `files=3600 ok=3536 rejected=64` — all 64 are `validation failed: defect 0: bounding box extends outside the block`: 32 on axis 0 (e.g. `traj_0075_t09.json`), 18 on axis 1 (e.g. `traj_0195_t05.json`), 14 on axis 2 (e.g. `traj_0243_t04.json`) |

The driver is `/private/tmp/claude-501/-Users-<user>/0cf8d961-4a27-4270-9711-eacf5162e58b/scratchpad/cppval/validate_all.cc` (a 25-line loop calling `vega4d::loadScene` on each argument and grouping `std::exception::what()` messages). The 64 rejections are exactly the "64-scene problem" named in the brief: the committed parser's rule `|c_i| + aabbHalf_i > H + tol → "bounding box extends outside the block"` (removed lines in `git diff sim/src/SceneModel.cc`) versus the working-tree rule that only rejects a defect lying entirely outside the block (`sim/src/SceneModel.cc:330-338`). See §3A.

### Dry runs `[RAN]`

`aws/submit_campaign.py --dry-run` returns before importing boto3 and before its placeholder-account check (`aws/submit_campaign.py:403-422` vs `:424-429`), so the placeholder config did **not** block these runs and every run ended with the script's own line `DRY RUN: no AWS calls were made.`

The brief's `scripts/make_calibration_scenes.py` and `scripts/slice_manifest.py` do not exist, so there is no calibration manifest and no slicer. Substitutes, clearly labelled:

- Gold slice: `/tmp/gold_manifest.json` was built from `data_full/scenes/campaign_manifest.json` by keeping the first trajectory of each of the 6 degradation kinds (6 trajectories x 12 steps = 72 scenes) and absolutising `scene_file`/`gt_file`, with `.venv/bin/python -I /private/tmp/claude-501/-Users-<user>/0cf8d961-4a27-4270-9711-eacf5162e58b/scratchpad/make_gold_slice.py data_full/scenes/campaign_manifest.json /tmp/gold_manifest.json`, which printed `kinds=['corrosion', 'crack', 'delamination', 'healthy', 'honeycomb_static', 'moisture'] trajectories=6 scenes=72`. Because the manifest's kinds cycle in trajectory order (the first eight are `corrosion, delamination, crack, moisture, honeycomb_static, healthy, corrosion, delamination`, read from `data_full/scenes/campaign_manifest.json`), this slice is identical in content to `--limit-trajectories 6` on the full manifest; the equivalence is a property of this manifest's ordering, not of the CLI.
- Rehearsal proxy: the full manifest with `--limit-trajectories 1`.
- Calibration proxy: the gold slice with the calibration window shape.

| Run | Command (after `.venv/bin/python aws/submit_campaign.py --config aws/aws_config.yaml --dry-run`) | Task-count line printed |
|---|---|---|
| Rehearsal proxy | `--manifest data_full/scenes/campaign_manifest.json --limit-trajectories 1 --windows 1 --muons 20000` | `12 scenes x 1 windows = 12 tasks (20000 muons each, 240,000 primaries total)` |
| Calibration proxy | `--manifest /tmp/gold_manifest.json --windows 40 --muons 500000` | `72 scenes x 40 windows = 2880 tasks (500000 muons each, 1,440,000,000 primaries total)` |
| Gold (defaults) | `--manifest /tmp/gold_manifest.json` | `72 scenes x 4 windows = 288 tasks (20000 muons each, 5,760,000 primaries total)`; one `submit_job` with `arrayProperties.size = 288` |
| Full campaign (defaults) | `--manifest data_full/scenes/campaign_manifest.json` | `3600 scenes x 4 windows = 14400 tasks (20000 muons each, 288,000,000 primaries total)`; two `submit_job` payloads, `arrayProperties.size` 10000 and 4400 |

The dry run prints no budget line. Budgets below come from `scripts/estimate_campaign.py` with the matching shape (its `--mups` default is 25 muons/s per core, `--spot-usd-vcpuh` default 0.015, overhead x1.5):

| Shape | Command (after `.venv/bin/python scripts/estimate_campaign.py`) | Lines printed |
|---|---|---|
| Rehearsal proxy | `--trajectories 1 --steps 12 --windows 1 --muons 20000` | `jobs 12; total muons 0.2 M; core-hours (x1.5 overhead) 4; hits size 0.0 GB gz; AWS Batch 64 vCPUs: 4 min (~$0 spot compute)` |
| Gold 72 | `--trajectories 6 --steps 12 --windows 4 --muons 20000` | `jobs 288; total muons 5.8 M; core-hours 96; hits size 0.3 GB gz; AWS Batch 64 vCPUs: 1.5 h (~$1 spot compute)` |
| Calibration proxy | `--trajectories 6 --steps 12 --windows 40 --muons 500000` | `jobs 2,880; total muons 1,440.0 M; core-hours 24,000; hits size 86.4 GB gz; AWS Batch 64 vCPUs: 15.6 days (~$360 spot compute)` |
| Full | defaults | `jobs 14,400; total muons 288.0 M; core-hours 4,800; hits size 17.3 GB gz; AWS Batch 64 vCPUs: 3.1 days (~$72 spot compute)` |

Job-definition payload as printed by the gold dry run (`register_job_definition payload`): `resourceRequirements` VCPU `1`, MEMORY `2048`; environment `AWS_DEFAULT_REGION=us-east-1`, `AWS_REGION=us-east-1`; `retryStrategy.attempts 3` with `evaluateOnExit [{onStatusReason "Host EC2*", action RETRY}, {onReason "*", action EXIT}]`; `timeout.attemptDurationSeconds 7200`; `platformCapabilities ["EC2"]`; `command ["single","Ref::scene","Ref::out","Ref::nmuons","Ref::window","Ref::seed"]`; `jobRoleArn arn:aws:iam::123456789012:role/vega4d-batch-job-role` (placeholder); image `123456789012.dkr.ecr.us-east-1.amazonaws.com/vega4d:latest` (placeholder, `:latest` tag). The `submit_job` payload overrides the command to `["batch"]` and injects `VEGA4D_TASKS_S3` and `VEGA4D_TASK_OFFSET`.

### 0.1 Repository state

| Item | Finding |
|---|---|
| Branch / history | `master`, single commit `0e2331b` "Vega-4D workbench v0.1.0 ..." authored and committed Mon Sep 7 2026 10:17 +0530 (`git log -1 --format=%ad/%cd`). [RAN] "git: branch master; single commit 0e2331b" |
| `git status --short` | 17 tracked files ` M`; `A  docs/RESEARCH_PLAN.md` (staged, 103 lines); untracked: `.dockerignore configs/campaign_full.yaml docker/g4data/ docker/g4datasets.txt docs/CAMPAIGN_RUNBOOK.md docs/THEORY.md scripts/{aws_batch_setup.sh,aws_bootstrap.sh,estimate_campaign.py,fetch_g4data.sh,genscenes_chunked.py} src/vega4d/theory/ tests/{test_aws_fetch,test_aws_submit,test_entrypoint_sh,test_theory}.py` and `data_full/` (git lists it as 1 untracked directory entry). [RAN] "working tree dirty: 17 tracked files modified, docs/RESEARCH_PLAN.md staged as added, many untracked files" |
| `git diff --stat` | 17 files, +339/-77. Largest, as total changed lines (insertions+deletions per `--numstat`): `aws/submit_campaign.py` 91 (+77/-14), `aws/fetch_results.py` 86 (+83/-3), `docker/Dockerfile` 38 (+29/-9), `src/vega4d/scenes/geometry.py` 38 (+33/-5), `docker/entrypoint.sh` 28, `aws/README.md` 26, `aws/iam_policy_min.json` 22, `sim/src/DetectorConstruction.cc` 20 (+20/-0). [RAN] |
| CLAUDE.md | Absent: `find . -iname CLAUDE.md` (excluding .venv/.git) returns nothing. [RAN] |

### 0.2 What the uncommitted diff changes (the only evidence of post-commit patches)

| Cluster | Files | Change (from `git diff`) |
|---|---|---|
| GT-v2 labelling | `CONTRACTS.md`, `src/vega4d/scenes/geometry.py`, `tests/test_scenes_geometry.py` | Majority-vote voxel labels replaced by a presence-threshold rule (`PRESENCE_PRIORITY`, threshold 0.05) [READ src/vega4d/scenes/geometry.py:228-262]; contract text stamped "GT-v2, 2026-09-07" [READ CONTRACTS.md:63]; nominal-cage test now expects 49x4x20 rebar voxels (diff hunk in tests/test_scenes_geometry.py:131-144). |
| Submitter hardening | `aws/submit_campaign.py` | Nested `trajectories[].scenes[]` manifest layout + `scene_file` key [READ aws/submit_campaign.py:108-115, 141]; `--limit-trajectories` [READ aws/submit_campaign.py:359]; `evaluateOnExit` Spot-only retry [READ aws/submit_campaign.py:246-247]; per-attempt `timeout` [READ aws/submit_campaign.py:253]; `preflight()` (STS account / queue / bucket) [READ aws/submit_campaign.py:317-339, 433]; placeholder account id now aborts instead of warning [READ aws/submit_campaign.py:424-425]; dry-run returns before that check [READ aws/submit_campaign.py:403-422] (consistent with [RAN] "the dry-run branch returns BEFORE the placeholder-account check"). |
| Fetcher completeness | `aws/fetch_results.py` | `--tasks`, `latest_tasks_s3()`, `check_completeness()` writing `<dest>/missing_tasks.json`, exit 2 on missing/short [READ aws/fetch_results.py:16-22, 132, 146-164, 262, 283-288]. |
| C++ defect clipping | `sim/src/DetectorConstruction.cc`, `sim/src/SceneModel.cc`, `sim/include/SceneModel.hh`, `sim/tests/test_scene_and_sampler.cc` | Defects protruding past a block face are intersected with an inset `G4Box` via `G4IntersectionSolid` [READ sim/src/DetectorConstruction.cc:11, 198-212]; validator relaxed from "AABB inside block" to "must reach block interior" [READ sim/src/SceneModel.cc:330-338; sim/include/SceneModel.hh:107-108]; test (g) flipped accordingly [READ sim/tests/test_scene_and_sampler.cc:174-183]. |
| Docker / data | `docker/Dockerfile`, `docker/README.md`, `.gitignore`, `docs/BUILD.md` | Geant4 datasets no longer downloaded in-build (`GEANT4_INSTALL_DATA=OFF`); copied from `docker/g4data/` (MD5-checked against `docker/g4datasets.txt`) [READ docker/Dockerfile:53-85 (diff hunk; COPY at 64, md5sum at 71, INSTALL_DATA=OFF at 81)]; `--platform linux/arm64` build instruction [READ docker/Dockerfile:8 (diff hunk 7-13)]. |
| Entrypoint | `docker/entrypoint.sh` | `VEGA4D_S3UTIL` override, `inherit_errexit` [READ docker/entrypoint.sh:38-47], missing sidecar now fatal [READ docker/entrypoint.sh:105-107], engine stdout to stderr (diff hunk at entrypoint.sh:162-176). |
| IAM / config / docs | `aws/iam_policy_min.json`, `aws/aws_config.yaml`, `aws/README.md` | Placeholders `__BUCKET__/__REGION__/__ACCOUNT__`, `PassJobRoleToBatch`, extra batch actions [READ aws/iam_policy_min.json:8, 19, 40]; config `retries: 3`, `timeout_seconds: 7200`, `campaign.name: vega4d_full_v1` [READ aws/aws_config.yaml:28, 30, 37]; README switches to Graviton/arm64 [READ aws/README.md:61]. |

Dating: no commit evidence exists for "2026-09-22" or "2026-10-20". Filesystem mtimes (`ls -laT`; metadata, not line evidence) cluster in two groups [RAN]: Sep 7 10:17-11:49 (CONTRACTS.md, geometry.py, test_scenes_geometry.py, test_theory.py, configs/campaign_full.yaml, scripts/estimate_campaign.py, scripts/genscenes_chunked.py, docs/THEORY.md, docs/RESEARCH_PLAN.md, src/vega4d/theory/*.py) and Oct 23-24 (aws/*, docker/*, sim/* clip, tests/test_aws_*.py, tests/test_entrypoint_sh.py, scripts/aws_*.sh, scripts/fetch_g4data.sh); the only Oct 20 timestamp is `src/vega4d/theory/__pycache__` (bytecode cache, not a source file). No file carries a September-22 date. [UNKNOWN] whether the "September patch" is the Sep 7 GT-v2 cluster or something never applied.

### 0.3 September-patch markers

| Marker | Status | Evidence |
|---|---|---|
| `scripts/slice_manifest.py` | Absent | `find -name 'slice_manifest*'`, `grep -rniI slice_manifest` (no hits). Concept exists under another name: `--limit-trajectories` in the submitter [READ aws/submit_campaign.py:359; 108-115] and `test_limit_trajectories_slices_pilot` [READ tests/test_aws_submit.py:59]; runbook pilot slice uses it, with the "no missing_tasks.json written" acceptance criterion [READ docs/CAMPAIGN_RUNBOOK.md:79-95]. |
| `scripts/make_calibration_scenes.py` | Absent | `find -name 'make_calibration*'`, `grep -rniI 'make_calibration\|calibration'`: only hits are theory/plan prose (docs/THEORY.md:32, docs/RESEARCH_PLAN.md:83, configs/campaign_full.yaml:4, src/vega4d/theory/validate.py:8). No calibration manifest/scene generator. |
| `--manifest` / `--jobs` on `vega4d-simulate` | Absent | Flags present are `--engine --scenes --out --windows --muons --seed --config --generator --step-mm --no-secondaries` [READ src/vega4d/fastsim/cli.py:31-47]; `grep -rniI '\-\-jobs'` hits only `aws batch describe-jobs --jobs` [READ aws/README.md:127]; `--manifest` exists only on `aws/submit_campaign.py` [READ aws/submit_campaign.py:345]. |
| `configs/campaign_{pilot_fastsim,bulk_fastsim,gold_geant4}.yaml` | Absent | `ls configs/` shows only `campaign_demo.yaml campaign_full.yaml degradation.yaml`; `grep -rniI 'pilot_fastsim\|bulk_fastsim\|gold_geant4'` empty. |
| "superseded" header on `configs/campaign_full.yaml` | Absent | File header reads "FULL PAPER CAMPAIGN — vega4d_full_v1" with no superseded note [READ configs/campaign_full.yaml:1-8]; `grep -rniI superseded` empty. |
| Nested manifest `trajectories[].scenes[]` in submitter | Present | [READ aws/submit_campaign.py:5-6, 89-90, 108-115, 141]; tests [READ tests/test_aws_submit.py:51, 67, 97]. |

### 0.4 October-patch markers

| Marker | Status | Evidence |
|---|---|---|
| `scripts/aws_iam_setup.sh` | Absent | `find -name 'aws_iam_setup*'`, `grep -rniI aws_iam_setup` empty. Concept lives in `scripts/aws_batch_setup.sh` per README ("does all of this") [READ aws/README.md:46-54]. |
| `aws/render_iam_policy.py` | Absent | `find -name 'render_iam*'`, `grep -rniI render_iam` empty. Concept: `sed` substitution of `__BUCKET__/__REGION__/__ACCOUNT__` documented in README [READ aws/README.md:46-48]. |
| `scripts/validate_scenes.sh` | Absent | `find -name 'validate_scenes*'`, `grep -rniI validate_scenes` empty. Validation exists only as library code: `validate_scene_dict` [READ src/vega4d/scenes/io.py:236] and C++ `validateScene` [READ sim/src/SceneModel.cc:253]; no shell wrapper. Consistent with [RAN] "scripts/validate_scenes.sh does not exist". |
| `evaluateOnExit` + job timeout in submitter | Present | [READ aws/submit_campaign.py:246-247, 253]; test [READ tests/test_aws_submit.py:87-91]; config knobs [READ aws/aws_config.yaml:28, 30]. Matches [RAN] "retryStrategy attempts 3 with evaluateOnExit ... timeout attemptDurationSeconds 7200". |
| Completeness check in `fetch_results.py` | Present | [READ aws/fetch_results.py:146-164, 221, 262]; test [READ tests/test_aws_fetch.py:28-37]. |
| `--resubmit-tasks` | Absent | `grep -rniI resubmit` empty; `grep -n 'missing_tasks\|--tasks\|resubmit' aws/submit_campaign.py` returns nothing (the nearest text, a comment at :242, says only "not re-run 14,400 children `attempts` times"). `missing_tasks.json` is written [READ aws/fetch_results.py:164] and the runbook says it "lists the (scene, window) tasks to re-run" [READ docs/CAMPAIGN_RUNBOOK.md:118], but no code path consumes it. |
| Defect clipping in C++ geometry | Present | [READ sim/src/DetectorConstruction.cc:198-216]. |
| GCC-13 tolerance in `scripts/test_cpp.sh` | Absent | Compile line is `g++ -std=c++17 -O1 -Wall -Wextra -Werror` with no `-Wno-*` and no compiler-version check [READ scripts/test_cpp.sh:18-23]; `grep -rniI '\-Wno-'` and `'gcc-13\|g++-13\|GCC 13\|CXX_COMPILER_VERSION\|-fpermissive'` empty repo-wide. CI runs it on `ubuntu-latest` with no compiler pin [READ .github/workflows/ci.yml:39-48]. CMake build uses `-Wall -Wextra` without `-Werror` [READ sim/CMakeLists.txt:45, 64]. [RAN] "compiled with g++ (Apple clang 17, arm64)" so GCC-13 behaviour is untested locally. |

### 0.5 Verdict

| Patch | Verdict | Basis |
|---|---|---|
| September (2026-09-22) | **Partially in** (1 of 6 markers) | Only nested-manifest handling is present; slicing is implemented differently (`--limit-trajectories`), no slice/calibration scripts, no pilot/bulk/gold configs, no superseded header, no fastsim `--manifest/--jobs`. |
| October (2026-10-20) | **Partially in** (3 of 8 marker rows; the brief's 7 markers with completeness and `--resubmit-tasks` counted separately) | evaluateOnExit+timeout, completeness check, defect clipping present; `aws_iam_setup.sh`, `render_iam_policy.py`, `validate_scenes.sh`, `--resubmit-tasks`, GCC-13 tolerance absent (IAM rendering folded into `aws_batch_setup.sh` + README sed). |
| Test count | 111 explained, neither 122 nor 100 | `grep -c 'def test_' tests/*.py` sums to 106; one parametrized test over 6 `TRAJECTORY_KINDS` [READ tests/test_scenes_trajectories_cli.py:30; src/vega4d/scenes/trajectories.py:56-63] gives 106-1+6 = 111 = [RAN] "111 passed in 6.44s". `grep -n '122\|100 tests\|pytest\|patch' docs/RESEARCH_PLAN.md` finds no test-count expectation in the repo. |
| CLAUDE.md | Confirmed absent | see 0.1. |

### 0.6 Disagreements noticed while reading

| Topic | A | B |
|---|---|---|
| Batch retries | `aws/aws_config.yaml:28` `retries: 3` | `aws/README.md:165` "`retries: 2` re-runs of spot-interrupted children"; `docs/AWS.md:36` says generic `batch.retries` with no Spot-only qualifier |
| Instance mix | `aws/README.md:61` Spot Graviton arm64 (`c7g,m7g,c6g,m6g`) | `aws/README.md:143-144` cost anchor "(spot, `optimal` mix)" |
| Geant4 dataset provisioning | `docker/Dockerfile:53-85` datasets copied from `docker/g4data/` (host-fetched), `GEANT4_INSTALL_DATA=OFF` | `docs/BUILD.md:91` "the Docker build instead fetches `docker/g4datasets.txt` with `wget -c` ... before compiling" |
| Defect bounds rule | `sim/src/DetectorConstruction.cc:198` comment "contract §3: the block face bounds every prim" | `sim/include/SceneModel.hh:107-108` / `sim/src/SceneModel.cc:330-338`: defect AABB may protrude, only must intersect interior; Python `model.py` has a bounds check only for bars [READ src/vega4d/scenes/model.py:218]. CONTRACTS.md §3 itself states no in-block bound for defect prims: its Rules constrain only rebar segments, defect shape/type/material enums and geometry priority [READ CONTRACTS.md:27-59], so the :198 comment attributes to §3 a rule the contract does not state. |

### 0.7 Unknowns
- [UNKNOWN] Were the "2026-09-22" and "2026-10-20" patches ever applied as such, or do they correspond to the Sep 7 GT-v2 and Oct 23-24 AWS/Docker mtime clusters? Only a second commit or patch files would settle it.
- [UNKNOWN] Where does the 122/100 expected-test figure come from? Not in `docs/RESEARCH_PLAN.md` or any repo file.
- Resolved: CONTRACTS.md §3 neither permits nor forbids defect AABB protrusion explicitly; it contains no defect-vs-block bound at all [READ CONTRACTS.md:27-59]. The C++ validator's "must intersect interior" rule [READ sim/src/SceneModel.cc:330-338] and the DetectorConstruction.cc:198 comment are therefore both unbacked by contract text; [UNKNOWN] which rule the contract is meant to adopt.
- [UNKNOWN] Does `scripts/test_cpp.sh` compile cleanly under GCC 13 with `-Werror` (CI uses `ubuntu-latest`, locally only Apple clang 17 was exercised)?
- [UNKNOWN] How are `missing_tasks.json` entries meant to be resubmitted, given no submitter flag reads that file?


---

## 1. CPU architecture pinning (Task 1)

Scope: every place the repo sets, assumes or checks an instruction-set architecture, from the Docker build through ECR, the Batch compute environment, the job definition and the operator docs. Nothing was executed; the orchestrator's facts are quoted as [RAN].

#### 1.1 Architecture pin inventory

| file:line | value | how enforced |
|---|---|---|
| docker/Dockerfile:8 | header comment: `docker build --platform linux/arm64 ...` | Comment only; not a build instruction. [READ docker/Dockerfile:8] |
| docker/Dockerfile:25, :94, :125 | `FROM ubuntu:22.04` (x3), **no `--platform`** on any FROM | Stage arch follows whatever `--platform` the caller passes, else the host's default (ubuntu:22.04 being multi-arch is external knowledge, not verifiable from the repo). [READ docker/Dockerfile:L25-125] |
| docker/Dockerfile:47-54 | Geant4 **source** tarball (gitlab.cern.ch / GitHub fallback) | Arch-independent download; no `uname -m` branch, no arch-specific CLI installer anywhere in the file. [READ docker/Dockerfile:L47-54] |
| docker/Dockerfile:63-75 | physics datasets copied from `docker/g4data/`, MD5-checked | Arch-independent data. [READ docker/Dockerfile:L63-75] |
| docker/Dockerfile:77-89, :113-120 | Geant4 + `vega4d_sim` compiled from source with `cmake`/Ninja | Binary arch = build-stage arch; nothing asserts it inside the image. [READ docker/Dockerfile:L77-120] |
| docker/Dockerfile:156-157 | `pip install ".[dev]" boto3` | Wheels resolved at build time for the build arch; no pin. [READ docker/Dockerfile:L156-157] |
| scripts/aws_bootstrap.sh:20 | `PLATFORM="${VEGA4D_PLATFORM:-linux/arm64}"` | Default; env var override to any platform. [READ scripts/aws_bootstrap.sh:20] |
| scripts/aws_bootstrap.sh:8-9 | comment: platform MUST match the CE; amd64 needs c7a/m7a/c6i/m6i | Comment; no cross-check against `aws_batch_setup.sh` or the live CE. [READ scripts/aws_bootstrap.sh:L8-9] |
| scripts/aws_bootstrap.sh:41 | `docker build --platform "$PLATFORM" ... -t "${REPO}:latest"` | **Sets** the image arch (the only executable place; Dockerfile:8 and docker/README.md:17 repeat the command as text). [READ scripts/aws_bootstrap.sh:41] |
| scripts/aws_bootstrap.sh:43-47 | `docker image inspect --format '{{.Architecture}}'`; `case "$PLATFORM" in *"$ARCH"*)` else `exit 1` | **Only hard check in the repo**: local post-build assertion that the built image's arch is a substring of the requested platform. [READ scripts/aws_bootstrap.sh:L43-47] |
| scripts/aws_bootstrap.sh:49-54 | `TAG="${ARCH}-${GIT_SHA}"` (+`-dirty`) | Arch is encoded in the immutable tag name (e.g. `arm64-<sha>`). Informational; nothing later parses it. [READ scripts/aws_bootstrap.sh:L49-54] |
| scripts/aws_bootstrap.sh:55-60 | pushes **both** `:latest` and `:${TAG}` | `:latest` is pushed every time, so an amd64 build would silently overwrite an arm64 `:latest`. [READ scripts/aws_bootstrap.sh:L55-60] |
| scripts/aws_bootstrap.sh:30-32 | `aws ecr create-repository ... --image-scanning-configuration scanOnPush=true` | No `--image-tag-mutability IMMUTABLE`: both tags are mutable. [READ scripts/aws_bootstrap.sh:L30-32] |
| scripts/aws_bootstrap.sh:70-71 | prints `ecr_image: "<URI>:<TAG>"` for the operator to paste | Manual step. [READ scripts/aws_bootstrap.sh:L70-71] |
| aws/aws_config.yaml:18-20 | comment: use `arm64-<git sha>` tag, not `:latest`; "must match the compute environment (Graviton/arm64)" | Comment only. [READ aws/aws_config.yaml:L18-20] |
| aws/aws_config.yaml:21 | `ecr_image: ".../vega4d:latest"` (placeholder account) | Shipped value **is** `:latest`, contradicting its own comment. No `image_arch` key exists anywhere in the file. [READ aws/aws_config.yaml:21] |
| aws/submit_campaign.py:70 | required config keys: region, s3, ecr_image, batch, campaign | No `image_arch` key read. [READ aws/submit_campaign.py:70] |
| aws/submit_campaign.py:349-350, :378 | `--image` CLI override of `ecr_image` | Any string accepted. [READ aws/submit_campaign.py:L349-350] |
| aws/submit_campaign.py:208-224 | `containerProperties`: image, command, VCPU/MEMORY, env | **No `runtimePlatform.cpuArchitecture`** (nor `operatingSystemFamily`). [READ aws/submit_campaign.py:L208-224] |
| aws/submit_campaign.py:229-257 | job definition: `platformCapabilities: ["EC2"]`, retry, timeout | Confirms EC2 (not Fargate); arch left to the CE. Matches [RAN] "platformCapabilities ["EC2"]". [READ aws/submit_campaign.py:L229-257] |
| aws/submit_campaign.py:325-328 | preflight: `account not in str(val)` for ecr_image and job_role_arn | Only an **account-id substring** check on the image URI; no ECR `describe-images`/`batch-get-image` manifest read, no arch, no tag-immutability check. [READ aws/submit_campaign.py:L325-328] |
| aws/submit_campaign.py:329-339 | preflight continues: queue ENABLED/VALID, `head_bucket` | No CE instance-type / arch inspection. [READ aws/submit_campaign.py:L329-339] |
| aws/submit_campaign.py:420-427 | dry-run `return 0` at :422, placeholder-account check at :424 | Confirms [RAN] "the dry-run branch returns BEFORE the placeholder-account check". [READ aws/submit_campaign.py:L420-427] |
| scripts/aws_batch_setup.sh:2, :22-24 | header: "EC2 Spot, Graviton/arm64"; "the two MUST match or every child fails with 'exec format error'" | Comment only. [READ scripts/aws_batch_setup.sh:L22-24] |
| scripts/aws_batch_setup.sh:70 | `echo "... arch=arm64 =="` | Hard-coded label; not derived from anything. [READ scripts/aws_batch_setup.sh:70] |
| scripts/aws_batch_setup.sh:153-157 | CE JSON: `type SPOT`, `allocationStrategy SPOT_CAPACITY_OPTIMIZED`, `instanceTypes ["c7g","m7g","c6g","m6g"]`, min 0 / max $MAXVCPUS | **Sets** the host arch (Graviton families only). **No `ec2Configuration`/`imageType`** (no `ECS_AL2023_ARM64`/`ECS_AL2_ARM64`), no `imageIdOverride`, no launch template. [READ scripts/aws_batch_setup.sh:L153-157] |
| docs/CAMPAIGN_RUNBOOK.md:40 | "Spot CE (Graviton)" | Doc. [READ docs/CAMPAIGN_RUNBOOK.md:40] |
| docs/CAMPAIGN_RUNBOOK.md:51-54 | copy the `arm64-<sha>` URI (not `:latest`); "Apple-Silicon note: this builds an **arm64** image (the script asserts it)" | Doc; the only mention of the **builder host** (an Apple-Silicon laptop). No EC2 builder instance type or AMI is named anywhere. [READ docs/CAMPAIGN_RUNBOOK.md:L51-54] |
| docs/CAMPAIGN_RUNBOOK.md:59-63 | smoke test runs local `vega4d:latest` | Gate exercises the local tag, not the pushed immutable tag. [READ docs/CAMPAIGN_RUNBOOK.md:L59-63] |
| docker/README.md:17 | `docker build --platform linux/arm64 ...` | Doc, consistent with Dockerfile:8. [READ docker/README.md:17] |
| docker/README.md:20-22 | "modern 8–16 core machine ... 2-core laptop or CI runner" | No arch or instance type for the builder. [READ docker/README.md:L20-22] |
| docs/AWS.md:10 | `docker build -f docker/Dockerfile -t vega4d:latest .` | **No `--platform`**: the image arch follows the build host's default (that an x86 host yields amd64 is external knowledge, not verifiable from the repo). [READ docs/AWS.md:10] |
| docs/BUILD.md:10 | `docker build -f docker/Dockerfile -t vega4d:latest .` | **No `--platform`** (same risk). [READ docs/BUILD.md:10] |
| aws/README.md:61-63 | "Spot **Graviton (arm64)** — it must match the image architecture ... or every child dies with 'exec format error'" | Doc. [READ aws/README.md:L61-63] |
| aws/README.md:65-74 | manual CE: `instanceTypes=c7g,m7g,c6g,m6g`, `SPOT_PRICE_CAPACITY_OPTIMIZED`, name `vega4d-spot-ce`, `--service-role ...` | Doc; Graviton consistent, other fields disagree with the script (see 1.3). [READ aws/README.md:L65-74] |
| aws/README.md:80-81 | "≥ 30 GB EBS or ECS AMI defaults" | AMI left to Batch defaults; no arm64 AMI named. [READ aws/README.md:L80-81] |
| .github/workflows/ci.yml:21, :39, :66 | `runs-on: ubuntu-latest` | The file names no architecture; that GitHub-hosted `ubuntu-latest` is x86_64 is external knowledge, not verifiable from the repo. [READ .github/workflows/ci.yml:21] |
| .github/workflows/ci.yml:70-80 | buildx `docker/build-push-action@v6`, `target: appbuild`, `push: false`, **no `platforms:`** | CI builds the `appbuild` stage at the runner's default platform and never pushes it; no arm64 build is ever exercised in CI (that the default is amd64 is external knowledge, not verifiable from the repo). [READ .github/workflows/ci.yml:L70-80] |
| .github/workflows/ci.yml:11, :65 | triggers on `branches: [main]` / `refs/heads/main` | [RAN] "branch master" — the docker-build job cannot fire on this repo's branch. [READ .github/workflows/ci.yml:11] |
| tests/test_aws_submit.py:44 | fixture pins `ecr_image` to `...vega4d:latest` | Test suite encodes the `:latest` form; no test asserts `runtimePlatform`, an `arm64-` prefix or tag immutability. [READ tests/test_aws_submit.py:44] |
| scripts/estimate_campaign.py:39 | "$/vCPU-hour (Graviton spot ~0.010-0.020)" | Cost model assumes Graviton. [READ scripts/estimate_campaign.py:39] |
| local image | — | [RAN] "NO vega4d image exists locally, so 'docker image inspect' could not be run." |
| local toolchain | — | [RAN] "compiled with g++ (Apple clang 17, arm64)" — the dev host is arm64; that an un-flagged `docker build` here would default to arm64 is external knowledge (Docker's default platform follows the daemon), not verifiable from the repo. |

#### 1.2 Absent (searched, not found)

| expected item | result |
|---|---|
| `image_arch` key in aws/aws_config.yaml or any reader | Absent repo-wide. [READ aws/aws_config.yaml:L5-40] |
| `runtimePlatform` / `cpuArchitecture` in the job definition | Absent. [READ aws/submit_campaign.py:L208-257] |
| `ec2Configuration` / `imageType` / `ECS_AL2*` / `imageIdOverride` in the CE | Absent. [READ scripts/aws_batch_setup.sh:L153-157] |
| `uname -m` / `platform.machine` arch branches in Dockerfile or entrypoint | Absent. |
| ECR manifest/arch preflight (`describe_images`, `batch_get_image`) in submit_campaign.py | Absent; only account-id substring. [READ aws/submit_campaign.py:L325-328] (scripts/aws_bootstrap.sh does call `aws ecr describe-images`, but only to print the digest, not the arch. [READ scripts/aws_bootstrap.sh:L61-62]) |
| Immutable-tag or `arm64-` prefix validation of `ecr_image` | Absent. |
| Builder EC2 instance type / AMI in any doc | Absent; only "Apple-Silicon" is named. [READ docs/CAMPAIGN_RUNBOOK.md:L53-54] |
| `FROM --platform=...` in Dockerfile | Absent (only the line-8 comment). [READ docker/Dockerfile:L25-125] |
| ECR `--image-tag-mutability IMMUTABLE` | Absent. [READ scripts/aws_bootstrap.sh:L30-32] |

#### 1.3 Disagreements (both locations, no winner picked)

| topic | A | B |
|---|---|---|
| `--platform` on the build command | docker/Dockerfile:8, docker/README.md:17, scripts/aws_bootstrap.sh:41 pass `--platform linux/arm64` | docs/AWS.md:10 and docs/BUILD.md:10 omit it (host-default arch) |
| `ecr_image` tag form | aws/aws_config.yaml:18-20 comment: immutable `arm64-<sha>`, not `:latest` | aws/aws_config.yaml:21 value and tests/test_aws_submit.py:44 use `:latest` |
| CE allocation strategy | scripts/aws_batch_setup.sh:153 `SPOT_CAPACITY_OPTIMIZED` | aws/README.md:70 `SPOT_PRICE_CAPACITY_OPTIMIZED` |
| CE name | scripts/aws_batch_setup.sh:65 `${QUEUE%-queue}-ce` → `vega4d-ce` | aws/README.md:68 `vega4d-spot-ce` |
| Batch service role | scripts/aws_batch_setup.sh:28 "no serviceRole is passed" | aws/README.md:74 passes `--service-role` |
| CI trigger branch | .github/workflows/ci.yml:11, :65 `main` | [RAN] "branch master" |
| Dataset provenance in docs | docs/BUILD.md:13 "~2 GB datasets downloaded" during build | docker/Dockerfile:56-59 datasets copied from context, not downloaded |

#### 1.4 Unknowns

- [UNKNOWN] Whether AWS Batch auto-selects the arm64 ECS-optimized AMI for `c7g/m7g/c6g/m6g` when `ec2Configuration` is omitted (scripts/aws_batch_setup.sh:153-157); determined by `describe-compute-environments` after creation or AWS docs, not by the repo.
- [UNKNOWN] Architecture of any image actually present in ECR today; needs `aws ecr batch-get-image`/`describe-images` (not permitted here).
- [UNKNOWN] Which host the operator will build on (Apple Silicon native vs x86 + QEMU emulation of a Geant4 compile); only docs/CAMPAIGN_RUNBOOK.md:53 hints Apple Silicon.
- [UNKNOWN] Whether the ECR repository was created with tag immutability outside the script.

#### 1.5 Verdict

Every place that *sets* an architecture says arm64: the bootstrap default `linux/arm64` [READ scripts/aws_bootstrap.sh:20], the Graviton-only `instanceTypes` [READ scripts/aws_batch_setup.sh:155], and all runbooks [READ aws/README.md:L61-63]. The only build that does not request arm64 is CI's never-pushed `appbuild` smoke on `ubuntu-latest` with no `platforms:` key [READ .github/workflows/ci.yml:L66-80] (that this yields x86 is external knowledge, not verifiable from the repo). Enforcement, however, rests on a single local `docker image inspect` in the bootstrap script [READ scripts/aws_bootstrap.sh:L43-47]; nothing on the AWS side (job definition, submitter preflight, CE AMI) pins or verifies it.

Verdict: arm64 end to end

Where a mismatch could still slip through unnoticed: (1) `ecr_image` ships as mutable `:latest` [READ aws/aws_config.yaml:21], the bootstrap re-pushes `:latest` on every build [READ scripts/aws_bootstrap.sh:L55-60] with `VEGA4D_PLATFORM` overridable [READ scripts/aws_bootstrap.sh:20], and the submitter checks only the account id in the URI [READ aws/submit_campaign.py:L325-328] with no `runtimePlatform` in the job definition [READ aws/submit_campaign.py:L208-257] — so an amd64 image under `:latest` would be submitted to Graviton hosts and fail at runtime with "exec format error" on all children. (2) docs/AWS.md:10 and docs/BUILD.md:10 give a `docker build` without `--platform`, so an operator following the crib sheet on an x86 host builds at the host default (amd64 — external knowledge, not verifiable from the repo) and bypasses the bootstrap assertion entirely.


---

## 2. Component map of the Geant4 path (Task 2)

### 2A. The C++ Geant4 application (`sim/`)

### 2a.1 Component map — `sim/` (C++17, Geant4 11.x)

All of `sim/` is one batch binary `vega4d_sim` plus a Geant4-free test binary. Call graph: `docker/entrypoint.sh` (modes `sim`/`pipeline`/`single`/`batch`; it also dispatches `test`/`shell`/`help` modes that do not reach the binary [READ docker/entrypoint.sh:210-238]) → `vega4d_sim` → Geant4 run manager → user actions. [READ docker/entrypoint.sh:93] [READ docker/entrypoint.sh:212]

| Component | Path | Role | Entry point(s) | Inputs | Outputs | Called by |
|---|---|---|---|---|---|---|
| CLI / main | `sim/main.cc` | parse flags, load+validate scene, pick physics list, build serial run manager, `BeamOn` | `main()` [READ sim/main.cc:128] | `--scene --out --nmuons --seed` (required), `--generator`, `--physics` [READ sim/main.cc:110-122] | stdout banner, exit code | `docker/entrypoint.sh` [READ docker/entrypoint.sh:93] |
| Scene parser | `sim/include/SceneModel.hh`, `sim/src/SceneModel.cc` | Geant4-free JSON → `Scene` structs + validation (nlohmann/json 3.11.3 vendored) [READ sim/vendor/nlohmann/json.hpp:68-70] | `loadScene`, `parseScene`, `validateScene` [READ sim/src/SceneModel.cc:152] [READ sim/src/SceneModel.cc:243] [READ sim/src/SceneModel.cc:253] | scene JSON text/file | `Scene` or `std::runtime_error` | `main.cc` [READ sim/main.cc:148]; tests |
| Geometry constants | `sim/include/Vega4DGeometry.hh` | contract §1 constants, claimed exact mirror of `src/vega4d/__init__.py` [READ sim/include/Vega4DGeometry.hh:4] | header only | — | — | Detector, Sampler, RunAction |
| Materials | `sim/include/Materials.hh`, `sim/src/Materials.cc` | NIST + 3 custom mixtures, lazy cache [READ sim/src/Materials.cc:65-88] | `Materials::get`, `Materials::blockMaterial` | §2 name, moisture | `G4Material*` or throw | DetectorConstruction |
| Geometry builder | `sim/include/DetectorConstruction.hh`, `sim/src/DetectorConstruction.cc` | world/block/rebar/defects/planes, boolean carving, SD wiring | `Construct`, `ConstructSDandField` [READ sim/src/DetectorConstruction.cc:59] [READ sim/src/DetectorConstruction.cc:246] | `Scene` | `G4VPhysicalVolume*` world | run manager via `main.cc` [READ sim/main.cc:171] |
| Physics list | `sim/main.cc` (no own file) | `FTFP_BERT(0)` default or `QGSP_BERT(0)` [READ sim/main.cc:173-180] | — | `--physics` | — | `main.cc` |
| Muon sampler | `sim/include/MuonSampler.hh`, `sim/src/MuonSampler.cc` | Geant4-free Gaisser/Guan cosmic sampler + mono mode, own `mt19937_64` [READ sim/include/MuonSampler.hh:33-36] | `MuonSampler::sample` [READ sim/src/MuonSampler.cc:91] | `(mode, seed)` | `MuonState` | PrimaryGeneratorAction; tests |
| Primary generator | `sim/include/PrimaryGeneratorAction.hh`, `sim/src/PrimaryGeneratorAction.cc` | `MuonState` → `G4ParticleGun(1)`, kinetic energy | `GeneratePrimaries` [READ sim/src/PrimaryGeneratorAction.cc:21-37] | sampler | one primary vertex/event | Geant4 kernel |
| Sensitive detector | `sim/include/PlaneSD.hh`, `sim/src/PlaneSD.cc`, `sim/include/HitRow.hh` | one row per (track, plane), pre-step kinematics, edep accumulated | `ProcessHits`, `drainRows` [READ sim/src/PlaneSD.cc:23] [READ sim/src/PlaneSD.cc:65] | `G4Step` | `std::vector<HitRow>` | Geant4 kernel; EventAction |
| Event action | `sim/include/EventAction.hh`, `sim/src/EventAction.cc` | drain SD rows, stamp `event_id`, hand to RunAction; progress print every 100000 events [READ sim/src/EventAction.cc:19-37] | `EndOfEventAction` | SD buffer | rows → `RunAction::writeRows` | Geant4 kernel |
| Output writer | `sim/include/RunAction.hh`, `sim/src/RunAction.cc` | zlib `gzopen/gzprintf` CSV, `.meta.json` sidecar, livetime | `BeginOfRunAction`, `writeRows`, `EndOfRunAction` [READ sim/src/RunAction.cc:89] [READ sim/src/RunAction.cc:102] [READ sim/src/RunAction.cc:135] | rows | `--out` file + sidecar | EventAction / kernel |
| Action init | `sim/include/ActionInitialization.hh`, `sim/src/ActionInitialization.cc` | wires PGA, RunAction, EventAction; `BuildForMaster` no-op [READ sim/src/ActionInitialization.cc:22-32] | `Build` | mode, seed, out, generator name | — | run manager |
| Build | `sim/CMakeLists.txt` | app target + optional `vega4d_cpp_tests` | — | Geant4, ZLIB | `vega4d_sim`, `install(... bin)` [READ sim/CMakeLists.txt:47] | `docker/Dockerfile:114-120` [READ docker/Dockerfile:114] |
| Tests | `sim/tests/test_scene_and_sampler.cc` | Geant4-free unit tests | `main()` [READ sim/tests/test_scene_and_sampler.cc:358] | — | "ALL TESTS PASSED (N checks)" | `scripts/test_cpp.sh` [READ scripts/test_cpp.sh:18-26]; CI `cpp-lite` [READ .github/workflows/ci.yml:37-48] |

### 2a.2 CLI / main (`sim/main.cc`)

| Item | Finding |
|---|---|
| Flags | `--scene`, `--out`, `--nmuons`, `--seed` required; `--generator` default `gaisser_plane`; `--physics` default `FTFP_BERT`; `--help/-h` → usage, exit 0 [READ sim/main.cc:37-45] [READ sim/main.cc:72-74] |
| Validation | `nmuons` in `[1, INT_MAX]`; physics in {FTFP_BERT, QGSP_BERT}; seed parsed `stoull` [READ sim/main.cc:85-122] |
| Exit codes | 1 = CLI error or unknown generator; 2 = scene load/validation error; 0 = success [READ sim/main.cc:130-152] [READ sim/main.cc:196]. Runtime errors inside Geant4 (unknown material thrown from `Materials::get` during `Construct`, `G4Exception(FatalException)` on `gzopen` failure, `std::logic_error` from sampler non-convergence) have no handler [READ sim/src/Materials.cc:60] [READ sim/src/RunAction.cc:93] [READ sim/src/MuonSampler.cc:119]; their process exit status is [UNKNOWN] (needs a run against a bad scene / unwritable path). |
| Env vars | none read by the binary (grep `getenv` over `sim/main.cc sim/src sim/include` = 0 hits). `G4*DATA` come from `geant4.sh` sourced by the entrypoint [READ docker/entrypoint.sh:73-77]. |
| Run manager | `G4RunManagerFactory::CreateRunManager(G4RunManagerType::SerialOnly)`, verbose 0 [READ sim/main.cc:167-169]; no `G4MULTITHREADED` define anywhere in `sim/` (grep = 0). Docker builds Geant4 itself with `-DGEANT4_BUILD_MULTITHREADED=ON` [READ docker/Dockerfile:84] but the app forces serial. |
| Seeding | `G4Random::setTheSeed(static_cast<long>(seed))` for physics; `MuonSampler` gets the full `uint64` for primaries [READ sim/main.cc:164] [READ sim/main.cc:182-183] |
| Printed where | banner (scene_id, #bars, #defects, material, moisture, generator, physics, nmuons, seed) to **stdout** [READ sim/main.cc:153-159]; UI verbosity set to 0 [READ sim/main.cc:186-190]; errors to stderr. Entrypoint redirects engine stdout to stderr [READ docker/entrypoint.sh:102]. |
| Physics list | `FTFP_BERT(0)` / `QGSP_BERT(0)` reference lists, `SetVerboseLevel(0)` [READ sim/main.cc:173-180]. **No EM option variant (`_EMZ/_EMY`), no production-cut setting, no step limiter** (grep `SetCuts|ProductionCut|SetDefaultCutValue|setCut|G4EmStandard|RegisterPhysics|StepLimit` over `sim/` non-vendor = 0 hits) → Geant4 defaults apply; the actual default cut value in the built 11.2.2 is [UNKNOWN] without running the binary. |

### 2a.3 Scene parser / validator (`SceneModel.cc`)

| Rule | Where |
|---|---|
| `schema_version` must start with `"0.1."` (any patch) | [READ sim/src/SceneModel.cc:257-259] |
| Required: root `schema_version, meta, world, rebar, defects`; `meta.scene_id`; `world.block_half_mm, material, moisture_saturation`; per bar `bar_id, x_mm, y_mm, segments (non-empty)`; per segment `z0_mm, z1_mm, r_steel_mm, r_rust_mm`; per defect `defect_id, type, shape, material, center_mm, half_mm` | [READ sim/src/SceneModel.cc:162-231] |
| Optional with defaults: `meta.seed/trajectory_id/t_days/step_index/degradation_kind/notes`, `world.chloride_front_mm`, `defect.rot_deg` | [READ sim/src/SceneModel.cc:168-173] [READ sim/src/SceneModel.cc:182] [READ sim/src/SceneModel.cc:231] |
| Unknown/extra keys are ignored (no `additionalProperties` check) | [READ sim/src/SceneModel.cc:152-241] (no rejection path exists) |
| Segments sorted by `z0`; must exactly partition `[-H, +H]` within 1e-6 mm; `z1 > z0`; `0 <= r_steel <= r_rust` | [READ sim/src/SceneModel.cc:211-212] [READ sim/src/SceneModel.cc:276-298] |
| `block_half_mm > 0` (not pinned to 500); material in 7-name set; moisture in `[0,1]`±tol | [READ sim/src/SceneModel.cc:262-266] [READ sim/src/SceneModel.cc:132-137] |
| Bar footprint inside block; unique `bar_id`; no two bar discs overlap | [READ sim/src/SceneModel.cc:301-317] |
| Defect: unique id, shape ∈ {box, ellipsoid}, type ∈ 6 names, material known, `half_mm > 0`, AABB must reach block interior (protrusion allowed) | [READ sim/src/SceneModel.cc:320-339] |
| Not checked: defect–defect overlap (handled by carving), defect–bar overlap (carved), `block_half_mm` vs fixed plane z (±600 mm) | [READ sim/src/SceneModel.cc:253-340] (no such branch) [READ sim/include/Vega4DGeometry.hh:27-28] |

Schema vs C++ leniency: `schemas/scene.schema.json` requires `meta.trajectory_id, t_days, step_index, seed, degradation_kind` and sets `additionalProperties: false` [READ schemas/scene.schema.json:22-30], the C++ parser accepts their absence — see Disagreements.

### 2a.4 Geometry builder (`DetectorConstruction.cc`)

| Element | Construction |
|---|---|
| World | `G4Box` 1500×1500×3000 mm half-extents, AIR [READ sim/src/DetectorConstruction.cc:61-65] [READ sim/include/Vega4DGeometry.hh:44-45] |
| Block | `G4Box` half = `scene.world.block_half_mm`, material `Materials::blockMaterial(material, moisture)` [READ sim/src/DetectorConstruction.cc:68-76] |
| Rebar | per segment: STEEL `G4Tubs(0, r_steel)` if `r_steel > 1e-6`; RUST `G4Tubs(r_steel, r_rust)` if annulus > 1e-6; placed as block daughters, **before** defects [READ sim/src/DetectorConstruction.cc:78-79] [READ sim/src/DetectorConstruction.cc:99-115] |
| Defect primitive | `G4Box` or `G4Ellipsoid` from `half_mm` [READ sim/src/DetectorConstruction.cc:125-131] |
| Bar carving | for each bar whose disc (radius `maxRust+1.0 mm`) meets the defect's xy-AABB: subtract a `G4Tubs` of radius `maxRust+0.02 mm`, half-length 1500 mm, oriented along block z in the defect's local frame via `G4Transform3D(rotInv, anchor)` [READ sim/src/DetectorConstruction.cc:141-168] [READ sim/include/DetectorConstruction.hh:51-53]. Uses the bar's **max** rust radius for the full height. |
| Later-defect carving | defect i subtracts every j>i whose AABB overlaps (margin 1 mm), inflated by 0.02 mm, transform `toBlock.inverse() * otherToBlock` [READ sim/src/DetectorConstruction.cc:171-196] |
| Block clipping | if `|center|+AABB > H-0.02` on any axis: `G4IntersectionSolid(solid, clipBox(H-0.02), G4Transform3D(rotInv, rotInv*(-center)))` [READ sim/src/DetectorConstruction.cc:198-216] |
| Placement | `G4PVPlacement(G4Transform3D(rot, center), ..., copyNo = defect_id, checkOverlaps)` [READ sim/src/DetectorConstruction.cc:224-229]; rotation `rotateX→Y→Z` = active `Rz·Ry·Rx` [READ sim/src/DetectorConstruction.cc:35-41] |
| Planes | one `PlaneLV` (AIR, 800 mm half, 0.1 mm thick) placed 6× at z = +800/+700/+600/−600/−700/−800 with copy number = plane_id [READ sim/src/DetectorConstruction.cc:233-244] |
| SD | `PlaneSD("Vega4DPlaneSD")` registered and attached to `PlaneLV` [READ sim/src/DetectorConstruction.cc:246-250] |
| Overlap checking | constructor default `checkOverlaps = true`; `main.cc` passes only the scene, so it is **on** for every placement [READ sim/include/DetectorConstruction.hh:42] [READ sim/main.cc:171]. Start-up cost for 49 bars × segments on AWS is [UNKNOWN]. |

### 2a.5 Materials (`Materials.cc`)

| Name | Recipe in C++ | Contract |
|---|---|---|
| AIR / CONCRETE / STEEL / WATER | `G4_AIR`, `G4_CONCRETE`, `G4_Fe`, `G4_WATER` via NIST [READ sim/src/Materials.cc:72-79] | [READ CONTRACTS.md:17-22] |
| RUST | 3.50 g/cm³, Fe 0.6285 / O 0.3602 / H 0.0113 by mass [READ sim/src/Materials.cc:22-32] | [READ CONTRACTS.md:21] match |
| CONCRETE_WET | 2.40, 0.958 G4_CONCRETE + 0.042 G4_WATER by mass [READ sim/src/Materials.cc:35-42] | [READ CONTRACTS.md:19] match |
| CONCRETE_HONEY | 1.38, mass fractions derived from 60/40 volume mix of G4 densities [READ sim/src/Materials.cc:45-57] | [READ CONTRACTS.md:23] match |
| Wet switch | `CONCRETE` + `moisture_saturation >= 0.5` → `CONCRETE_WET`; other named materials unchanged [READ sim/src/Materials.cc:90-95] [READ sim/include/Materials.hh:33] | threshold 0.5 not stated in CONTRACTS §2/§3 lines read [READ CONTRACTS.md:13-25] → whether 0.5 is contractual is [UNKNOWN] |

Python mirror uses the same numbers [READ src/vega4d/physics/materials.py:168-186].

### 2a.6 Primary generator (`MuonSampler.cc`, `PrimaryGeneratorAction.cc`)

| Item | Finding |
|---|---|
| Flux model | Gaisser 1990 with Guan et al. 2015 low-E + `cos θ*` (Chirkin params) [READ sim/src/MuonSampler.cc:17-22] [READ sim/src/MuonSampler.cc:59-67] |
| Window | E_total ∈ [0.2, 500] GeV, θ ≤ 70°, charge ratio 1.27, mono mode E_kin = 4 GeV [READ sim/include/MuonSampler.hh:86-90] |
| Sampling | log-uniform E proposal × uniform cos θ, rejection under `1.35 × (256×128 grid max)` of `Φ·cosθ·E`; up to 1e8 attempts then `std::logic_error` [READ sim/src/MuonSampler.cc:27-29] [READ sim/src/MuonSampler.cc:69-84] [READ sim/src/MuonSampler.cc:105-119] |
| Position | uniform on z = +2500 mm, |x|,|y| ≤ 1200 mm; direction downward [READ sim/src/MuonSampler.cc:93] [READ sim/src/MuonSampler.cc:136-137]. No aiming at the block. |
| RNG | `std::mt19937_64(seed)`, `u01 = (rng()>>11)·2⁻⁵³` [READ sim/src/MuonSampler.cc:86-89] |
| Gun | `G4ParticleGun(1)`, mu−/mu+ by pdg, **kinetic** energy set, time 0 [READ sim/src/PrimaryGeneratorAction.cc:17] [READ sim/src/PrimaryGeneratorAction.cc:30-36] |
| `ecomug` | listed as optional generator in the contract [READ CONTRACTS.md:71]; **absent** in `sim/` (grep -i ecomug = 0 hits in sim) |

### 2a.7 Hit recording (`PlaneSD.cc`, `EventAction.cc`, `HitRow.hh`)

- Row key `(track_id, plane_id)`; first step in a plane creates the row from **pre-step** position/momentum/E_kin/time; later steps only add `edep` [READ sim/src/PlaneSD.cc:31-62].
- `plane_id = GetCopyNumber(0)`; `is_primary = (track_id == 1)` [READ sim/src/PlaneSD.cc:28] [READ sim/src/PlaneSD.cc:46].
- **No particle filter**: every track stepping in a plane (secondaries, neutrals) gets a row [READ sim/src/PlaneSD.cc:23-63] (no PDG test present).
- `event_id` stamped at end of event; events with zero rows write nothing [READ sim/src/EventAction.cc:32-36]. Buffer cleared at `Initialize` [READ sim/src/PlaneSD.cc:16-21].
- Columns (normative header string) `event_id,plane_id,track_id,parent_id,pdg,is_primary,x_mm,y_mm,z_mm,px_MeV,py_MeV,pz_MeV,ekin_MeV,edep_MeV,t_ns` [READ sim/include/HitRow.hh:16-18] = contract [READ CONTRACTS.md:81].

### 2a.8 Output writer (`RunAction.cc`)

| Item | Finding |
|---|---|
| Hits file | `gzopen(out,"wb")` at run start, header line, rows `%lld,%d,%d,%d,%d,%d,%.4f,%.4f,%.4f,%.7g,%.7g,%.7g,%.7g,%.7g,%.4f` streamed per event [READ sim/src/RunAction.cc:91-98] [READ sim/src/RunAction.cc:107-110] |
| Sidecar path | `--out` with trailing `.csv.gz` → `.meta.json`, else append `.meta.json` [READ sim/src/RunAction.cc:61-69] |
| Sidecar fields | `n_primaries` (= `run->GetNumberOfEvent()`), `seed`, `engine:"geant4"`, `generator`, `equivalent_livetime_days`, `schema_version` (= compiled `kSchemaVersion` "0.1.0", **not** the scene's) [READ sim/src/RunAction.cc:125-132] [READ sim/src/RunAction.cc:140] [READ sim/include/Vega4DGeometry.hh:15]; matches contract field list [READ CONTRACTS.md:86]. Physics list, Geant4 version, scene_id, window are **not** recorded. |
| Livetime | `n / (240 cm)² / 1440` days, i.e. 1 μ cm⁻² min⁻¹ [READ sim/src/RunAction.cc:83-86] |
| Order | `gzclose` then meta → meta is the completion marker the entrypoint relies on [READ sim/src/RunAction.cc:136-141] [READ docker/entrypoint.sh:104-107] |
| Naming | the binary writes exactly `--out`; the contract name `hits_{scene_id}_w{www}.csv.gz` [READ CONTRACTS.md:78] is imposed by the entrypoint using the **file stem** as scene_id, not `meta.scene_id` [READ docker/entrypoint.sh:91-92] [READ docker/entrypoint.sh:135-136] |

### 2a.9 Build (`CMakeLists.txt`) and tests

| Item | Finding |
|---|---|
| Standard | C++17, extensions off [READ sim/CMakeLists.txt:17-19] |
| Build type | default `RelWithDebInfo` when unset [READ sim/CMakeLists.txt:20-22]; Dockerfile and BUILD.md pass `Release` [READ docker/Dockerfile:115] [READ docs/BUILD.md:49] — see Disagreements |
| Geant4 | `find_package(Geant4 REQUIRED)` with **no component list**, `include(${Geant4_USE_FILE})` [READ sim/CMakeLists.txt:24-25] |
| zlib | `find_package(ZLIB REQUIRED)`, link `ZLIB::ZLIB` [READ sim/CMakeLists.txt:26] [READ sim/CMakeLists.txt:44] |
| MT define | none set by the project; whatever `Geant4_USE_FILE` injects is [UNKNOWN] |
| Warnings | `-Wall -Wextra` (no `-Werror`) [READ sim/CMakeLists.txt:45]; `test_cpp.sh` adds `-Werror -O1` [READ scripts/test_cpp.sh:18] |
| Tests target | `VEGA4D_BUILD_TESTS` → `vega4d_cpp_tests` from `SceneModel.cc + MuonSampler.cc`, no G4/zlib [READ sim/CMakeLists.txt:50-66] |
| Test coverage | parsing/validation incl. 9 negative cases, rotation/intersection helpers, flux function, sampler statistics (20000 draws), determinism, mono mode [READ sim/tests/test_scene_and_sampler.cc:101-354]. **Not covered**: DetectorConstruction, Materials, PlaneSD, EventAction, RunAction (`metaPathFor`, livetime, CSV format), `main.cc` CLI. [RAN] "ALL TESTS PASSED (184368 checks)". |
| CI | `cpp-lite` job runs `scripts/test_cpp.sh` if present, else warns and passes [READ .github/workflows/ci.yml:47-51] |

### 2a.10 `sim/README.md` claims vs code

| README claim | Status |
|---|---|
| Exit codes 0/1/2 [READ sim/README.md:40] | matches [READ sim/main.cc:132] [READ sim/main.cc:151] |
| Serial run manager [READ sim/README.md:38-39] | matches [READ sim/main.cc:167-168] |
| Wet threshold 0.5 [READ sim/README.md:59-61] | matches [READ sim/include/Materials.hh:33] |
| Overlap strategy / 0.02 mm inflation [READ sim/README.md:62-67] | matches [READ sim/include/DetectorConstruction.hh:51] |
| "Degenerate scenes that fully hollow out a defect … Geant4 will complain" [READ sim/README.md:68-69] | no code path; whether Geant4 reports an empty boolean solid is [UNKNOWN] |
| `vendor/README.md` exists with v3.11.3 + SHA-256 [READ sim/README.md:97] [READ sim/vendor/README.md:6-8] | file exists; hash not verified (no hashing run) |
| Determinism given Geant4 version [READ sim/README.md:102] | Geant4 version is not written to the sidecar [READ sim/src/RunAction.cc:125-132] |
| "writes the `hits_*.csv.gz` pair" [READ sim/README.md:5] | naming is the caller's, not the binary's [READ sim/src/RunAction.cc:61-69] |

### 2a.11 Trace of one window

`entrypoint.sh single s3://B/scenes/traj_0001_t05.json s3://B/hits 20000 2 1236` → `run_s3_task` downloads to `$wd/traj_0001_t05.json`, scene_id = `traj_0001_t05` [READ docker/entrypoint.sh:157-165] → `run_window` builds `$wd/hits_traj_0001_t05_w002.csv.gz` and runs `vega4d_sim --scene … --out … --nmuons 20000 --seed 1236` (no `--generator`/`--physics` in `single`/`batch` modes → `gaisser_plane`, `FTFP_BERT`) [READ docker/entrypoint.sh:91-96] [READ docker/entrypoint.sh:167]. In the binary: CLI parse → `loadScene` validates → banner on stdout → `G4Random` seed → serial run manager → `DetectorConstruction(scene)` → `FTFP_BERT(0)` → `ActionInitialization` → `Initialize()` builds world/block/rebar/carved defects/6 planes + SD → `BeamOn(20000)` [READ sim/main.cc:130-193]. `BeginOfRunAction` gzopens the hits file and writes the header; each event: `MuonSampler::sample` → gun → tracking → `PlaneSD::ProcessHits` rows → `EndOfEventAction` stamps `event_id`, `writeRows`; `EndOfRunAction` gzcloses and writes `$wd/hits_traj_0001_t05_w002.meta.json` with `n_primaries=20000, seed=1236, engine="geant4", generator="gaisser_plane", equivalent_livetime_days=20000/57600/1440≈2.41e-4, schema_version="0.1.0"` [READ sim/src/RunAction.cc:83-86] [READ sim/src/RunAction.cc:125-132]; exit 0. Entrypoint verifies both files exist, uploads `hits_traj_0001_t05_w002.csv.gz` and `hits_traj_0001_t05_w002.meta.json` to `s3://B/hits/` [READ docker/entrypoint.sh:172-174]. `aws/fetch_results.py` later checks `n_primaries == nmuons` [READ aws/fetch_results.py:159].

### 2a.12 Observations for the authors (not fixes)

1. Bar carving uses each bar's **maximum** rust radius over its full height, so a defect adjacent to a thinner segment leaves a concrete ring (`r_rust(seg)` → `maxRust`) rather than defect material [READ sim/src/DetectorConstruction.cc:142-151].
2. Tracking planes sit at fixed ±600..800 mm while `block_half_mm` is only checked `> 0`; a scene with `block_half_mm > 600` would place planes inside the block with overlap checking on (inference from the cited lines; no file states this outcome explicitly) [READ sim/src/SceneModel.cc:262] [READ sim/src/DetectorConstruction.cc:240-242].
3. Sidecar `schema_version` is the compiled constant, not the parsed scene's `0.1.x` [READ sim/src/RunAction.cc:131].
4. `--physics` and `--generator` cannot be set from `single`/`batch` modes [READ docker/entrypoint.sh:167] [READ docker/entrypoint.sh:203].
5. Production cuts and EM option are Geant4 defaults with no project override (grep, 0 hits).

### 2B. The container: Dockerfile, entrypoint, S3 helper

#### 2b.1 Image build (docker/Dockerfile)

| Item | Finding |
|---|---|
| Stages / base | Three stages, all `ubuntu:22.04`: `g4build` [READ docker/Dockerfile:25], `appbuild` [READ docker/Dockerfile:94], `runtime` [READ docker/Dockerfile:125]. |
| Geant4 version | `ARG GEANT4_VERSION=11.2.2` [READ docker/Dockerfile:20]; primary source CERN GitLab tag archive, fallback GitHub mirror, `--strip-components=1` [READ docker/Dockerfile:47-54]. |
| Datasets | NOT downloaded in-build: `COPY docker/g4data/` into `/tmp/g4data` [READ docker/Dockerfile:64], each tarball MD5-checked (`md5sum -c`) and untarred into `/opt/geant4/share/Geant4/data` [READ docker/Dockerfile:62-75]; build fails with an explicit message if a tarball is missing [READ docker/Dockerfile:69-70]. The list is 11 tarballs (G4NDL 4.7.1, G4EMLOW 8.5, PhotonEvaporation 5.7, RadioactiveDecay 5.6, PARTICLEXS 4.0, PII 1.3, RealSurface 2.2, SAIDDATA 2.0, ABLA 3.3, INCL 1.2, ENSDFSTATE 2.3) [READ docker/g4datasets.txt:5-15]; G4TENDL deliberately omitted [READ docker/g4datasets.txt:3-4]. Host fetch: `scripts/fetch_g4data.sh` curls each file from two CERN hosts with resume (`-C -`), 30 attempts, MD5 via python hashlib [READ scripts/fetch_g4data.sh:16-53]. `docker/g4data/*` is gitignored except `.gitkeep` [READ .gitignore:45-46]; the checkout contains only `.gitkeep` (directory listing; inventory) so **no image can be built from this tree until `fetch_g4data.sh` runs** (~2.5 GB) [READ scripts/fetch_g4data.sh:7]. Consistent with [RAN] "NO vega4d image exists locally". |
| G4*DATA env | Not hardcoded in the image; set at container start by sourcing `/opt/geant4/bin/geant4.sh` [READ docker/Dockerfile:144-146] [READ docker/entrypoint.sh:73-80]. `GEANT4_INSTALL_DATADIR` points cmake at the pre-extracted dir [READ docker/Dockerfile:82]. |
| Geant4 CMake | `-DCMAKE_BUILD_TYPE=Release -DGEANT4_INSTALL_DATA=OFF -DGEANT4_USE_GDML=OFF -DGEANT4_BUILD_MULTITHREADED=ON -DGEANT4_USE_QT=OFF -DGEANT4_USE_OPENGL_X11=OFF`, Ninja, installed to `/opt/geant4` [READ docker/Dockerfile:77-89]. xerces-c intentionally absent (GDML OFF) [READ docker/Dockerfile:39-41]. |
| App build | `cmake -S sim -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH=/opt/geant4`; binary located via `find ... -name vega4d_sim` and installed to `/usr/local/bin/vega4d_sim` [READ docker/Dockerfile:113-120]. `sim/CMakeLists.txt` does define `install(TARGETS vega4d_sim ...)` [READ sim/CMakeLists.txt:47] and defaults to RelWithDebInfo when no build type is given [READ sim/CMakeLists.txt:20-22]; the Dockerfile overrides with Release. |
| Runtime contents | apt: python3, python3-pip, zlib1g, libexpat1, ca-certificates [READ docker/Dockerfile:127-133]; `/opt/geant4/{lib,share,bin}` copied, headers omitted [READ docker/Dockerfile:138-140]; `vega4d_sim` [READ docker/Dockerfile:141]; `LD_LIBRARY_PATH=/opt/geant4/lib` [READ docker/Dockerfile:143]; `/app` gets pyproject, README, CONTRACTS, src, configs, schemas, tests and `pip install ".[dev]" boto3` [READ docker/Dockerfile:150-157]; entrypoint -> `/usr/local/bin/vega4d-entrypoint`, helper -> `/usr/local/bin/vega4d-s3util`, both 0755 [READ docker/Dockerfile:159-161]. |
| USER / WORKDIR / ENTRYPOINT | No `USER` directive anywhere (runs as root; docker/README acknowledges root-owned output) [READ docker/Dockerfile:125-166] [READ docker/README.md:77-78]. `WORKDIR /work` [READ docker/Dockerfile:164]; `ENTRYPOINT ["/usr/local/bin/vega4d-entrypoint"]`, `CMD ["help"]` [READ docker/Dockerfile:165-166]. |
| Build context | `.dockerignore` excludes `.git .github data/ data2/ data_full/ .venv docs/ aws/ *.h5 *.csv.gz *.npz` etc. [READ .dockerignore:2-17]. `docker/` itself is not excluded, so `docker/g4data/` tarballs enter the context. |
| Platform | Dockerfile header and docker/README prescribe `--platform linux/arm64` [READ docker/Dockerfile:8] [READ docker/README.md:17]; `scripts/aws_bootstrap.sh` defaults `VEGA4D_PLATFORM=linux/arm64` and asserts the built arch [READ scripts/aws_bootstrap.sh:20,41-47]; Batch CE is Graviton c7g/m7g/c6g/m6g [READ scripts/aws_batch_setup.sh:155]. |

Observations on the build:
- **MT build vs serial engine.** Geant4 is built `GEANT4_BUILD_MULTITHREADED=ON` [READ docker/Dockerfile:84], but `main.cc` creates `G4RunManagerType::SerialOnly` [READ sim/main.cc:166-168]; the job definition gives 1 vCPU ([RAN] VCPU "1"). The MT build is therefore unused at runtime; docs/BUILD.md's troubleshooting row about MT row-ordering / `G4FORCENUMBEROFTHREADS=1` [READ docs/BUILD.md:96] describes a situation the engine cannot reach (see Disagreements).
- **`test` mode inside the image cannot pass `tests/test_entrypoint_sh.py`.** The test resolves `REPO/docker/entrypoint.sh` [READ tests/test_entrypoint_sh.py:16-17], but the runtime stage copies `tests/` into `/app` without `docker/` [READ docker/Dockerfile:151-155]; `test` mode does `cd /app && pytest` [READ docker/entrypoint.sh:224-226]. The same test also puts a *fake* `vega4d_sim` first on PATH, so even with the file present it would not exercise the real engine. [UNKNOWN] whether the other 108 tests need files excluded by `.dockerignore`.
- **CI never builds the image on this repo.** `ci.yml` triggers on `branches: [main]` [READ .github/workflows/ci.yml:9-12] and gates `docker-build` on `refs/heads/main` [READ .github/workflows/ci.yml:65]; the repo is on `master` ([RAN]). Even on `main`, the job runs `docker/build-push-action` with context `.` and no `fetch_g4data.sh` step [READ .github/workflows/ci.yml:71-80], so the build would stop at the missing-tarball check [READ docker/Dockerfile:69-70]. The CI comment still describes the *old* in-build download behaviour [READ .github/workflows/ci.yml:54-59].
- **Uncommitted container work.** `git status` shows `docker/Dockerfile`, `docker/README.md`, `docker/entrypoint.sh`, `docs/BUILD.md` modified and `.dockerignore`, `docker/g4data/`, `docker/g4datasets.txt`, `scripts/fetch_g4data.sh`, `tests/test_entrypoint_sh.py` untracked (read-only `git status`, this session); `scripts/aws_bootstrap.sh` and `scripts/aws_batch_setup.sh`, cited above as the platform/arch guard, are also untracked (read-only `git status`, this session). The diff moves the Dockerfile from `GEANT4_INSTALL_DATA=ON` + `GEANT4_INSTALL_DATA_TIMEOUT=3000` to the COPY-from-context scheme (read-only `git diff`, this session). The committed HEAD therefore describes a different build than the working tree.

#### 2b.2 Entrypoint (docker/entrypoint.sh)

Shell options: `set -euo pipefail` + `shopt -s inherit_errexit` [READ docker/entrypoint.sh:40-42]; `log` writes `[vega4d] ...` to stderr, `die` logs and `exit 1` [READ docker/entrypoint.sh:44-45]. S3 helper path overridable via `VEGA4D_S3UTIL` [READ docker/entrypoint.sh:47]. Geant4 env sourced at startup (with `set +u` guard); warning only if `geant4.sh` is missing [READ docker/entrypoint.sh:73-80].

| Mode | Dispatch | Behaviour |
|---|---|---|
| `sim <args>` | [READ docker/entrypoint.sh:211-213] | `exec vega4d_sim "$@"`; engine exit code propagates unchanged. |
| `pipeline --scene --out --nmuons --windows --seed [--generator] [--featurize]` | [READ docker/entrypoint.sh:111-149,214-216] | Defaults nmuons=2000, windows=1, seed=1234 [READ docker/entrypoint.sh:112]; validates uints and `windows>=1` [READ docker/entrypoint.sh:128-131]; loops `run_window` with seed `S+w` [READ docker/entrypoint.sh:138-140]; optional `vega4d-featurize --scenes dirname(scene) --hits OUT --out OUT/datasets` [READ docker/entrypoint.sh:143-148]. |
| `single SCENE_S3 OUT_S3 NMUONS WINDOW SEED` | [READ docker/entrypoint.sh:217-220] | Requires at least 5 args (`$# -ge 5`; a 6th and later are silently ignored) [READ docker/entrypoint.sh:218-219], calls `run_s3_task` [READ docker/entrypoint.sh:152-177]. Matches the Batch job-definition command `["single","Ref::scene","Ref::out","Ref::nmuons","Ref::window","Ref::seed"]` [READ aws/submit_campaign.py:214-215] ([RAN] confirms). |
| `batch` | [READ docker/entrypoint.sh:179-205,221-223] | Requires `VEGA4D_TASKS_S3` [READ docker/entrypoint.sh:180]; `index = ${AWS_BATCH_JOB_ARRAY_INDEX:-${VEGA4D_TASK_INDEX:-0}} + ${VEGA4D_TASK_OFFSET:-0}` [READ docker/entrypoint.sh:182]; downloads the whole task manifest [READ docker/entrypoint.sh:185]; inline python picks `tasks[index]` and emits tab-joined `scene_id, scene_s3, out_s3, window, seed, nmuons`, out-of-range -> `SystemExit` [READ docker/entrypoint.sh:187-199]. Submitter sets the same env names [READ aws/submit_campaign.py:273-274,286]. |
| `test [pytest args]` | [READ docker/entrypoint.sh:224-227] | `cd /app && exec python3 -m pytest -q`. |
| `shell [cmd]` | [READ docker/entrypoint.sh:228-230] | `exec bash "$@"`. |
| `help`/unknown | [READ docker/entrypoint.sh:231-237] | usage; unknown mode -> usage + `die` (exit 1). |

`run_window SCENE_FILE OUT_DIR SCENE_ID WINDOW NMUONS SEED [GENERATOR]` [READ docker/entrypoint.sh:88-109]:
- Output name `hits_{scene_id}_w%03d.csv.gz` [READ docker/entrypoint.sh:91-92]; command line echoed to stderr [READ docker/entrypoint.sh:97].
- Engine stdout redirected to stderr (`1>&2`); non-zero rc -> `die "vega4d_sim failed (rc=$?)"` [READ docker/entrypoint.sh:102]. The engine's rc is only *reported in the message*; the container exits **1** via `die` [READ docker/entrypoint.sh:45]. Engine codes: 1 bad CLI/generator, 2 scene load failure, 0 success [READ sim/main.cc:130-152,196]; `G4Exception(FatalException)` on meta-write failure [READ sim/src/RunAction.cc:118-120] -> [UNKNOWN] code (Geant4 abort path).
- Requires hits file and `.meta.json` sidecar to exist, else `die` [READ docker/entrypoint.sh:103-107]; the sidecar is written after `gzclose` in `EndOfRunAction` [READ sim/src/RunAction.cc:135-141], so it is a valid completion marker; the meta path derivation matches `RunAction::metaPathFor` [READ sim/src/RunAction.cc:61-68].
- Only the hits path goes to stdout [READ docker/entrypoint.sh:108]; the "banner" (engine chatter) goes to stderr.
- Partial output on crash: no temp-file-plus-rename in the engine; the gzip handle is closed in the destructor as a safety net [READ sim/src/RunAction.cc:55-57], so a truncated `.csv.gz` without sidecar may remain. In `pipeline` mode it stays in `--out`; in `single`/`batch` it stays in the `mktemp -d` dir, which is removed only on the success path [READ docker/entrypoint.sh:162,175] — nothing is uploaded (asserted by test, below). `--generator` cannot be passed in `single`/`batch` (run_s3_task calls run_window without it) [READ docker/entrypoint.sh:167]; the task manifest carries no generator field [READ docker/entrypoint.sh:197].

Exit codes (container): 0 success; 1 for every `die`, bad args, missing sidecar; S3 helper failure propagates the helper's own rc via `set -e`, which is 1 on all of the helper's own failure paths (`SystemExit(str)` and uncaught boto3 exceptions) [READ docker/s3util.py:21,38,44] but would be 2 for an argparse usage error; `sim` mode = engine rc; `test` mode = pytest rc; `batch` out-of-range index -> python `SystemExit(str)` = 1 under `set -e` [READ docker/entrypoint.sh:40,45,194-195,212,226].

Env vars consumed: `VEGA4D_S3UTIL` [READ docker/entrypoint.sh:47], `VEGA4D_TASKS_S3`, `AWS_BATCH_JOB_ARRAY_INDEX`, `VEGA4D_TASK_INDEX`, `VEGA4D_TASK_OFFSET` [READ docker/entrypoint.sh:180-182]; AWS credentials/region are consumed indirectly by boto3 in the helper (below). The job definition injects `AWS_DEFAULT_REGION` and `AWS_REGION` from `aws_config.yaml` [READ aws/submit_campaign.py:221-222] ([RAN] us-east-1).

#### 2b.3 S3 helper (docker/s3util.py)

| Aspect | Finding |
|---|---|
| Interface | `vega4d-s3util get s3://b/k /local` / `put /local s3://b/k` [READ docker/s3util.py:6-8,27-29]; run directly via shebang (file is chmod 0755 in the image) [READ docker/s3util.py:1] [READ docker/Dockerfile:161]. |
| Functions | `split_s3_uri` (urlparse; rejects non-`s3://`, empty bucket or key) [READ docker/s3util.py:18-22]; `main` [READ docker/s3util.py:25-52]. |
| Validation | Arguments validated before boto3 import; missing local file -> `SystemExit` [READ docker/s3util.py:32-39]; boto3 imported lazily with a clear error [READ docker/s3util.py:41-44]. |
| SDK / region | `boto3.client("s3")` with **no explicit region or Config** [READ docker/s3util.py:46]; region comes from the boto3 default chain (env `AWS_REGION`/`AWS_DEFAULT_REGION` set by the job definition [READ aws/submit_campaign.py:221-222], or instance metadata). Uses managed transfers `download_file` / `upload_file` [READ docker/s3util.py:48-51]. |
| Retry | No `botocore.config.Config(retries=...)` anywhere in `docker/` (grep `botocore|Config\(|retries|max_attempts` over docker/ returned nothing); relies on boto3 defaults. [UNKNOWN] whether default retry mode is adequate for 14,400 concurrent children ([RAN]). The only retry layer is Batch's `evaluateOnExit` which retries **only** `Host EC2*` status reasons ([RAN]); an S3 throttling failure exits 1 and is **not** retried. |
| Tests | No test imports or executes `s3util.py` (grep `s3util|split_s3_uri` over tests/*.py matched only the entrypoint test, which substitutes a fake). |

#### 2b.4 Shell tests (tests/test_entrypoint_sh.py)

Faked: the **engine** (`FAKE_SIM`, bash script that parses `--out/--nmuons/--seed`, prints chatter to stdout, writes a 2-line gzip CSV and a sidecar; `FAKE_SIM_FAIL=1` -> `exit 3`) [READ tests/test_entrypoint_sh.py:19-31] and the **S3 helper** (`FAKE_S3UTIL`, maps `s3://bucket/key` to `$FAKE_S3_ROOT/bucket/key`) [READ tests/test_entrypoint_sh.py:33-40]. Fixture puts both on PATH and sets `VEGA4D_S3UTIL` [READ tests/test_entrypoint_sh.py:43-56]; the entrypoint is run with `bash docker/entrypoint.sh` on the host [READ tests/test_entrypoint_sh.py:59-60]. Real Geant4, boto3 and the Dockerfile are never exercised.

| Test | Line | Asserts |
|---|---|---|
| `test_single_mode_uploads_hits_and_meta_without_stdout_leak` | [READ tests/test_entrypoint_sh.py:63-71] | rc 0; hits + meta land under `results/camp`; meta `n_primaries==100`, `seed==7`; **stdout empty**. |
| `test_batch_mode_selects_task_by_array_index_plus_offset` | [READ tests/test_entrypoint_sh.py:74-85] | 3-task manifest, `AWS_BATCH_JOB_ARRAY_INDEX=1`, `VEGA4D_TASK_OFFSET=1` -> task 2 (`w002`, seed 1002, nmuons 50). |
| `test_engine_failure_propagates_and_uploads_nothing` | [READ tests/test_entrypoint_sh.py:88-94] | rc != 0; stderr contains `vega4d_sim failed`; no `results/` directory created. |

Not covered: `pipeline` mode and `--featurize`, missing-sidecar path, out-of-range index, `VEGA4D_TASK_INDEX` fallback, `sim`/`test`/`shell` modes, the real `s3util.py`. These three tests are part of the [RAN] "111 passed".

#### 2b.5 Documentation consistency (docker/README.md, docs/BUILD.md, docs/AWS.md)

| Topic | Location A | Location B |
|---|---|---|
| Dataset acquisition | Dockerfile: datasets COPYed from `docker/g4data/` after host-side `fetch_g4data.sh` (curl) [READ docker/Dockerfile:56-75] | docs/BUILD.md: "the Docker build instead fetches `docker/g4datasets.txt` with `wget -c` ... before compiling" [READ docs/BUILD.md:91]; docs/BUILD.md §1: "~2 GB datasets downloaded" during the build [READ docs/BUILD.md:13]. |
| Build command | docker/README + Dockerfile: `fetch_g4data.sh` first, then `docker build --platform linux/arm64 ...` [READ docker/README.md:15-18] [READ docker/Dockerfile:7-8] | docs/BUILD.md and docs/AWS.md give `docker build -f docker/Dockerfile -t vega4d:latest .` with no fetch step and no `--platform` [READ docs/BUILD.md:10] [READ docs/AWS.md:10] — on an amd64 host this yields an image the Graviton CE cannot run [READ aws/README.md:61-63]. |
| Build time | Dockerfile: "~10-60 min" [READ docker/Dockerfile:10-11] | docker/README: "~30-60 minutes" [READ docker/README.md:22]; aws_bootstrap: "10-60 min" [READ scripts/aws_bootstrap.sh:40]. |
| Multithreading | docker/README: "Geant4 11.2.2 (multithreaded, ...)" [READ docker/README.md:4]; docs/BUILD.md MT row-order troubleshooting [READ docs/BUILD.md:96] | Engine is `SerialOnly` [READ sim/main.cc:166-168]. |
| `vega4d_sim` install | Dockerfile comment: "sim/CMakeLists.txt does not need an install() rule" [READ docker/Dockerfile:111-112] | CMakeLists has `install(TARGETS vega4d_sim RUNTIME DESTINATION bin)` [READ sim/CMakeLists.txt:47]. The two statements disagree; both locations given. |
| In-image test suite | docker/README: `docker run --rm vega4d:latest test` runs "the bundled pytest suite" [READ docker/README.md:62-63] | `tests/test_entrypoint_sh.py` needs `docker/entrypoint.sh` which is not in `/app` [READ tests/test_entrypoint_sh.py:16-17] [READ docker/Dockerfile:151-155]. |
| CI docker job | ci.yml comment: g4build "compiles Geant4 from source" and may exceed cache [READ .github/workflows/ci.yml:54-59] | No `fetch_g4data.sh` step, so the current Dockerfile fails at the tarball check [READ .github/workflows/ci.yml:71-80] [READ docker/Dockerfile:69-70]. |

docker/README correctly documents WORKDIR `/work`, the `geant4.sh` sourcing, `seed + window`, root ownership, and the ECR push flow [READ docker/README.md:43-99]; the ECR snippet uses a placeholder account `123456789012` [READ docker/README.md:90], the same placeholder present in `aws/aws_config.yaml` [READ aws/aws_config.yaml:21,33] that the submitter's non-dry-run guard checks [READ aws/submit_campaign.py:424-426]. No credential values were found in any container file.

### 2C. Cloud orchestration, featurize, and the end-to-end flowchart

### 2c.1 Cloud-orchestration components

| Component | Lang | Role | Entry point(s) | Inputs | Outputs | Called by |
|---|---|---|---|---|---|---|
| `aws/submit_campaign.py` | Python 3 (argparse, pyyaml; boto3 imported lazily) | Turn a genscenes manifest into S3 scene copies, an S3 task manifest, a Batch job-definition revision and ARRAY job(s) | `main()` [READ aws/submit_campaign.py:342]; CLI flags `--manifest --config --image --campaign --windows --muons --seed --limit-trajectories --job-name --no-sync --no-register --dry-run` [READ aws/submit_campaign.py:345-370] | `campaign_manifest.json` (default `data/scenes/...`) [READ aws/submit_campaign.py:345]; `aws/aws_config.yaml` [READ aws/submit_campaign.py:347] | S3 `scenes/<campaign>/<scene_id>.json`, `campaigns/<campaign>/tasks-<sha12>.json`, job-def revision, submit_job payloads; stdout JSON `{campaign, job_ids, tasks, tasks_s3, results_s3}` [READ aws/submit_campaign.py:460-462] | Operator per docs; unit-tested via importlib [READ tests/test_aws_submit.py:20-29] |
| `aws/fetch_results.py` | Python 3 | Download `results/<campaign>/` and verify CONTRACTS §6 invariants + completeness vs task manifest | `main()` [READ aws/fetch_results.py:250]; flags `--config --campaign --dest --prefix --no-download --tasks` [READ aws/fetch_results.py:253-264] | S3 results prefix; `tasks-*.json` (local or s3://, default newest in S3) [READ aws/fetch_results.py:283] | `<dest>/hits_*.csv.gz + .meta.json` (flattened by basename) [READ aws/fetch_results.py:74]; `<dest>/missing_tasks.json` [READ aws/fetch_results.py:164-165]; exit 0 / 2 [READ aws/fetch_results.py:245-247] | Operator; `submit_campaign` prints the fetch command [READ aws/submit_campaign.py:465]; tested [READ tests/test_aws_fetch.py:13-28] |
| `aws/aws_config.yaml` | YAML | Single config read by both Python tools and both shell scripts | n/a | — | Sections: `region` [READ aws/aws_config.yaml:10], `s3.{bucket,scenes_prefix,results_prefix,campaigns_prefix}` [READ aws/aws_config.yaml:12-16], `ecr_image` (placeholder account, `:latest`) [READ aws/aws_config.yaml:21], `batch.{job_queue,job_definition,vcpus,memory_mib,retries,timeout_seconds,job_role_arn}` [READ aws/aws_config.yaml:23-34], `campaign.{name,windows,muons_per_window,base_seed}` [READ aws/aws_config.yaml:36-40] | `load_config` [READ aws/submit_campaign.py:64-86]; fetch (requires only `region`,`s3`; also reads `campaign.name` as the default `--campaign` and the `s3.*_prefix` keys) [READ aws/fetch_results.py:275-279]; `cfgval` in setup script [READ scripts/aws_batch_setup.sh:36-39]; bootstrap region [READ scripts/aws_bootstrap.sh:17] |
| `aws/iam_policy_min.json` | IAM JSON (templated) | Union policy with `__BUCKET__ __REGION__ __ACCOUNT__` placeholders | n/a | — | 8 statements: `S3CampaignBucketList` (bucket ARN) [READ aws/iam_policy_min.json:5-9], `S3CampaignObjectsRW` (`/*`) [READ aws/iam_policy_min.json:11-20], `BatchSubmitAndInspect` (Resource `*`) [READ aws/iam_policy_min.json:22-38], `PassJobRoleToBatch` (hard-coded role name) [READ aws/iam_policy_min.json:40-44], `EcrAuthToken` [READ aws/iam_policy_min.json:46-50], `EcrPullVega4d` [READ aws/iam_policy_min.json:52-60], `LogsWrite`/`LogsRead` on `/aws/batch/job*` [READ aws/iam_policy_min.json:62-72] | `aws_batch_setup.sh` substitutes and keeps only `S3*` Sids for the job role [READ scripts/aws_batch_setup.sh:113-121]; `aws/README.md` sed recipe [READ aws/README.md:48-49] |
| `scripts/aws_bootstrap.sh` | bash + aws CLI + docker | ECR repo create-if-missing, docker login, host-side G4 datasets, `docker build --platform linux/arm64`, arch assert, tag `<arch>-<gitsha>[-dirty]`, push `:latest` + immutable tag | `bash scripts/aws_bootstrap.sh [region] [repo]` [READ scripts/aws_bootstrap.sh:5] | region from arg > YAML > CLI (mismatch = error) [READ scripts/aws_bootstrap.sh:17-24]; `docker/Dockerfile` [READ scripts/aws_bootstrap.sh:41]; `scripts/fetch_g4data.sh` [READ scripts/aws_bootstrap.sh:38] | ECR image; **prints** the URI to paste into `ecr_image:` (no write-back) [READ scripts/aws_bootstrap.sh:69-71] | Operator (runbook §3) [READ docs/CAMPAIGN_RUNBOOK.md:48] |
| `scripts/aws_batch_setup.sh` | bash + aws CLI + inline python | Idempotent creation of: S3 bucket w/ public-access block [READ scripts/aws_batch_setup.sh:83-92]; IAM `ecsInstanceRole` + instance profile [READ scripts/aws_batch_setup.sh:95-110]; IAM `vega4d-batch-job-role` with inline S3-only policy, re-put every run [READ scripts/aws_batch_setup.sh:123-131]; MANAGED SPOT CE `SPOT_CAPACITY_OPTIMIZED`, c7g/m7g/c6g/m6g, min 0 / max `$2` (default 256), default-VPC subnets + default SG [READ scripts/aws_batch_setup.sh:135-160]; job queue [READ scripts/aws_batch_setup.sh:180-185] | `--dry-run` / `[region] [maxvcpus]` [READ scripts/aws_batch_setup.sh:5-6]; refuses root unless `VEGA4D_ALLOW_ROOT=1` [READ scripts/aws_batch_setup.sh:55-63]; Spot-quota warning [READ scripts/aws_batch_setup.sh:73-80] | bucket/queue names from YAML; CE name derived `${QUEUE%-queue}-ce` → `vega4d-ce` [READ scripts/aws_batch_setup.sh:65] | Cloud resources; **prints** job-role ARN "put this in aws_config.yaml" (no write-back) [READ scripts/aws_batch_setup.sh:132,189] | Operator (runbook §2) [READ docs/CAMPAIGN_RUNBOOK.md:39-40] |
| `scripts/estimate_campaign.py` | Python 3 (argparse only) | Pure arithmetic: jobs = traj×steps×windows; core-h = muons/mups/3600×overhead; size = 60 B/muon; cost = core-h × $/vCPU-h [READ scripts/estimate_campaign.py:44-56] | `main()`; defaults mups 25, 300/12/4/20000, $0.015/vCPU-h, overhead 1.5 [READ scripts/estimate_campaign.py:31-41] | CLI args only (does NOT read any YAML) [READ scripts/estimate_campaign.py:31-41] | stdout table | Runbook §4/§7 [READ docs/CAMPAIGN_RUNBOOK.md:69,112] |
| `scripts/genscenes_chunked.py` | Python 3 | Resumable, time-boxed twin of `vega4d-genscenes`: per-trajectory parts in `_manifest_parts/`, assembles `campaign_manifest.json` when all done; exit 3 = more to do [READ scripts/genscenes_chunked.py:61-107] | `--config --out --subsample --max-seconds --status-only` [READ scripts/genscenes_chunked.py:36-40] | campaign YAML `campaign.*`, `paths.scenes` [READ scripts/genscenes_chunked.py:44-52]; `trajectory_seeds`, `generate_trajectory`, `write_trajectory` [READ scripts/genscenes_chunked.py:25-31] | scene JSON + `_gt.npz` + manifest (same shape as cli.py, via the shared `write_trajectory`) [READ scripts/genscenes_chunked.py:25-31] | Operator; referenced in `load_manifest` docstring [READ aws/submit_campaign.py:93-94] |
| `vega4d-genscenes` (`src/vega4d/scenes/cli.py`) | Python | Writes scenes/GT and `campaign_manifest.json` `{schema_version, campaign{...}, subsample, trajectories[{trajectory_id, degradation_kind, seed, scenes[...]}], config_snapshot}` [READ src/vega4d/scenes/cli.py:107-123] | `main` via pyproject `[project.scripts]` [READ pyproject.toml:25] | campaign YAML; default out dir `paths.scenes` or `data/scenes` [READ src/vega4d/scenes/cli.py:77] | scene entries `{scene_id, scene_file, gt_file, t_days, step_index}` [READ src/vega4d/scenes/trajectories.py:488-496] | Operator |
| `vega4d-featurize` (`features/cli.py` + `dataset.py`) | Python (h5py, numpy) | hits + GT → per-trajectory HDF5 | `main`; `--scenes --hits --out [--config]` [READ src/vega4d/features/cli.py:29-32]; errors → exit 1 [READ src/vega4d/features/cli.py:46-48] | see 2c.3 | `traj_XXXX.h5` with datasets `features_s1/s2, labels, change, frac` + attrs `schema_version, trajectory_id, engine, seeds, config, qc, scene_ids` [READ src/vega4d/features/dataset.py:281-299] | Operator; container `pipeline --featurize` [READ docker/entrypoint.sh:15-16] |

**Components named by the brief that do not exist in the repo** (searched by file name and by concept; see §0.3 and §0.4 for the search terms): `scripts/aws_iam_setup.sh` (IAM setup lives inside `scripts/aws_batch_setup.sh`), `aws/render_iam_policy.py` (placeholder substitution is a Python heredoc in `scripts/aws_batch_setup.sh` plus a hand `sed` in `aws/README.md`), `scripts/make_calibration_scenes.py` (no calibration scene generator or manifest anywhere), `configs/campaign_gold_geant4.yaml` (the Geant4 campaign is driven by the `campaign:` block of `aws/aws_config.yaml`; see §2c.4), `scripts/slice_manifest.py` (only `--limit-trajectories` exists). [RAN]

### 2c.2 submit_campaign.py internals

| Function | Lines | Behaviour |
|---|---|---|
| `load_config` | [READ aws/submit_campaign.py:64-86] | Requires `region, s3, ecr_image, batch, campaign`, `s3.bucket`, `batch.job_queue/job_definition`; defaults prefixes, `campaign.name="campaign"`, windows 4, muons 20000, base_seed 1 |
| `load_manifest` | [READ aws/submit_campaign.py:89-168] | Primary shape `trajectories[].scenes[]` [READ aws/submit_campaign.py:108-116]; `--limit-trajectories` slices first N [READ aws/submit_campaign.py:112-115]; relative paths resolve manifest-dir then CWD [READ aws/submit_campaign.py:152-155]; missing scene files are only a WARNING under `--dry-run` [READ aws/submit_campaign.py:156-161]; duplicate scene_id fatal [READ aws/submit_campaign.py:162-163] |
| `build_tasks` | [READ aws/submit_campaign.py:175-194] | One task per scene × window: `{index, scene_id, scene_s3, out_s3, window, seed=base_seed+index, nmuons}`; `out_s3 = s3://bucket/results/<campaign>` |
| `tasks_manifest_bytes` | [READ aws/submit_campaign.py:197-205] | `{schema_version 0.1.0, campaign, created_utc, n_tasks, tasks}`; sha256[:12] of these bytes names the key (so the timestamp makes the key unique per run) [READ aws/submit_campaign.py:387-391] |
| `build_job_definition` | [READ aws/submit_campaign.py:208-257] | command `["single","Ref::scene","Ref::out","Ref::nmuons","Ref::window","Ref::seed"]`; VCPU/MEMORY from `batch.vcpus/memory_mib`; region env; optional `jobRoleArn`/`executionRoleArn`; retry only on `Host EC2*`, else EXIT; `timeout_seconds`; `platformCapabilities ["EC2"]`; tags |
| `build_submissions` | [READ aws/submit_campaign.py:260-288] | `ARRAY_MAX = 10_000` [READ aws/submit_campaign.py:48]; chunk names `<job>-cNN`; `containerOverrides.command ["batch"]` + env `VEGA4D_TASKS_S3`, `VEGA4D_TASK_OFFSET`; size 1 → plain job with `VEGA4D_TASK_INDEX=0` |
| `sync_scenes` | [READ aws/submit_campaign.py:300-314] | `head_object` size-equal skip, else `upload_file` |
| `preflight` | [READ aws/submit_campaign.py:317-339] | STS account must appear in `ecr_image` and `job_role_arn`; queue ENABLED/VALID in YAML region; `head_bucket` |
| `main` ordering | [READ aws/submit_campaign.py:403-458] | dry-run returns at :422 **before** the `123456789012` placeholder guard at :424-427 and before `import boto3` at :429; then preflight → sync → `put_object` tasks → `register_job_definition` (or `--no-register`) → `submit_job` per chunk |

[RAN] "aws/submit_campaign.py --dry-run (script printed "DRY RUN: no AWS calls were made."; the dry-run branch returns BEFORE the placeholder-account check, so the placeholder config did not block it)" and "full manifest defaults: "3600 scenes x 4 windows = 14400 tasks ... split into 2 submit_job payloads with arrayProperties.size 10000 and 4400"" — consistent with the code above.

### 2c.3 fetch_results.py and vega4d-featurize contracts

| Aspect | fetch_results.py | features/dataset.py |
|---|---|---|
| Hits filename regex | `^hits_(.+)_w(\d{3})\.csv\.gz$` [READ aws/fetch_results.py:45] | `^hits_(.+)_w(\d{3})\.csv(\.gz)?$` (also plain .csv) [READ src/vega4d/features/dataset.py:36] |
| Discovery | lists S3 prefix, flattens to basename [READ aws/fetch_results.py:66-80] | authority order `campaign_manifest.json` > scene JSON `meta` blocks > hit filenames [READ src/vega4d/features/dataset.py:162-178]; manifest shapes accepted leniently [READ src/vega4d/features/dataset.py:56-107] |
| `.meta.json` requirement | REQUIRED: `n_primaries` int>0, `seed` int, `engine` ∈ {geant4,fastsim}, `generator` str, `equivalent_livetime_days` ≥0; `schema_version != 0.1.0` warns [READ aws/fetch_results.py:94-112]; orphan sidecars flagged [READ aws/fetch_results.py:215-217] | OPTIONAL: `_window_meta` returns `{}` when missing/unparseable [READ src/vega4d/features/dataset.py:220-230]; only `seed` and `engine` consumed, `engine` defaults `"unknown"` [READ src/vega4d/features/dataset.py:263-273] |
| Pairing hits ↔ scene/GT | by `(scene_id, window)` from the task list [READ aws/fetch_results.py:155] | `scenes_dir/<scene_id>.json` and `<scene_id>_gt.npz` by name [READ src/vega4d/features/dataset.py:183-186]; windows `hits_<sid>_w*.csv*` sorted by index [READ src/vega4d/features/dataset.py:188-192]; `scene_path` is recorded but never read in assembly (only `gt_path` + `windows` used) [READ src/vega4d/features/dataset.py:265-267] |
| Completeness | with `--tasks` (default: newest `tasks-*.json` in S3 by LastModified [READ aws/fetch_results.py:132-143]) every task needs hits+meta and `n_primaries == nmuons`; failures → `missing_tasks.json` [READ aws/fetch_results.py:146-166] | per trajectory, all steps must have the same window count, else `ValueError`; zero windows → `FileNotFoundError` [READ src/vega4d/features/dataset.py:242-252]; **missing GT npz silently becomes all-zero labels/change/frac** [READ src/vega4d/features/dataset.py:204-211] |
| Exit codes | 0 ok, 2 integrity/completeness problems [READ aws/fetch_results.py:245-247]; `SystemExit` (1) on arg/config errors [READ aws/fetch_results.py:271,281] | CLI 1 on `FileNotFoundError`/`ValueError` [READ src/vega4d/features/cli.py:46-48] |
| Dependencies | boto3 lazy (not needed for `--no-download`) [READ aws/fetch_results.py:55]; boto3 is **not** in `pyproject` deps (numpy, scipy, h5py, pyyaml, pandas) [READ pyproject.toml:13-19], docs say `pip install boto3 pyyaml` [READ aws/README.md:24] | h5py/numpy (declared) [READ pyproject.toml:14-16] |

### 2c.4 Which config drives a Geant4 campaign

| Parameter | `configs/campaign_full.yaml` | `aws/aws_config.yaml` | Consumer |
|---|---|---|---|
| campaign name | `vega4d_full_v1` [READ configs/campaign_full.yaml:8] | `vega4d_full_v1` [READ aws/aws_config.yaml:37] | genscenes manifest `campaign.name` [READ src/vega4d/scenes/cli.py:110]; submit S3 namespacing [READ aws/submit_campaign.py:374] |
| windows K / muons N | `windows.per_step: 4`, `muons_per_window: 20000` [READ configs/campaign_full.yaml:15-16] | `campaign.windows: 4`, `muons_per_window: 20000` [READ aws/aws_config.yaml:38-39] | submit reads **only** aws_config (or CLI flags) [READ aws/submit_campaign.py:375-376]; the `windows:` block of campaign_full.yaml is not read by submit (no reference to it in the file) |
| seeds | `campaign.seed: 42600907` (scene geometry) [READ configs/campaign_full.yaml:9] | `base_seed: 20260907` (simulation) [READ aws/aws_config.yaml:40] | two independent seed namespaces |
| paths | `data_full/{scenes,hits,datasets}` [READ configs/campaign_full.yaml:22-25] | S3 prefixes only [READ aws/aws_config.yaml:14-16] | submit default `--manifest data/scenes/...` [READ aws/submit_campaign.py:345] does not use `paths.scenes`; runbook passes `data_full/...` explicitly [READ docs/CAMPAIGN_RUNBOOK.md:103] |

Absent: no `configs/campaign_gold_geant4.yaml`, `campaign_pilot_fastsim.yaml`, `campaign_bulk_fastsim.yaml`; `ls configs` shows only `campaign_demo.yaml campaign_full.yaml degradation.yaml`. No "gold"/"calibration"/"slice" tooling anywhere; the only slicing mechanism is `--limit-trajectories` ("pilot slices") [READ aws/submit_campaign.py:359-361], which takes the *first N* trajectories, i.e. kinds cycle `i % len(kinds)` [READ src/vega4d/scenes/cli.py:90] so N=6 gives one per kind but N=4 (runbook) covers only 4 of 6 kinds. [RAN] "The brief's scripts/make_calibration_scenes.py and scripts/slice_manifest.py do not exist, so no calibration manifest exists; the gold slice was hand-built by the orchestrator."

### 2c.5 IAM policy vs what the scripts actually call

| Caller | Calls | Covered by `iam_policy_min.json`? |
|---|---|---|
| `submit_campaign.py` | `s3:HeadObject/PutObject/HeadBucket`, `batch:DescribeJobQueues/RegisterJobDefinition/SubmitJob`, `sts:GetCallerIdentity` [READ aws/submit_campaign.py:305,312,324,330,336,440,448,455] | S3 + Batch yes [READ aws/iam_policy_min.json:5-38]; STS not listed ([UNKNOWN] whether the authors rely on GetCallerIdentity needing no permission) |
| container (`s3util`) | `download_file`, `upload_file` via job role [READ docker/s3util.py:46-51] | yes (`S3*` statements, trimmed into the job role) [READ scripts/aws_batch_setup.sh:119] |
| `aws_batch_setup.sh` | `iam:CreateRole/AttachRolePolicy/PutRolePolicy/CreateInstanceProfile`, `ec2:DescribeSubnets/SecurityGroups`, `service-quotas:*`, `batch:CreateComputeEnvironment/CreateJobQueue`, `s3:CreateBucket/PutPublicAccessBlock` [READ scripts/aws_batch_setup.sh:73,87-91,99-106,127-130,135-140,160,184] | **none of these** are in the "min" policy (no `iam:Create*`, `ec2:*`, `service-quotas:*`, `batch:Create*`, `s3:CreateBucket`) [READ aws/iam_policy_min.json:1-74]; `aws/README.md` describes the policy as "the union of everything needed" [READ aws/README.md:29] |
| `aws_bootstrap.sh` | `ecr:DescribeRepositories/CreateRepository/GetLoginPassword/DescribeImages` + push [READ scripts/aws_bootstrap.sh:30-31,35,61] | only `ecr:GetAuthorizationToken` + pull actions [READ aws/iam_policy_min.json:46-60]; no `ecr:CreateRepository`/`PutImage`/`InitiateLayerUpload` |

Working-tree note: [RAN] "working tree dirty: 17 tracked files modified ... many untracked files"; `git status --short` on this component shows `aws/{README.md,aws_config.yaml,fetch_results.py,iam_policy_min.json,submit_campaign.py}`, `docker/Dockerfile` and `docker/entrypoint.sh` tracked-but-modified (earlier versions are committed), `docs/AWS.md` tracked and clean, and `configs/campaign_full.yaml`, `docs/CAMPAIGN_RUNBOOK.md`, `scripts/aws_batch_setup.sh`, `scripts/aws_bootstrap.sh`, `scripts/estimate_campaign.py`, `scripts/genscenes_chunked.py`, `tests/test_aws_*.py` untracked [RAN] git status --short — i.e. the shell scripts, runbook, full-campaign config and AWS tests exist only in the working tree, and the aws/ and docker/ files as audited differ from their committed versions.

### 2c.6 The three docs

- `docs/AWS.md` — 58-line operator crib sheet: five commands, mechanics paragraph, $6.7/M-muon cost table [READ docs/AWS.md:6-57]. Step 0 builds with a plain `docker build` (no `--platform`) and never mentions `aws_batch_setup.sh`/`aws_bootstrap.sh` [READ docs/AWS.md:9-11].
- `aws/README.md` — full walkthrough: ASCII dataflow, IAM split table, hand-rolled CE/queue commands, config, genscenes, submit, monitor, fetch, cost assumptions [READ aws/README.md:7-174].
- `docs/CAMPAIGN_RUNBOOK.md` — gated runbook for `vega4d_full_v1` using the scripts: IAM identity + quota, setup script, bootstrap, smoke test, physics gate, pilot slice, full submit, fetch/featurize, budget guardrails [READ docs/CAMPAIGN_RUNBOOK.md:12-135].

Mutual inconsistencies are listed in the disagreements block (retries 2 vs 3; CE name/strategy/service-role; pilot size; full-campaign cost; build procedure; demo manifest under a `vega4d_full_v1` S3 namespace).

### 2c.7 End-to-end Geant4 path

```mermaid
flowchart TD
  subgraph L1["laptop: scene generation"]
    CFG["configs/campaign_full.yaml"]
    GS["vega4d-genscenes (scenes/cli.py:main)<br/>or scripts/genscenes_chunked.py"]
    SC["data_full/scenes/<scene_id>.json + <scene_id>_gt.npz"]
    MAN["campaign_manifest.json<br/>trajectories[].scenes[].{scene_id, scene_file, gt_file, step_index}"]
  end
  CFG --> GS
  GS -->|"write_trajectory"| SC
  GS --> MAN

  subgraph L2["laptop: aws/submit_campaign.py"]
    LC["load_config (aws/aws_config.yaml)"]
    LM["load_manifest (--limit-trajectories)"]
    BT["build_tasks: seed = base_seed + index"]
    BJ["build_job_definition: cmd single Ref::scene ..."]
    BS["build_submissions: chunks of ARRAY_MAX=10000"]
  end
  MAN --> LM
  LC --> BT
  LM --> BT
  LC --> BJ
  BT --> BS

  subgraph S3["S3 (s3.bucket)"]
    S3S["scenes/<campaign>/<scene_id>.json"]
    S3T["campaigns/<campaign>/tasks-<sha12>.json"]
    S3R["results/<campaign>/hits_<scene_id>_w<www>.csv.gz + .meta.json"]
  end
  SC -->|"sync_scenes (head_object size-skip, upload_file)"| S3S
  BT -->|"tasks_manifest_bytes, put_object"| S3T

  subgraph B["AWS Batch (region)"]
    RJ["register_job_definition -> vega4d-sim:rev"]
    SJ["submit_job x chunks<br/>arrayProperties.size <= 10000<br/>env VEGA4D_TASKS_S3, VEGA4D_TASK_OFFSET; cmd batch"]
    CH["array children on vega4d-queue / vega4d-ce<br/>(Spot Graviton, 1 vCPU, 2048 MiB, 7200 s, retry Host EC2* only)"]
  end
  BJ --> RJ
  BS --> SJ
  RJ --> SJ
  SJ --> CH

  subgraph C["container: ECR image, docker/entrypoint.sh"]
    MB["mode_batch<br/>index = AWS_BATCH_JOB_ARRAY_INDEX + VEGA4D_TASK_OFFSET"]
    RT["run_s3_task<br/>vega4d-s3util get scene"]
    RW["run_window -> vega4d_sim --scene --out --nmuons --seed"]
    UP["vega4d-s3util put hits + .meta.json"]
  end
  CH -->|"entrypoint batch"| MB
  S3T -->|"tasks.json[index]"| MB
  MB --> RT
  S3S -->|"scene JSON"| RT
  RT --> RW
  RW -->|"hits_*.csv.gz; .meta.json = completion marker"| UP
  UP --> S3R

  subgraph L3["laptop: fetch + featurize"]
    FR["aws/fetch_results.py<br/>download -> verify (gzip magic, meta keys) -> check_completeness"]
    HD["data_full/hits/ hits_*.csv.gz + .meta.json<br/>(missing_tasks.json on gaps; exit 2)"]
    FZ["vega4d-featurize<br/>dataset.py: discover_campaign -> build_trajectory_h5"]
    H5["data_full/datasets/traj_XXXX.h5"]
  end
  S3R --> FR
  S3T -.->|"latest_tasks_s3"| FR
  FR --> HD
  HD --> FZ
  MAN --> FZ
  SC -->|"_gt.npz"| FZ
  FZ --> H5
```

Node sources: entrypoint modes [READ docker/entrypoint.sh:5-37], `run_window` [READ docker/entrypoint.sh:88-109], `run_s3_task` [READ docker/entrypoint.sh:152-177], `mode_batch` [READ docker/entrypoint.sh:179-205], dispatch [READ docker/entrypoint.sh:210-238], `vega4d-s3util` = `docker/s3util.py` installed with boto3 [READ docker/Dockerfile:157-165].


---

## 3. Interfaces and contracts (Task 3)

### 3A. Scene JSON contract

### 3a.1 Scope and sources

Four validators exist for the same scene file: the C++ parser (`sim/src/SceneModel.cc`), the Python dataclass constructors (`scenes/model.py`), the Python hand-rolled structural check + optional `jsonschema` pass (`scenes/io.py`), and the published draft-07 schema (`schemas/scene.schema.json`). The schema file is generated from `io.SCENE_SCHEMA` and a test keeps them byte-equal [READ src/vega4d/scenes/io.py:3-5] [READ tests/test_scenes_model_io.py:135-139]. The `jsonschema` pass is optional and in practice OFF: it only runs if the package is importable [READ src/vega4d/scenes/io.py:244-247], `jsonschema` is not a declared dependency [READ src/vega4d/scenes/io.py:239-241], and no `jsonschema*` directory exists in `.venv/lib/python3.12/site-packages` (checked with `ls | grep -i ^jsonschema`). So the schema's `pattern`, `enum`, `minimum`, `exclusiveMinimum` and `additionalProperties:false` rules are enforced on the Python side only where the dataclasses or `_structural_check` duplicate them.

Every scene writer goes through `save_scene` -> `validate_scene_dict` [READ src/vega4d/scenes/io.py:259-266]: `write_trajectory` calls `save_scene` [READ src/vega4d/scenes/trajectories.py:472-481], and both the CLI and the chunked script call `write_trajectory` [READ src/vega4d/scenes/cli.py:94-95] [READ scripts/genscenes_chunked.py:74-75]. The fastsim engine reads scenes via `load_scene` [READ src/vega4d/fastsim/engine.py:83-86]; the Geant4 app via `loadScene` [READ sim/src/SceneModel.cc:243-249].

### 3a.2 schema_version acceptance

| Rule | C++ | Python | Schema | CONTRACTS | Agree? |
|---|---|---|---|---|---|
| Accepted versions | string prefix `"0.1."` (any suffix, e.g. `0.1.`, `0.1.zz`) [READ sim/src/SceneModel.cc:257-259] | `major.minor` of file == `SCHEMA_VERSION` `0.1.0` -> `0.1.*` [READ src/vega4d/scenes/io.py:278-284] [READ src/vega4d/__init__.py:8] | any `^\d+\.\d+\.\d+$` [READ schemas/scene.schema.json:16-19] | literal `"0.1.0"` in example; "any change requires bumping schema_version" [READ CONTRACTS.md:3] [READ CONTRACTS.md:33] | C++ and Python loader agree on well-formed `0.1.x` (edge case: a two-component `"0.1"` passes Python [READ src/vega4d/scenes/io.py:281] but fails the C++ `rfind("0.1.", 0)` prefix test, which requires the trailing dot [READ sim/src/SceneModel.cc:257]); schema is looser (any semver); CONTRACTS states no compatibility policy |
| Missing `schema_version` | rejected (required string) [READ sim/src/SceneModel.cc:162] | `load_scene` rejects [READ src/vega4d/scenes/io.py:279-280]; but `Scene.from_dict` alone defaults to `0.1.0` [READ src/vega4d/scenes/model.py:334] | required [READ schemas/scene.schema.json:7-13] | - | agree on load path |
| Version written by C++ sidecar | `kSchemaVersion = "0.1.0"` [READ sim/include/Vega4DGeometry.hh:15] used in meta.json [READ sim/src/RunAction.cc:131] | `SCHEMA_VERSION = "0.1.0"` [READ src/vega4d/__init__.py:8] | - | `"schema_version": "0.1.0"` in sidecar [READ CONTRACTS.md:86] | agree |

[UNKNOWN] Whether the C++ prefix test is meant to accept patch versions other than `0.1.0` (Python explicitly says "patch may differ" [READ src/vega4d/scenes/io.py:273-274]; the C++ header comment says "0.1.x" [READ sim/include/SceneModel.hh:101]); no document states a compatibility policy.

### 3a.3 What the C++ parser rejects (SceneModel.cc), and whether Python/schema agree

Parse-stage rejections (all via `fail` -> `std::runtime_error`):

| Check | C++ | Python | Schema | Agree? |
|---|---|---|---|---|
| JSON parse error / top-level not object | [READ sim/src/SceneModel.cc:153-159] | `json.loads` raises; `_structural_check` requires Mapping [READ src/vega4d/scenes/io.py:168-169] | type object | yes |
| Root keys `schema_version, meta, world, rebar, defects` all required | [READ sim/src/SceneModel.cc:162-218] | required [READ src/vega4d/scenes/io.py:170-172]; but `Scene.from_dict` tolerates missing world/rebar/defects [READ src/vega4d/scenes/model.py:336-338] | required [READ schemas/scene.schema.json:7-13] | yes on load path |
| `meta.scene_id` required string; all other meta keys OPTIONAL with defaults (seed 0, trajectory_id "", step_index 0, degradation_kind "") | [READ sim/src/SceneModel.cc:167-173] | all six meta keys required and type-checked [READ src/vega4d/scenes/io.py:179-190] | six required [READ schemas/scene.schema.json:22-29] | **No** — C++ is looser; a C++-valid scene can be Python-invalid |
| `meta.degradation_kind` enum | **not checked** by C++ (plain string) [READ sim/src/SceneModel.cc:172] | enum enforced [READ src/vega4d/scenes/model.py:31-33] [READ src/vega4d/scenes/model.py:66-69] | enum [READ schemas/scene.schema.json:49-58] | **No** |
| `meta.t_days >= 0`, `step_index >= 0` | not checked | enforced [READ src/vega4d/scenes/model.py:70-73] | `minimum: 0` [READ schemas/scene.schema.json:38-45] | **No** (C++ looser) |
| `world.moisture_saturation` | **REQUIRED number** [READ sim/src/SceneModel.cc:180-181] | optional, default 0.0 [READ src/vega4d/scenes/model.py:135] | optional (required = block_half_mm, material only) [READ schemas/scene.schema.json:67-70] | **No** — a schema-valid hand-written scene without it is rejected by C++ (Python writer always emits it [READ src/vega4d/scenes/model.py:122-128], so generated scenes are unaffected) |
| `world.chloride_front_mm >= 0` | optional, no range check [READ sim/src/SceneModel.cc:182] | enforced [READ src/vega4d/scenes/model.py:119-120] | `minimum: 0` | **No** (C++ looser) |
| `bar_id`, `defect_id` must be JSON integers (`is_number_integer`) | [READ sim/src/SceneModel.cc:39-45] [READ sim/src/SceneModel.cc:193] [READ sim/src/SceneModel.cc:225] | `int(...)` coercion [READ src/vega4d/scenes/model.py:231] [READ src/vega4d/scenes/model.py:280] | integer, `minimum: 0` | mostly; C++ has no `>= 0` check |
| `segments` non-empty array of objects with 4 numbers | [READ sim/src/SceneModel.cc:196-208] | [READ src/vega4d/scenes/io.py:207-214] | `minItems: 1` | yes |
| `center_mm`, `half_mm` vec3 of numbers; `rot_deg` optional vec3 | [READ sim/src/SceneModel.cc:54-73] [READ sim/src/SceneModel.cc:229-231] | [READ src/vega4d/scenes/io.py:228-233] | [READ schemas/scene.schema.json:203-227] | yes |
| Unknown extra keys | **ignored** by C++ (lookups by name only) | ignored by `_structural_check`; rejected only by the (not installed) jsonschema pass | `additionalProperties: false` throughout [READ schemas/scene.schema.json:14] | **No** — schema forbids, both runtime validators allow |

Validation-stage rejections (`validateScene`, [READ sim/src/SceneModel.cc:253-340]):

| Check | C++ | Python | Agree? |
|---|---|---|---|
| `block_half_mm > 0` | [READ sim/src/SceneModel.cc:261-262] | [READ src/vega4d/scenes/model.py:115-116] | yes |
| world material in 7-name set | [READ sim/src/SceneModel.cc:132-137] [READ sim/src/SceneModel.cc:263-264] | [READ src/vega4d/scenes/model.py:24-26] [READ src/vega4d/scenes/model.py:113-114] | yes (same 7 names; schema [READ schemas/scene.schema.json:79-87]) |
| `moisture_saturation` in [0,1] (C++ tol 1e-6) | [READ sim/src/SceneModel.cc:265-266] | [READ src/vega4d/scenes/model.py:117-118] | yes |
| Duplicate `bar_id` | [READ sim/src/SceneModel.cc:269-272] | [READ src/vega4d/scenes/model.py:308-310] | yes |
| Segments partition [-H,+H], H = **`world.block_half_mm`**, tol 1e-6; `z1 > z0 + tol`; contiguity | [READ sim/src/SceneModel.cc:275-299] | partition of [-**`BLOCK_HALF_MM`**, +500] hard-coded constant, tol 1e-6 [READ src/vega4d/scenes/model.py:192-207] | **Only when block_half_mm == 500**; for any other legal `block_half_mm` the two disagree (see Disagreements) |
| `r_steel >= 0`, `r_rust >= r_steel` (C++ tol 1e-6; Python tol 1e-12) | [READ sim/src/SceneModel.cc:288-291] | [READ src/vega4d/scenes/model.py:153-158] | yes (tolerances differ) |
| Bar footprint (|x|+r_rust_max, |y|+r_rust_max) inside block | [READ sim/src/SceneModel.cc:301-304] | **absent** (model.py has no x/y check) | **No** — C++-only |
| No two bar footprints overlap in (x,y) | [READ sim/src/SceneModel.cc:307-317] | **absent** (grep `overlap|footprint` in `src/vega4d/scenes/*.py` hits segment-partition text only [READ src/vega4d/scenes/model.py:9] [READ src/vega4d/scenes/model.py:192] [READ src/vega4d/scenes/model.py:204]) | **No** — C++-only |
| Duplicate `defect_id` | [READ sim/src/SceneModel.cc:320-323] | [READ src/vega4d/scenes/model.py:311-313] | yes |
| Defect `shape`/`type`/`material` enums | [READ sim/src/SceneModel.cc:139-148] [READ sim/src/SceneModel.cc:324-327] | [READ src/vega4d/scenes/model.py:27-30] [READ src/vega4d/scenes/model.py:254-259] | yes (schema [READ schemas/scene.schema.json:173-201]) |
| `half_mm > 0` (all three) | [READ sim/src/SceneModel.cc:328-329] | [READ src/vega4d/scenes/model.py:263-264] | yes |
| Defect AABB must intersect block interior (`|c_i| - aabb_i < H - tol` on every axis) | [READ sim/src/SceneModel.cc:334-338] | **absent** | **No** — C++-only |

Note on error channel: C++ wraps only `json::parse` and `validateScene` in try/catch [READ sim/src/SceneModel.cc:154-157] [READ sim/src/SceneModel.cc:235-239]; the optional-field reads `jm.value("seed", 0LL)` etc. [READ sim/src/SceneModel.cc:168-173] will throw nlohmann `type_error` (not `std::runtime_error`) if, e.g., `seed` is a string. `sim/main.cc` wraps `loadScene` in `catch (const std::exception& e)` and returns 2 [READ sim/main.cc:147-152], so this still maps to the documented exit code 2 ("scene load/validation error" [READ sim/README.md:40]) (that nlohmann `type_error` derives from `std::exception` is external knowledge, not verifiable from the repo).

### 3a.4 Defect protrusion: who clips, who rejects — the "64-scene" rule

| Aspect | Location | Behaviour |
|---|---|---|
| Committed HEAD C++ rule | `git diff sim/src/SceneModel.cc` (removed lines): `if (fabs(c)+a > H+tol) err("bounding box extends outside the block")` | **Rejected any defect protruding past a face** |
| Working-tree C++ rule (uncommitted, `git status` = ` M`) | [READ sim/src/SceneModel.cc:330-338] | Protrusion allowed; rejects only a defect **entirely** outside on some axis |
| Working-tree C++ header doc | [READ sim/include/SceneModel.hh:106-108] | "AABB intersects the block interior (protrusion beyond a face is clipped by the detector construction)" |
| C++ unit test (uncommitted change) | [READ sim/tests/test_scene_and_sampler.cc:174-183] | Case (g) flipped from CHECK_THROWS(protrude) to CHECK(accepted); new CHECK_THROWS for center z=2000 |
| Geant4 detector clip (uncommitted, +20 lines) | [READ sim/src/DetectorConstruction.cc:198-216] | If `|c_i|+aabb_i > H - kCarveEpsMm`, intersects the solid with a block-sized `G4Box` inset by `kCarveEpsMm`; comment: "The scene generator lets growing cracks/delaminations run past a face" [READ sim/src/DetectorConstruction.cc:199] |
| Python geometry clip | [READ src/vega4d/scenes/geometry.py:133-145] | Defect masks are AND-ed with `inside`; points outside block are AIR (or `concrete` class) — implicit clipping, never a rejection |
| Python validator | [READ src/vega4d/scenes/model.py:253-264] | **No** position check of any kind: a defect may protrude or even lie wholly outside the block |
| Python generator can protrude | delamination: lateral center in [-100,100] + half L up to 420 -> 520 > 500 [READ configs/degradation.yaml:41] [READ configs/degradation.yaml:45] [READ src/vega4d/scenes/trajectories.py:308-316]; crack: center in [-250,250], L_max up to 400, depth_half up to 250, tilted/rotated [READ configs/degradation.yaml:52-58] [READ src/vega4d/scenes/trajectories.py:331-343] | Yes — these are the trajectories the committed C++ would have rejected |
| Python generator never fully-outside? | moisture box: `half_mm` = block half laterally and `center = sign*(H - d/2)`, `half = d/2` [READ src/vega4d/scenes/trajectories.py:349-356]; honeycomb: center [-250,250] + half <= 180 [READ configs/degradation.yaml:72-73] | Touching the face exactly (|c|+h == H) is accepted under both C++ rules (`> H+tol` false) |

**Current state of agreement:** with the working tree, Python and C++ both accept protruding defects and both clip (Python implicitly in `_paint`, C++ via `G4IntersectionSolid`). Neither Python layer rejects a defect that lies entirely outside the block; only C++ does [READ sim/src/SceneModel.cc:334-338] vs [READ src/vega4d/scenes/model.py:253-264]. [RAN] Running the committed-HEAD `vega4d::loadScene` over all 3,600 `data_full/scenes/*.json` rejects exactly **64** (32 on axis 0, 18 on axis 1, 14 on axis 2, all "bounding box extends outside the block"); the working-tree parser and the Python validator accept all 3,600 (commands and outputs in §0, "Scene validation by substitute"). The repo itself contains no "64" figure (grep `-i -E "\b64\b.*scene|scene.*\b64\b|sixty.four"` over docs/README/CONTRACTS/scripts/configs returned nothing). [UNKNOWN] Whether the Docker image used for AWS runs is built from the working tree or from committed HEAD — if HEAD, the cloud binary still carries the strict rule and will reject protruding scenes that the local test build accepts ([RAN] "NO vega4d image exists locally").

Tolerance detail: C++ accepts a protruding defect, but the detector only clips when `|c|+aabb > H - kCarveEpsMm` [READ sim/src/DetectorConstruction.cc:207], so a defect ending within `kCarveEpsMm` of a face is also clipped (face inset). `kCarveEpsMm = 0.02` mm [READ sim/include/DetectorConstruction.hh:51]. [UNKNOWN] Whether the resulting sub-mm material loss at the face is accounted for in the fastsim comparison.

### 3a.5 Tests: cross-validator coverage

| Question | Answer |
|---|---|
| Any Python test that runs the C++ parser or `vega4d_sim`? | **No.** grep `SceneModel|vega4d_sim|subprocess|test_cpp` in `tests/` hits only `tests/test_entrypoint_sh.py`, which installs a **fake** `vega4d_sim` shell stub [READ tests/test_entrypoint_sh.py:20-30] [READ tests/test_entrypoint_sh.py:47]. |
| Any test comparing Python and C++ validators on the same fixture? | **No.** The C++ test uses its own literal `kGoodScene` [READ sim/tests/test_scene_and_sampler.cc:63-88]; the Python test validates the CONTRACTS §3 example [READ tests/test_scenes_model_io.py:142-165]. The C++ test never loads a Python-written file or the CONTRACTS example. |
| Any test validating the 3,600 `data_full` scenes? | **No.** `tests/test_aws_submit.py` only loads `campaign_manifest.json` and asserts 3600 entries (skipped if absent) [READ tests/test_aws_submit.py:65-70]; `test_scenes_trajectories_cli.py` round-trips a tiny 2x3 generated campaign through `load_scene` [READ tests/test_scenes_trajectories_cli.py:179] [READ tests/test_scenes_trajectories_cli.py:195]. grep `data_full|3600|validate` in `tests/` finds nothing else scene-related. `scripts/validate_scenes.sh` does not exist ([RAN] "scripts/validate_scenes.sh does not exist"). |
| C++ negative cases covered | gap, rust<steel, short partition, unknown defect material [READ sim/tests/test_scene_and_sampler.cc:163-166], unknown shape, bad schema_version, protrusion accepted, entirely-outside rejected, malformed JSON, missing file [READ sim/tests/test_scene_and_sampler.cc:145-187]. **Not** covered: duplicate ids, bar footprint outside block, bar-bar overlap, missing `moisture_saturation`, unknown defect `type`. |
| Python negative cases covered | partition, radius ordering, enums, half<=0, bad kind, bad world material, moisture>1, missing meta.seed, incomplete defect, bad schema_version [READ tests/test_scenes_model_io.py:38-129]. |
| [RAN] results | "111 passed in 6.44s"; "ALL TESTS PASSED (184368 checks)". |

### 3a.6 CONTRACTS.md §3 promises vs code

| Promise | Location | Honoured? | Evidence |
|---|---|---|---|
| Scene "written by `vega4d.scenes`, read by BOTH the Geant4 app and the fast engine" | [READ CONTRACTS.md:29] | Yes | writer [READ src/vega4d/scenes/trajectories.py:481]; fastsim [READ src/vega4d/fastsim/engine.py:83-86]; G4 [READ sim/src/SceneModel.cc:243-249] |
| `segments` partition **[-500, 500]** | [READ CONTRACTS.md:56] | Python: literally 500 [READ src/vega4d/scenes/model.py:194-201]; C++: [-block_half, +block_half] [READ sim/src/SceneModel.cc:276-283] | Divergent for `block_half_mm != 500`, which schema permits (`exclusiveMinimum: 0` [READ schemas/scene.schema.json:73-76]) |
| `r_rust_mm >= r_steel_mm` | [READ CONTRACTS.md:56] | Yes (both) | see 3a.3 |
| shape/type/material enums | [READ CONTRACTS.md:57] | Yes (C++, Python, schema identical sets) | see 3a.3 |
| Priority STEEL > RUST > defects (later wins) > world | [READ CONTRACTS.md:58] | Yes in both | Python paints defects then rust then steel [READ src/vega4d/scenes/geometry.py:141-173]; C++ carves bars and later defects out of each defect solid [READ sim/src/DetectorConstruction.cc:140-196] |
| "Any change here requires bumping `schema_version`" | [READ CONTRACTS.md:3] | **Not honoured**: §4 GT rule rewritten (GT-v2, `git diff CONTRACTS.md`, [READ CONTRACTS.md:63]) and §3 defect semantics changed (protrusion now allowed/clipped) with `schema_version` still `0.1.0` [READ src/vega4d/__init__.py:8] [READ sim/include/Vega4DGeometry.hh:15] | all uncommitted |
| Protrusion / clipping semantics | [READ CONTRACTS.md:55-58] | **Not specified** in §3 rules; documented only in code comments [READ sim/src/SceneModel.cc:330-333] [READ sim/src/DetectorConstruction.cc:198-202] | contract gap |
| Bar footprint inside block / no bar overlap / defect must touch interior / `degradation_kind` enum / `moisture_saturation` required | — | **Not in CONTRACTS** at all; enforced inconsistently (3a.3) | contract gap |
| §11 "scene parsing must live in a Geant4-free TU testable with plain g++" | [READ CONTRACTS.md:120] | Yes | [READ sim/include/SceneModel.hh:3-6]; [RAN] test_cpp.sh passes |
| §3 example JSON validates | [READ CONTRACTS.md:31-53] | Python: yes [READ tests/test_scenes_model_io.py:142-162]; C++: [UNKNOWN] (never loaded by a C++ test; by inspection it has all C++-required keys) | — |

### 3a.7 Summary of findings (no fixes applied)

1. The protrusion fix (C++ validator relaxed + detector clip + test flip + header doc) is **uncommitted**; HEAD still rejects protruding defects, which the Python generator produces for delamination and crack trajectories. [READ sim/src/SceneModel.cc:334-338] vs `git diff` removed lines. [RAN] 64 of the 3,600 generated scenes fail the HEAD rule and pass the working-tree rule (§0).
2. Python has **no geometric placement validation** (protrusion, fully-outside, bar footprint, bar overlap); working-tree C++ has three of the four (fully-outside, bar footprint, bar overlap [READ sim/src/SceneModel.cc:301-338]) and explicitly allows protrusion; only committed HEAD rejected protrusion (`git diff` removed lines). Python has **meta validation** (degradation_kind enum, t_days/step_index >= 0, six required meta keys) that C++ lacks.
3. C++ **requires** `world.moisture_saturation`; schema and Python treat it as optional.
4. Partition bound: Python hard-codes 500, C++ uses `block_half_mm`.
5. The JSON-Schema file is documentation only at runtime: `jsonschema` is not installed and not a dependency, so `additionalProperties:false`, `pattern`, `minimum` are unenforced by any running validator unless duplicated in dataclasses.
6. No test exercises C++ on Python-written files, and nothing validates the 3,600 shipped scenes.
7. CONTRACTS.md's own "bump schema_version on change" rule was not followed for the GT-v2 and protrusion changes.

### 3B. Hits output, sidecar, and science sufficiency

### 3b.1 Hits CSV columns: C++ vs fastsim vs features vs contract

| column | C++ writes (HitRow.hh / RunAction.cc) | fastsim writes (transport.py) | features reads? | CONTRACTS.md §6 |
|---|---|---|---|---|
| event_id | `%lld` [READ sim/src/RunAction.cc:107] | int64 [READ src/vega4d/fastsim/transport.py:548-549] | yes: tracks.py:70-76, voxelize.py:91,103 | listed [READ CONTRACTS.md:81] |
| plane_id | `%d` | int64 | yes: tracks.py:71-76, voxelize.py:99 | listed |
| track_id | `%d` | int64 (primary=1, secondaries 2,3,… per event) [READ src/vega4d/fastsim/transport.py:525-538] | **no** | listed |
| parent_id | `%d` (G4 parent track id) [READ sim/src/PlaneSD.cc:43] | int64, always 1 for secondaries [READ src/vega4d/fastsim/secondaries.py:214] | **no** | listed |
| pdg | `%d` | int64; only {22, 11, −11} [READ src/vega4d/fastsim/secondaries.py:76] | yes: voxelize.py:106 (only 11/22/−11 counted) [READ src/vega4d/features/voxelize.py:52] | listed |
| is_primary | `%d`, 1 iff track_id==1 [READ sim/src/PlaneSD.cc:46] | int64 | yes: tracks.py:66, voxelize.py:91 | listed |
| x_mm,y_mm,z_mm | `%.4f` | `%.6g` [READ src/vega4d/fastsim/engine.py:34,158] | x,y yes (tracks.py:78-79, voxelize.py:112-113); **z no** | listed |
| px/py/pz_MeV | `%.7g` | `%.6g` | **no** | listed |
| ekin_MeV | `%.7g` | `%.6g` | yes: tracks.py:80 (ΔE = plane2 − plane3) [READ src/vega4d/features/tracks.py:114] | listed |
| edep_MeV | `%.7g` | `%.6g` | yes: tracks.py:81, voxelize.py:109 | listed |
| t_ns | `%.4f` | `%.6g` | yes: tracks.py:71 (dedupe order), voxelize.py:114 | listed |

- **Column-for-column identical (names and order):** C++ header string [READ sim/include/HitRow.hh:16-18] == `HIT_COLUMNS` [READ src/vega4d/fastsim/transport.py:70-86] == contract line [READ CONTRACTS.md:81]. fastsim enforces the order via `pd.concat(...)[HIT_COLUMNS]` [READ src/vega4d/fastsim/transport.py:545].
- **Not byte-identical formatting:** C++ uses `%.4f`/`%.7g`/`%.4f` [READ sim/src/RunAction.cc:105-110]; fastsim uses one `%.6g` for every float [READ src/vega4d/fastsim/engine.py:34,157-159]. docs/PIPELINE.md:40 calls the two engines "byte-compatible" [READ docs/PIPELINE.md:40], while the writers above show column-level identity with different float formats; both locations given.
- **dtype expectations:** features use plain `pd.read_csv` with no `dtype=` [READ src/vega4d/features/tracks.py:36-38]; integer columns are relied on only through equality/pivot (`is_primary == 1`, `plane_id == p`, `pdg == code`). No consumer validates the header or column count. [UNKNOWN] whether an extra/missing column from a future C++ change would be caught before featurize (no test pins `kHitsCsvHeader` against `HIT_COLUMNS`; see absent list).
- **Row semantics differ:** C++ merges repeated (track, plane) crossings into one row, accumulating edep [READ sim/src/PlaneSD.cc:31-37]; tracks.py nonetheless assumes "duplicate primary crossings … possible in Geant4 output" and dedupes on earliest t_ns [READ src/vega4d/features/tracks.py:11-13,71-72] (harmless, but the two statements disagree). C++ records every track species crossing a plane (any pdg) [READ sim/src/PlaneSD.cc:23-62]; fastsim secondaries only reach the three lower planes [READ src/vega4d/fastsim/secondaries.py:79-80,204].
- **edep is engine-defined:** C++ edep = total deposit in the plane volume [READ sim/src/PlaneSD.cc:29]; fastsim primary edep is a constant 0.02 MeV [READ src/vega4d/fastsim/transport.py:90,302] and secondary edep = 0.5·E_plane [READ src/vega4d/fastsim/secondaries.py:75,224]. Stream-1 ch.7 and Stream-2 ch.38 (edep ratio) [READ src/vega4d/features/voxelize.py:132-138] therefore have engine-dependent meaning. The C++ plane volumes are AIR, 800 mm half-width and 0.1 mm thick [READ sim/src/DetectorConstruction.cc:233-244] (see §2a.4), so C++ `edep_MeV` is the deposit in 0.1 mm of air.

### 3b.2 `.meta.json` sidecar: written vs required

| field | C++ RunAction.cc | fastsim engine.py | fetch_results.py requires | dataset.py reads | CONTRACTS.md |
|---|---|---|---|---|---|
| n_primaries | `run->GetNumberOfEvent()` [READ sim/src/RunAction.cc:126,140] | requested `int(n_muons)` [READ src/vega4d/fastsim/engine.py:167] | int > 0 [READ aws/fetch_results.py:94-96]; must equal task `nmuons` [READ aws/fetch_results.py:159] | no | yes [READ CONTRACTS.md:86] |
| seed | CLI seed (`S+w` per window in entrypoint pipeline mode [READ docker/entrypoint.sh:139]; `base_seed + task index` in Batch mode [READ aws/submit_campaign.py:190]) [READ sim/src/RunAction.cc:127] | **base seed** for every window (window enters RNG via `[seed, crc32(sid), w]`) [READ src/vega4d/fastsim/engine.py:141-142,168] | int [READ aws/fetch_results.py:97-99] | yes, stored per window in `seeds` attr [READ src/vega4d/features/dataset.py:271-272,296] | yes |
| engine | `"geant4"` [READ sim/src/RunAction.cc:128] | `"fastsim"` [READ src/vega4d/fastsim/engine.py:169] | ∈ {geant4, fastsim} [READ aws/fetch_results.py:46,100-102] | yes, last-wins into h5 attr [READ src/vega4d/features/dataset.py:273,295] | yes |
| generator | escaped string [READ sim/src/RunAction.cc:129] | string [READ src/vega4d/fastsim/engine.py:170] | non-empty str [READ aws/fetch_results.py:103-105] | no | yes |
| equivalent_livetime_days | N/(A·1 cm⁻²min⁻¹)/1440, A=(2·kSourceHalfMm/10)² [READ sim/src/RunAction.cc:83-86] | `flux.equivalent_livetime_days(n, area)` [READ src/vega4d/fastsim/engine.py:171-173; src/vega4d/physics/flux.py:174-186] | number ≥ 0 [READ aws/fetch_results.py:106-109] | no | yes |
| schema_version | `kSchemaVersion` [READ sim/src/RunAction.cc:131; sim/include/Vega4DGeometry.hh:15] | `SCHEMA_VERSION` [READ src/vega4d/__init__.py:8] | warn if ≠ "0.1.0" [READ aws/fetch_results.py:47,110-112] | no | yes |
| scene_id, window, stats | **not written** | extras [READ src/vega4d/fastsim/engine.py:174-178] | ignored | ignored | not in contract |

- dataset.py treats the sidecar as optional: missing/unparseable → `{}` and `seed=None`, `engine="unknown"` [READ src/vega4d/features/dataset.py:220-230,263,271-273]. Only fetch_results.py enforces it, and only for the AWS path.
- entrypoint uses the sidecar as the completion marker ("written last by the engine") [READ docker/entrypoint.sh:104-107]; C++ indeed closes the gz before `writeMeta` [READ sim/src/RunAction.cc:136-141].
- Livetime acceptance: PIPELINE.md describes an `f_acc ≤ 1` factor whose value "lives in flux.py" [READ docs/PIPELINE.md:78-80]; flux.py says the cuts are *not* deducted [READ src/vega4d/physics/flux.py:179-181]; RunAction.cc says the residual is "absorbed into the 1 cm⁻²min⁻¹ constant" [READ sim/src/RunAction.cc:79-82]. Both engines agree numerically by construction; the doc wording implies a correction that does not exist.

### 3b.3 File naming

| producer / consumer | template | scene_id source | file:line |
|---|---|---|---|
| C++ `vega4d_sim` | `--out` path verbatim; meta = strip `.csv.gz` + `.meta.json` (else append) | n/a (caller decides) | [READ sim/main.cc:79-81; sim/src/RunAction.cc:61-69] |
| entrypoint `pipeline`/`single`/`batch` | `hits_${scene_id}_w%03d.csv.gz`, `.meta.json` | basename of scene file minus `.json`, or task `scene_id` from tasks JSON | [READ docker/entrypoint.sh:91-92,104,135-136,158-159,173-174,197-203] |
| fastsim | `hits_{scene_id}_w{window:03d}.csv.gz` / `.meta.json` | JSON `meta.scene_id`, fallback file stem when a path is passed; when a scene object is passed without a scene_id the fallback is the literal `"scene"` [READ src/vega4d/fastsim/engine.py:126-131] | [READ src/vega4d/fastsim/engine.py:37-50,156,180] |
| featurize discovery | glob `hits_{sid}_w*.csv*` + regex `^hits_(.+)_w(\d{3})\.csv(\.gz)?$` | manifest > scene JSON meta > filename parse | [READ src/vega4d/features/dataset.py:36,139,188-192] |
| fetch_results | regex `^hits_(.+)_w(\d{3})\.csv\.gz$`; completeness stem `hits_{scene_id}_w{window:03d}` | task manifest | [READ aws/fetch_results.py:45,155] |
| contract / docs | `hits_{scene_id}_w{window:03d}.csv.gz` | — | [READ CONTRACTS.md:78,86; docs/PIPELINE.md:26-27,50-51] |

- Templates agree. Two latent mismatches: (a) entrypoint derives scene_id from the **filename**, fastsim from **meta.scene_id**; they coincide only if scenes are saved as `{scene_id}.json` (PIPELINE.md:47 and submit_campaign.py:146 assume so [READ docs/PIPELINE.md:47; aws/submit_campaign.py:146]). genscenes enforces this: the scene writer saves each scene as `out / f"{scene.meta.scene_id}.json"` via `save_scene` [READ src/vega4d/scenes/trajectories.py:478-481], so mismatch (a) is reachable only through hand-renamed files. (b) `\d{3}` in both regexes means window ≥ 1000 is silently unmatched; the configured campaigns use 4 or 2 windows per step [READ configs/campaign_full.yaml:2; configs/campaign_demo.yaml:11], so this is latent only.
- Per-window seed semantics differ across engines (Geant4: the CLI seed, which is `S+w` per window in entrypoint pipeline mode and `base_seed + task index` in Batch mode; fastsim: one base seed, window mixed into the RNG key) — featurize stores whatever it finds [READ src/vega4d/features/dataset.py:272]. Not a bug, but the h5 `seeds` attribute is not comparable between engines.

### 3b.4 Science sufficiency

[UNKNOWN] "WP1.4" / "WP1.5" are not defined anywhere in the repo (grep for `WP`, "work package", "secondary yield", "absorption", "closure" in docs/, README.md, CONTRACTS.md, configs/ found the theory/MC closure in docs/THEORY.md:25,66, the three-way closure gate in docs/CAMPAIGN_RUNBOOK.md:72-78, and generic "closure tests" mentions in docs/PIPELINE.md:95 and README.md:13, none of which defines a work package; RESEARCH_PLAN has phases 1-6 only [READ docs/RESEARCH_PLAN.md:76-85]). The rows below use the brief's definitions.

**WP1.4 — per-material secondary yields (needs: PDG, parent/creator, KE, creation material/volume)**

| need | Geant4 record | fastsim record | verdict |
|---|---|---|---|
| particle PDG | yes, at plane crossing [READ sim/src/PlaneSD.cc:44] | only γ/e⁻/e⁺ [READ src/vega4d/fastsim/secondaries.py:24,76] | partial |
| parent id | G4 `GetParentID()` [READ sim/src/PlaneSD.cc:43] | always 1 [READ src/vega4d/fastsim/secondaries.py:214] | present but unused downstream |
| creator process | **absent**: grep `CreatorProcess|SteppingAction|TrackingAction|StackingAction` in sim/ → none; only Primary/Run/Event actions are registered [READ sim/src/ActionInitialization.cc:22-27] | absent | **missing** |
| kinetic energy | at plane entry only [READ sim/src/PlaneSD.cc:56] | at plane after effective loss [READ src/vega4d/fastsim/secondaries.py:190,223] | KE at creation **missing** |
| creation material / volume | **absent**: grep `GetMaterial|GetLogicalVolume` in sim/ → none; the SD sees only plane copy numbers [READ sim/src/PlaneSD.cc:26-28] | absent (created in non-air substeps, never written) [READ src/vega4d/fastsim/transport.py:462-465] | **missing** |
| population | only secondaries that reach planes 0-5 inside ±800 mm [READ CONTRACTS.md:78; sim/src/PlaneSD.cc:23] | only lower planes, after a survival Bernoulli [READ src/vega4d/fastsim/secondaries.py:35-37,189-191] | survivor-biased; absorbed secondaries invisible |

Conclusion: the §6 record supports plane-level species counts (what voxelize.py builds [READ src/vega4d/features/voxelize.py:98-127]) but **not** a per-material creation yield; that would need a stepping/tracking action and new columns or a second file, i.e. a schema bump (CONTRACTS.md:3). CONTRACTS.md promises nothing beyond §6 columns; docs/PIPELINE.md promises only "per-plane crossings" [READ docs/PIPELINE.md:26]. fastsim secondaries are explicitly declared unfit for physics conclusions [READ src/vega4d/fastsim/secondaries.py:3-9].

**WP1.5 — absorption closure (needs: stopped primaries recorded, generated count recorded)**

| need | Geant4 | fastsim | verdict |
|---|---|---|---|
| number of generated primaries | `n_primaries = GetNumberOfEvent()` in meta [READ sim/src/RunAction.cc:126,140] | `n_primaries = n_muons` [READ src/vega4d/fastsim/engine.py:167] | yes (contract §5 [READ CONTRACTS.md:74]) |
| per-event stop record (position/energy) | **none**; events with zero plane rows are skipped entirely [READ sim/src/EventAction.cc:32-36] | none in CSV | **missing** |
| stopped-primary count in meta | **none** (six fields only) [READ sim/src/RunAction.cc:125-132] | `stats.n_absorbed = n − n_exited_block_bottom`, where "absorbed" also includes tracks killed for turning near-horizontal (`u_z > −0.05`) [READ src/vega4d/fastsim/transport.py:489-493,554-557]; extra, non-contract [READ src/vega4d/fastsim/engine.py:174-178] | fastsim-only, and not pure absorption |
| inferable from hits? | partially: event has upper-plane primary rows but no lower-plane rows. Confounded with geometric escape (source half-extent 1200 mm > plane half-extent 800 mm [READ CONTRACTS.md:9-10]) and side exit; no exit record to separate them | same confound | **inference only**, not a closure |
| what featurize keeps | drops such events; counts them as `n_dropped_missing_planes` [READ src/vega4d/features/tracks.py:83-85] | same | QC count exists but is the confounded quantity |

Conclusion: the generated-primary count is recorded in both engines, but stopped primaries are **not** recorded as such anywhere in the Geant4 output; fastsim's `n_absorbed` is informal and mixes two kill reasons. An absorption closure would need either a per-event summary row (e.g. exit/stop flag, stop z, material) or counts in meta, which again is a schema change. No test cross-checks the two engines' meta semantics ([READ tests/test_fastsim.py:73,187,197] pin only fastsim `stats` values — `n_absorbed` and `n_hits_primary` — from the transport dict, not the sidecar).

### 3b.5 Findings list (no fixes applied)

1. Column schema is consistent across C++/fastsim/contract; numeric formatting is not, which disagrees with the "byte-compatible" wording at docs/PIPELINE.md:40 (both locations given; no winner picked).
2. `features/` ignores track_id, parent_id, z_mm, px/py/pz entirely; Stream-2 species channels silently drop any pdg ∉ {11, 22, −11} from the per-species counts (they still enter totals/σ) [READ src/vega4d/features/voxelize.py:105-108,115].
3. Meta `seed` means different things per engine (per-window vs base seed).
4. Sidecar is mandatory only on the AWS fetch path; featurize tolerates its absence.
5. No creator-process / creation-material information and no stop record exist in either engine's output; WP1.4-style per-material yields and WP1.5-style absorption closure are not computable from §6 files as written.
6. scene_id provenance differs (filename vs meta.scene_id) between entrypoint and fastsim; safe only under the `{scene_id}.json` naming convention, which genscenes enforces [READ src/vega4d/scenes/trajectories.py:478-481].
7. [RAN] "pytest -q … 111 passed" and [RAN] "ALL TESTS PASSED (184368 checks)" cover each engine separately; no test compares C++ `kHitsCsvHeader` to Python `HIT_COLUMNS`.

### 3C. Manifest, task indexing, S3 layout, completeness

### 3c.1 Manifest: layout, flattening, path resolution

| Aspect | Finding |
|---|---|
| Real manifest layout | `{schema_version, campaign{name,seed,...}, subsample, trajectories[], config_snapshot}`; each trajectory `{trajectory_id, degradation_kind, seed, scenes[]}`; each scene `{scene_id, scene_file, gt_file, t_days, step_index}` with `scene_file` a bare basename, e.g. `traj_0001_t00.json` [READ data_full/scenes/campaign_manifest.json:19-27]. 300 trajectories / 3600 scenes; kinds cycle corrosion, delamination, crack, moisture, honeycomb_static, healthy (verified by parsing the file read-only; counts match [READ tests/test_aws_submit.py:70]). |
| Flattening | `entries = [s for t in trajs for s in (t.get("scenes") or [])]` — trajectory-major, scene order as written [READ aws/submit_campaign.py:116]. |
| `--limit-trajectories N` | `trajs[:N]` (first N trajectories), rejects N<1 [READ aws/submit_campaign.py:112-115]; rejected on any non-`trajectories` layout [READ aws/submit_campaign.py:118-120]. Because kinds cycle in the manifest, `--limit-trajectories 4` (runbook pilot, [READ docs/CAMPAIGN_RUNBOOK.md:82-85]) covers only corrosion/delamination/crack/moisture, never honeycomb_static/healthy [READ data_full/scenes/campaign_manifest.json:22] (inference from the kind order seen in the first 12 trajectories). |
| Tolerated alternative layouts | top-level list; dict with `scenes`/`entries`/`manifest`/`items` list; entry = dict with `scene_id` or `id` plus path under `scene_file`/`scene`/`scene_path`/`path`/`scene_json`/`file`, or a bare path string; missing path defaults to `{scene_id}.json` [READ aws/submit_campaign.py:106-146]. |
| `scene_file` resolution | relative path: `manifest.parent / p` if it exists, else `Path.cwd() / p`; non-existence is fatal unless `--dry-run` (warning only) [READ aws/submit_campaign.py:152-161]. Duplicate `scene_id` is fatal [READ aws/submit_campaign.py:162-163]. |
| Scene file name on S3 | key is `{scenes_prefix}/{campaign}/{scene_id}.json` regardless of the local filename [READ aws/submit_campaign.py:293]. |

### 3c.2 Task indexing and seeds

| Item | Code |
|---|---|
| Ordering | scene-major: outer loop over scenes, inner `for w in range(windows)`; `idx` increments per (scene, window) — so `index = scene_pos*windows + w` [READ aws/submit_campaign.py:182-193]. |
| Seed | `seed = int(base_seed) + idx` [READ aws/submit_campaign.py:190]; `base_seed` = `--seed` else `campaign.base_seed` (default 1) [READ aws/submit_campaign.py:85, 377]; config value 20260907 [READ aws/aws_config.yaml:40]. |
| Task dict | `{index, scene_id, scene_s3, out_s3, window, seed, nmuons}` [READ aws/submit_campaign.py:184-192]. |
| Tasks manifest content | `{schema_version "0.1.0", campaign, created_utc, n_tasks, tasks}` [READ aws/submit_campaign.py:198-204]. **No** windows/base_seed/image/config snapshot stored. |
| Hashing | `sha256(manifest_bytes)[:12]` [READ aws/submit_campaign.py:388]; because `created_utc` is inside the hashed bytes [READ aws/submit_campaign.py:201], two submissions of identical tasks get different `tasks-<sha12>.json` keys (one per second). |
| Chunking | `ARRAY_MAX = 10_000` [READ aws/submit_campaign.py:48]; one `submit_job` per chunk with `VEGA4D_TASKS_S3` + `VEGA4D_TASK_OFFSET=offset`; name `{job}-cNN` when >1 chunk; size>=2 → `arrayProperties.size`, else plain job with `VEGA4D_TASK_INDEX=0` [READ aws/submit_campaign.py:268-287]. [RAN] "split into 2 submit_job payloads with arrayProperties.size 10000 and 4400". |
| Child lookup | `index = ${AWS_BATCH_JOB_ARRAY_INDEX:-${VEGA4D_TASK_INDEX:-0}} + ${VEGA4D_TASK_OFFSET:-0}`, fetch manifest via s3util, Python picks `tasks[index]` (range-checked), emits tab-joined scene_id/scene_s3/out_s3/window/seed/nmuons [READ docker/entrypoint.sh:182-201], then `run_s3_task` [READ docker/entrypoint.sh:203]. The child trusts `tasks[i]` positionally; it never checks `tasks[i]["index"] == i`. |
| Geant4 seed use | `--seed` required; `G4Random::setTheSeed(seed)` and `BeamOn(nmuons)` [READ sim/main.cc:110-116, 164, 193]; meta `seed` = that per-task seed, `n_primaries` = `run->GetNumberOfEvent()` (events actually processed) [READ sim/src/RunAction.cc:126-127, 140]. |

**Resubmission path.** No `--resubmit-tasks`, `--tasks`, or missing-tasks input exists in `submit_campaign.py` (argparse options are only manifest/config/image/campaign/windows/muons/seed/limit-trajectories/job-name/no-sync/no-register/dry-run) [READ aws/submit_campaign.py:345-370]; `fetch_results.py` only *writes* `missing_tasks.json` "so they can be re-submitted" [READ aws/fetch_results.py:150-151, 164-165]. [RAN] Repo-wide grep for `resubmit|re-submit|missing_tasks` finds only fetch_results.py, its test, and the runbook. To reproduce a seed a resubmission would need, per task, the exact `seed` and `nmuons`; `missing_tasks.json` carries the full original task dicts (incl. `seed`, `scene_s3`, `out_s3`) [READ aws/fetch_results.py:164-165], so the data is sufficient, but the only consumers are (a) `aws batch submit-job --parameters` by hand via the `single` command [READ aws/README.md:119-122], or (b) re-running `submit_campaign.py`, which would rebuild *all* tasks from the scene manifest and re-derive seeds from `base_seed + idx` (identical only if the same manifest, `--windows`, and `--seed` are used, and it would re-run every task, not just the missing ones).

### 3c.3 S3 key layout

| Object | Producer | Key template | Consumer expectation |
|---|---|---|---|
| Scene JSON | submit | `s3://{bucket}/{scenes_prefix}/{campaign}/{scene_id}.json` [READ aws/submit_campaign.py:187, 293] | entrypoint `s3util get` of `scene_s3` [READ docker/entrypoint.sh:165] |
| Tasks manifest | submit | `s3://{bucket}/{campaigns_prefix}/{campaign}/tasks-{sha12}.json` [READ aws/submit_campaign.py:389-391] | fetch auto-discovers newest `LastModified` under `{campaigns_prefix}/{campaign}/tasks-` [READ aws/fetch_results.py:136-143]; entrypoint reads `VEGA4D_TASKS_S3` [READ docker/entrypoint.sh:180, 185] |
| Hits | entrypoint | `{out_s3}/hits_{scene_id}_w{www}.csv.gz` with `out_s3 = s3://{bucket}/{results_prefix}/{campaign}` [READ docker/entrypoint.sh:170-173; aws/submit_campaign.py:188] | fetch lists `{results_prefix}/{campaign}/`, flattens to basename [READ aws/fetch_results.py:58-61, 74]; regex `^hits_(.+)_w(\d{3})\.csv\.gz$` [READ aws/fetch_results.py:45] |
| Meta | entrypoint | `{out_s3}/hits_{scene_id}_w{www}.meta.json` [READ docker/entrypoint.sh:174] | sidecar `{stem}.meta.json` [READ aws/fetch_results.py:204] |

Layouts match; `s3util` is a thin boto3 get/put with URI validation only [READ docker/s3util.py:18-22, 46-51]. Defaults `scenes`/`results`/`campaigns` [READ aws/submit_campaign.py:79-81] equal those in `aws/aws_config.yaml` [READ aws/aws_config.yaml:14-16].

### 3c.4 fetch_results.py completeness and exit sites

What counts as a problem (all append to `problems`):

| Condition | Line |
|---|---|
| hits file not gzip / truncated on 64-byte read | [READ aws/fetch_results.py:193-202] |
| hits without `.meta.json` sidecar | [READ aws/fetch_results.py:204-207] |
| meta unreadable, or `n_primaries` not int>0, `seed` not int, `engine` not in {geant4,fastsim}, `generator` empty, `equivalent_livetime_days` invalid | [READ aws/fetch_results.py:87-109] |
| orphan sidecar | [READ aws/fetch_results.py:215-217] |
| **missing**: task has no valid meta in `metas_ok` or no `{stem}.csv.gz` | [READ aws/fetch_results.py:155-158] |
| **short**: `meta["n_primaries"] != int(task["nmuons"])` ("requested" comes from the tasks manifest, not from meta) | [READ aws/fetch_results.py:159-161] |
| summary line `"{n} of {N} expected ... missing/short"` + write `<dest>/missing_tasks.json` = `{n_missing, tasks:[task dicts]}` | [READ aws/fetch_results.py:162-165] |

Not checked: meta `seed` vs task `seed`; `engine` vs expected engine; scene_id of the hits regex is `.+` (greedy) but stems are matched by exact string, so no ambiguity. `schema_version != "0.1.0"` is a warning only [READ aws/fetch_results.py:110-112].

Exit sites, line by line:

| Site | Code | Line |
|---|---|---|
| `verify()` with any `problems` | `return 2` | [READ aws/fetch_results.py:239-245] |
| `verify()` clean | `return 0` | [READ aws/fetch_results.py:246-247] |
| `main()` returns `verify(...)` → `sys.exit(main())` | 0 or 2 | [READ aws/fetch_results.py:290, 294] |
| `--tasks` file lacks `tasks` list | `SystemExit(str)` → 1 | [READ aws/fetch_results.py:127-128] |
| `--no-download` dest missing | `SystemExit(str)` → 1 | [READ aws/fetch_results.py:270-271] |
| config missing `region`/`s3` | `SystemExit(str)` → 1 | [READ aws/fetch_results.py:276-278] |
| no campaign and no `--prefix` | `SystemExit(str)` → 1 | [READ aws/fetch_results.py:280-281] |
| pyyaml missing | `SystemExit(str)` → 1 | [READ aws/fetch_results.py:40-43] |

No code path exits 3. Docstring says "0 = all good, 2 = integrity/completeness problems" [READ aws/fetch_results.py:22]; runbook and aws/README both say exit 2 [READ docs/CAMPAIGN_RUNBOOK.md:118; aws/README.md:136]. The brief's "exit 3" is not supported by any source in the repo. Caveats: with `--no-download` and no `--tasks`, completeness is silently skipped (no warning, unlike the download branch) [READ aws/fetch_results.py:269-273 vs 288]; with download, the *newest* tasks manifest wins, so after a re-submission with different `--windows`/`--muons` under the same campaign name, stale results from the earlier run are judged against the new manifest [READ aws/fetch_results.py:139-143]. Runbook pilot acceptance criterion 1 ("exits 0 ... no missing_tasks.json written") [READ docs/CAMPAIGN_RUNBOOK.md:93-95] relies on auto-discovery of the tasks manifest and does not pass `--tasks`.

### 3c.5 Fast-engine parity

| Aspect | Batch path | `vega4d-simulate` (fastsim) |
|---|---|---|
| Input | `campaign_manifest.json` via `--manifest` [READ aws/submit_campaign.py:345] | `--scenes` file or dir (globs `*.json`, filters by `world`+`meta` keys); no `--manifest`, `--jobs`, or task-index flag [READ src/vega4d/fastsim/cli.py:33-48, 98-102]; the full argparse block defines only `--engine/--scenes/--out/--windows/--muons/--seed/--config/--generator/--step-mm/--no-secondaries` [READ src/vega4d/fastsim/cli.py:31-47] |
| Config keys | `aws_config.yaml` `campaign.windows / muons_per_window / base_seed` [READ aws/submit_campaign.py:83-85] | campaign YAML `windows.per_step / windows.muons_per_window / campaign.seed` [READ src/vega4d/fastsim/cli.py:88-90] |
| Per-window RNG | per-task `seed = base_seed + idx` fed to `G4Random::setTheSeed` [READ aws/submit_campaign.py:190; sim/main.cc:164] | `default_rng([seed, crc32(scene_id), w])` with one base seed for all scenes [READ src/vega4d/fastsim/engine.py:139-141] |
| meta `seed` | per-task seed [READ sim/src/RunAction.cc:127] | base seed (same value in every window/scene) [READ src/vega4d/fastsim/engine.py:167] |
| meta `n_primaries` | events actually run [READ sim/src/RunAction.cc:140] | requested `n_muons` [READ src/vega4d/fastsim/engine.py:166] |

Conclusion: no parity. The fast engine cannot reproduce the Batch `(scene, window, seed)` triple: even invoking it per task with `--seed base_seed+idx --windows 1` would use rng `[seed, crc32, 0]` and name the file `w000`. [RAN] Repo-wide grep for `--manifest|--jobs|--task|ARRAY_INDEX` under `src/vega4d` hits only the `campaign_manifest.json` writer and readers (`scenes/cli.py:12,121`, `features/cli.py:6`, `features/dataset.py:12,155,163`); nothing under `fastsim/`.

### 3c.6 Test coverage of these behaviours

| Behaviour | Test | Line |
|---|---|---|
| Nested trajectories layout flattens; path resolves to manifest dir | `test_load_manifest_reads_genscenes_layout` | [READ tests/test_aws_submit.py:51-56] |
| `--limit-trajectories 1` keeps first trajectory | `test_limit_trajectories_slices_pilot` | [READ tests/test_aws_submit.py:59-62] |
| Full 3600-scene manifest loads (skipped if absent) | `test_full_campaign_manifest_loads` | [READ tests/test_aws_submit.py:65-70] |
| 14,400 tasks, unique seeds, chunks [10000, 4400], offsets ["0","10000"], command `["batch"]` | `test_tasks_seeds_unique_and_array_chunking` | [READ tests/test_aws_submit.py:73-84] |
| Dry-run array size on demo manifest | `test_dry_run_on_genscenes_manifest` | [READ tests/test_aws_submit.py:97-104] |
| Child picks `tasks[ARRAY_INDEX+OFFSET]` (1+1 → task 2, seed 1002, `w002`) | `test_batch_mode_selects_task_by_array_index_plus_offset` | [READ tests/test_entrypoint_sh.py:74-86] |
| Missing + short windows → exit 2, `missing_tasks.json` lists windows [1,2]; complete subset → 0 | `test_completeness_reports_missing_and_short_tasks` | [READ tests/test_aws_fetch.py:28-37] |

Not asserted anywhere: scene-major ordering of `index` (only seed uniqueness), the tasks-manifest hash/key template, the CWD fallback for `scene_file`, the alternative manifest layouts, `latest_tasks_s3` newest-wins selection, `download()` flattening, the `SystemExit` paths of fetch_results, and any resubmission flow. [RAN] "pytest -q ... 111 passed in 6.44s".

### 3c.7 Disagreements and unknowns

- Seed semantics: `docs/PIPELINE.md` says window seed is `base_seed + window` (or the AWS task seed) [READ docs/PIPELINE.md:55-58]; entrypoint `pipeline` mode does `seed + w` [READ docker/entrypoint.sh:139]; fastsim uses `rng([seed, crc32(scene_id), w])` [READ src/vega4d/fastsim/engine.py:141]; Batch uses `base_seed + scene_pos*windows + w` [READ aws/submit_campaign.py:190]. Three different derivations under one documented sentence.
- Retry count: `aws/README.md` cost assumption 3 says `retries: 2` [READ aws/README.md:165]; `aws/aws_config.yaml` sets `retries: 3` [READ aws/aws_config.yaml:28]; [RAN] "retryStrategy attempts 3".
- Campaign seeds differ by design but share the name `vega4d_full_v1`: scene-generation seed 42600907 [READ configs/campaign_full.yaml:8-9; data_full/scenes/campaign_manifest.json:4-5] vs simulation `base_seed` 20260907 [READ aws/aws_config.yaml:37-40]; neither file references the other.
- [UNKNOWN] Whether a partial re-run of `missing_tasks.json` is intended to go through `single`-mode `submit-job --parameters` by hand or a yet-unwritten submitter flag — nothing in the repo consumes that file.
- [UNKNOWN] Whether Geant4 `n_primaries` (`GetNumberOfEvent`) can legitimately be < `nmuons` on a clean exit (e.g. aborted run), which fetch would classify as "short"; requires an engine run.
- [UNKNOWN] Whether `AWS_BATCH_JOB_ARRAY_INDEX` is unset on the *parent* array job's own container or on a plain (size-1) job — the fallback to `VEGA4D_TASK_INDEX=0` only matters there; only a live Batch submission would show it.


---

## 4. Region pinning and move checklist (Task 4)

### 4.1 Where a region appears or is consumed

| file:line | value / mechanism | role | tag |
|---|---|---|---|
| aws/aws_config.yaml:10 | `region: us-east-1` | Declared single source of truth; comment at :7-9 says every script reads it from here | [READ aws/aws_config.yaml:7-10] |
| aws/aws_config.yaml:13 | `bucket: vega4d-campaigns` "must already exist and be in `region`" | S3 bucket (region-bound, globally unique name); no region string, trust comment | [READ aws/aws_config.yaml:13] |
| aws/aws_config.yaml:21 | `123456789012.dkr.ecr.us-east-1.amazonaws.com/vega4d:latest` | ECR URI with region embedded a SECOND time (redundant with :10; nothing cross-checks them) | [READ aws/aws_config.yaml:21] |
| aws/aws_config.yaml:33 | `arn:aws:iam::123456789012:role/...` | IAM role ARN: region-less, partition `aws` hardcoded | [READ aws/aws_config.yaml:33] |
| scripts/aws_bootstrap.sh:17-18 | `CFG_REGION` from YAML; `REGION="${1:-${CFG_REGION:-$(aws configure get region)}}"` | Precedence: argument > YAML > CLI default | [READ scripts/aws_bootstrap.sh:17-18] |
| scripts/aws_bootstrap.sh:21-24 | exit 1 if no region; exit 1 if argument != YAML region | REFUSES on arg/YAML mismatch; does NOT compare to CLI default | [READ scripts/aws_bootstrap.sh:21-24] |
| scripts/aws_bootstrap.sh:27,35 | `${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com` | ECR hostname built from REGION; `.amazonaws.com` suffix hardcoded (not `.amazonaws.com.cn`) | [READ scripts/aws_bootstrap.sh:27-35] |
| scripts/aws_bootstrap.sh:30-32,61 | `--region "$REGION"` on ecr describe/create/describe-images | ECR repo is created per region if missing | [READ scripts/aws_bootstrap.sh:30-32] |
| scripts/aws_bootstrap.sh:26 | `aws sts get-caller-identity` (no --region) | Uses CLI default region/endpoint; account is global so harmless | [READ scripts/aws_bootstrap.sh:26] |
| scripts/aws_batch_setup.sh:37-42 | `CFG_REGION`, `CLI_REGION`, `REGION="${1:-${CFG_REGION:-$CLI_REGION}}"` | Same precedence as bootstrap | [READ scripts/aws_batch_setup.sh:37-42] |
| scripts/aws_batch_setup.sh:44-48 | exit 1 if empty; exit 1 if argument != YAML ("no split-brain") | REFUSES on arg/YAML mismatch | [READ scripts/aws_batch_setup.sh:44-48] |
| scripts/aws_batch_setup.sh:49-50 | NOTE only when CLI default != REGION; claims "every call below passes --region" | Warns, does not refuse | [READ scripts/aws_batch_setup.sh:49-50] |
| scripts/aws_batch_setup.sh:73,79 | `service-quotas ... --region $REGION --quota-code L-34B43A08` | Spot vCPU quota read/request in target region | [READ scripts/aws_batch_setup.sh:72-79] |
| scripts/aws_batch_setup.sh:83 | `aws s3api head-bucket --bucket "$BUCKET"` (NO --region) | Existence check uses CLI default region/endpoint; contradicts :50 | [READ scripts/aws_batch_setup.sh:83] |
| scripts/aws_batch_setup.sh:86-90 | `if REGION = us-east-1` -> create-bucket without LocationConstraint, else with | Correct us-east-1 special case (region-aware, not a pin) | [READ scripts/aws_batch_setup.sh:86-90] |
| scripts/aws_batch_setup.sh:95-131 | IAM create-role/attach/put-role-policy (no --region) | IAM is global; `arn:aws:iam::aws:policy/...` partition hardcoded at :100,110,131 | [READ scripts/aws_batch_setup.sh:95-131] |
| scripts/aws_batch_setup.sh:113-120 | substitutes `__REGION__` into iam_policy_min.json, then keeps ONLY `S3*` statements (:119) | Region substitution is effectively discarded for the job role (S3 ARNs are region-less) | [READ scripts/aws_batch_setup.sh:113-120] |
| scripts/aws_batch_setup.sh:135-141 | `ec2 describe-subnets --region $REGION --filters default-for-az=true`; `describe-security-groups ... group-name=default`, `SecurityGroups[0]`; exit if none | Assumes a DEFAULT VPC exists in REGION; takes the first SG named `default` | [READ scripts/aws_batch_setup.sh:135-141] |
| scripts/aws_batch_setup.sh:150-160 | CE JSON: SPOT, SPOT_CAPACITY_OPTIMIZED, instanceTypes c7g/m7g/c6g/m6g; no imageId / ec2Configuration / launchTemplate | AMI left to Batch default; Graviton families assumed available in REGION | [READ scripts/aws_batch_setup.sh:150-160] |
| scripts/aws_batch_setup.sh:145-184 | `--region "$REGION"` on every batch describe/create call | CE + queue created in REGION | [READ scripts/aws_batch_setup.sh:145-184] |
| aws/iam_policy_min.json:8,19 | `arn:aws:s3:::__BUCKET__[/*]` | S3 ARNs: no region; partition hardcoded | [READ aws/iam_policy_min.json:8-19] |
| aws/iam_policy_min.json:59,65,71 | `arn:aws:ecr:__REGION__:__ACCOUNT__:repository/vega4d`, `arn:aws:logs:__REGION__:...` | `__REGION__` template (ECR pull + logs); partition `aws` hardcoded | [READ aws/iam_policy_min.json:59-71] |
| aws/iam_policy_min.json:43 | `arn:aws:iam::__ACCOUNT__:role/vega4d-batch-job-role` | region-less | [READ aws/iam_policy_min.json:43] |
| aws/submit_campaign.py:70 | `region` is a required config key | fails fast if absent | [READ aws/submit_campaign.py:70-72] |
| aws/submit_campaign.py:221-222 | job definition env `AWS_DEFAULT_REGION` + `AWS_REGION` = `cfg["region"]` | How the CONTAINER learns its region | [READ aws/submit_campaign.py:220-223] |
| aws/submit_campaign.py:430 | `boto3.session.Session(region_name=cfg["region"])` for s3 + batch | Submitter pins boto3 to YAML region | [READ aws/submit_campaign.py:429-432] |
| aws/submit_campaign.py:324-339 | preflight: account in image/role ARN; queue ENABLED/VALID in cfg region ("created in another region?"); `head_bucket` | Catches Batch split-brain; does NOT check bucket location vs region | [READ aws/submit_campaign.py:317-339] |
| aws/submit_campaign.py:403-422 | dry-run returns before placeholder check (:424) | [RAN] "DRY RUN: no AWS calls were made."; "the dry-run branch returns BEFORE the placeholder-account check" | [READ aws/submit_campaign.py:403-427] |
| aws/submit_campaign.py:463-465 | monitor hint `aws batch list-jobs ...` without --region | relies on CLI default region | [READ aws/submit_campaign.py:463-465] |
| aws/fetch_results.py:62,137 | `boto3.session.Session(region_name=cfg["region"])` | Fetcher pins to YAML region | [READ aws/fetch_results.py:62] |
| aws/fetch_results.py:122 | `region_name=(cfg or {}).get("region")` | With `--no-download --tasks s3://...` cfg is None -> region from env/CLI default | [READ aws/fetch_results.py:116-123] |
| aws/fetch_results.py:276 | `region` required when downloading | | [READ aws/fetch_results.py:275-278] |
| docker/s3util.py:46 | `boto3.client("s3")` (no region_name) | Container S3 client: default chain -> env from job definition (submit:221-222) | [READ docker/s3util.py:46] |
| docker/entrypoint.sh (whole) | no `region`/`AWS_REGION` reference; only `AWS_BATCH_JOB_ARRAY_INDEX`, `VEGA4D_*` (:180-182) | entrypoint is region-agnostic | [READ docker/entrypoint.sh:179-205] |
| docker/Dockerfile (whole) | base `ubuntu:22.04` from Docker Hub (:25,94,125), installs boto3 (:157); no region, no ECR | image is region-agnostic | [READ docker/Dockerfile:125-157] |
| scripts/estimate_campaign.py:38-39 | `--spot-usd-vcpuh` default 0.015 "(Graviton spot ~0.010-0.020)" | Spot price assumption; region not stated | [READ scripts/estimate_campaign.py:38-39] |
| aws/README.md:23 | "S3 bucket ... same region as the Batch queue" | doc rule | [READ aws/README.md:23] |
| aws/README.md:48 | `sed ... -e "s/__REGION__/us-east-1/g"` | hardcoded us-east-1 in manual IAM example | [READ aws/README.md:48] |
| aws/README.md:66-77 | manual CE example: `SPOT_PRICE_CAPACITY_OPTIMIZED`, name `vega4d-spot-ce`, `--service-role ...`, `subnet-XXXX` | no --region (CLI default) | [READ aws/README.md:66-77] |
| aws/README.md:87 | "Edit aws_config.yaml: region, ..." | | [READ aws/README.md:87] |
| aws/README.md:142-145, 169 | $6.7/M-muon anchor; "$0 if you featurize in-region" | cost anchor, region unspecified | [READ aws/README.md:142-145] |
| docs/AWS.md:11 | "edit aws/aws_config.yaml (region, bucket, image, queue, job role)" | | [READ docs/AWS.md:11] |
| docs/AWS.md:40-41 | same $6.7/M anchor "on 1-vCPU/2-GB spot Batch jobs" | region unspecified | [READ docs/AWS.md:40-41] |
| docs/CAMPAIGN_RUNBOOK.md:22,26-27 | `aws configure` region = YAML region; "Pick the region once in aws_config.yaml" | doc policy | [READ docs/CAMPAIGN_RUNBOOK.md:22-27] |
| docs/CAMPAIGN_RUNBOOK.md:32-33 | `service-quotas get/request ... L-34B43A08` without --region | relies on CLI default | [READ docs/CAMPAIGN_RUNBOOK.md:32-33] |
| docs/CAMPAIGN_RUNBOOK.md:28,111 | "default 32-vCPU Spot quota" | per-account/region quota assumed | [READ docs/CAMPAIGN_RUNBOOK.md:111] |
| docker/README.md:90-95 | `AWS_ACCOUNT=123456789012 AWS_REGION=us-east-1`; ECR login/tag/push | hardcoded us-east-1 in manual push example | [READ docker/README.md:90-95] |
| tests/test_aws_submit.py:44 | `123456789012.dkr.ecr.us-east-1.amazonaws.com/vega4d:latest` | test fixture only | [READ tests/test_aws_submit.py:44] |
| .github/workflows/ci.yml (whole) | no region, no AWS credentials, `push: false` (:77); ECR push only mentioned in comment (:61-62) | CI is region-free | [READ .github/workflows/ci.yml:54-80] |
| docs/BUILD.md, docs/PIPELINE.md, README.md, pyproject.toml, tests/test_aws_fetch.py, tests/test_entrypoint_sh.py | no match for `region` | grep -n -i region returned nothing | [RAN] (grep evidence, see absent list) |

Refusal logic summary: both shell scripts refuse only when an explicit CLI ARGUMENT disagrees with the YAML [READ scripts/aws_bootstrap.sh:22-24] [READ scripts/aws_batch_setup.sh:45-48]. Neither refuses when the AWS CLI default region differs (setup prints a NOTE [READ scripts/aws_batch_setup.sh:49-50], bootstrap says nothing). submit_campaign.py detects a queue created elsewhere at preflight [READ aws/submit_campaign.py:329-334] but not a bucket in another region [READ aws/submit_campaign.py:335-338].

The brief's `REGION_NAME` token does not exist anywhere under `aws/`, `scripts/`, `docs/` or `docker/` (`grep -rn REGION_NAME` → 0 hits) [RAN]; the IAM template's region token is `__REGION__` [READ aws/iam_policy_min.json:59, 65, 71].

### 4.2 (a) Exact edits to move to another region

| # | file:line | edit | tag |
|---|---|---|---|
| 1 | aws/aws_config.yaml:10 | `region: <new>` | [READ aws/aws_config.yaml:10] |
| 2 | aws/aws_config.yaml:21 | replace `us-east-1` in ECR host with new region AND the tag with the one printed by a re-run of bootstrap (image must exist in the new-region repo) | [READ aws/aws_config.yaml:21] |
| 3 | aws/aws_config.yaml:13 | new bucket NAME (bucket names are global; the existing name cannot be recreated in another region while it exists) | [READ aws/aws_config.yaml:13] |
| 4 | aws/README.md:48 | `s/__REGION__/<new>/` in the doc example | [READ aws/README.md:48] |
| 5 | docker/README.md:90 | `AWS_REGION=<new>` in the doc example | [READ docker/README.md:90] |
| 6 | tests/test_aws_submit.py:44 | cosmetic: fixture URI (the only `region`/`us-east` occurrence under tests/ is this line, with no assertion on it) | [READ tests/test_aws_submit.py:44] [RAN] (grep -i 'region\|us-east' tests/*.py) |
| 7 | scripts/estimate_campaign.py:38 | optional: new `--spot-usd-vcpuh` default for the target region | [READ scripts/estimate_campaign.py:38-39] |
| – | aws/aws_config.yaml:33 | NO edit: IAM ARN is region-less | [READ aws/aws_config.yaml:33] |
| – | scripts/aws_bootstrap.sh, scripts/aws_batch_setup.sh, aws/submit_campaign.py, aws/fetch_results.py, docker/entrypoint.sh, docker/s3util.py, docker/Dockerfile, aws/iam_policy_min.json, .github/workflows/ci.yml | NO edit: all derive region from the YAML, templates, or env | [READ scripts/aws_batch_setup.sh:37-42] |

Also run `aws configure` so the CLI default matches (docs policy) [READ docs/CAMPAIGN_RUNBOOK.md:22]; otherwise the unregioned calls (`head-bucket` [READ scripts/aws_batch_setup.sh:83], runbook quota commands [READ docs/CAMPAIGN_RUNBOOK.md:32-33], `aws logs tail` [READ aws/README.md:129], monitor hints [READ aws/submit_campaign.py:463-464]) go to the old region.

### 4.3 (b) What is NOT a one-line edit

| concern | evidence | tag |
|---|---|---|
| Graviton families c7g/m7g/c6g/m6g hardcoded; availability + Spot capacity in the new region unverified by the script | instanceTypes list | [READ scripts/aws_batch_setup.sh:155] |
| AMI: no `imageId`, `ec2Configuration`, or launch template in the CE -> Batch default ECS-optimized AMI (and default root volume); doc notes ≥30 GB needed for the ~7 GB image | CE JSON; README note | [READ scripts/aws_batch_setup.sh:150-158] [READ aws/README.md:81] |
| Service quota: code `L-34B43A08` is used; quota VALUE is per region, so a fresh increase request is needed; runbook commands omit `--region` | | [READ scripts/aws_batch_setup.sh:72-79] [READ docs/CAMPAIGN_RUNBOOK.md:32-33] |
| ECR repo must be recreated in the new region: bootstrap creates it if missing and rebuilds/pushes (Geant4 build 10-60 min, ~30 GB scratch; image 6-8 GB per docs); no cross-region replication configured | | [READ scripts/aws_bootstrap.sh:30-32] [READ scripts/aws_bootstrap.sh:40-41] [READ aws/README.md:21] |
| S3 bucket must be recreated (setup creates with correct LocationConstraint branch) and existing scenes/results/task manifests copied; `head-bucket` existence check is unregioned | | [READ scripts/aws_batch_setup.sh:83-91] |
| Spot price / cost anchors: `0.015 $/vCPU-h` default and the "$6.7 per million muons" anchor carry no region | | [READ scripts/estimate_campaign.py:38-39] [READ aws/README.md:142-145] [READ docs/AWS.md:40-41] |
| Networking: requires a DEFAULT VPC with default-for-az subnets in the new region; picks `SecurityGroups[0]` named `default` (first match, VPC not filtered) | | [READ scripts/aws_batch_setup.sh:27] [READ scripts/aws_batch_setup.sh:135-141] |
| Partition: `arn:aws` hardcoded in policy and setup, `.amazonaws.com` ECR suffix hardcoded -> aws-cn / aws-us-gov need edits in several places | | [READ aws/iam_policy_min.json:8-71] [READ scripts/aws_batch_setup.sh:100] [READ scripts/aws_bootstrap.sh:27] |
| IAM roles (`ecsInstanceRole`, `vega4d-batch-job-role`) are global and reused; `put-role-policy` re-run picks up the new bucket name | | [READ scripts/aws_batch_setup.sh:129-130] |
| Container region: set via job-definition env; s3util uses the default chain, so it follows automatically | | [READ aws/submit_campaign.py:220-223] [READ docker/s3util.py:46] |
| Default `maxvcpus` 256 vs runbook's "default 32 quota": the CE will stall at the quota until increased | | [READ scripts/aws_batch_setup.sh:43] [READ docs/CAMPAIGN_RUNBOOK.md:111] |

[UNKNOWN] items: whether the target region offers c7g/m7g/c6g/m6g Spot capacity (would need `ec2 describe-instance-type-offerings`); whether Batch's default AMI for arm64 instance types and its root volume size suffice (would need `describe-compute-environments` after creation); the region in which the $30 / 4.5 M-muon anchor was measured; whether boto3's S3 client auto-redirects when `region` != bucket region (preflight only calls `head_bucket`, never `get_bucket_location`); whether the ECS agent on EC2 would populate `AWS_REGION` if the job-definition env were absent.

### 4.4 Disagreements noticed while tracing region

| topic | A | B |
|---|---|---|
| "every call passes --region" | scripts/aws_batch_setup.sh:50 claims it | scripts/aws_batch_setup.sh:83 `head-bucket` has no `--region` |
| Spot allocation strategy | scripts/aws_batch_setup.sh:153 `SPOT_CAPACITY_OPTIMIZED` | aws/README.md:70 `SPOT_PRICE_CAPACITY_OPTIMIZED` |
| CE name | scripts/aws_batch_setup.sh:65 derives `vega4d-ce` | aws/README.md:68 `vega4d-spot-ce` |
| Batch service role | scripts/aws_batch_setup.sh:28 "no serviceRole is passed" | aws/README.md:74 passes `--service-role` |
| retries (terminological only) | aws/aws_config.yaml:28 `retries: 3  # total attempts`, mapped to retryStrategy `attempts` at aws/submit_campaign.py:245 | aws/README.md:165 "`retries: 2` re-runs" — consistent in substance (3 attempts = 2 re-runs); only the key name `retries:` holding an attempts count disagrees |
| bucket pre-existence | aws/aws_config.yaml:13 "must already exist" | scripts/aws_batch_setup.sh:13,83-91 creates it |
| full-campaign cost | docs/CAMPAIGN_RUNBOOK.md:128 "$60–150" ([RAN] estimate "~$72 spot compute") | aws/README.md:152 / docs/AWS.md:49 "$500 – 2,000" |

Region verdict: one region everywhere (us-east-1) — single source aws/aws_config.yaml:10, redundantly embedded in aws_config.yaml:21 and in doc/test examples (aws/README.md:48, docker/README.md:90, tests/test_aws_submit.py:44), all `us-east-1`; the only other literal is the LocationConstraint special case at scripts/aws_batch_setup.sh:86-87 (region-aware comparison, not a pin); no second region string exists in the repo.


---

## 5. Placeholders and fail-fast (Task 5)

### Placeholder inventory — aws/aws_config.yaml

| file:line | placeholder | what substitutes it | which code REFUSES while unsubstituted |
|---|---|---|---|
| aws/aws_config.yaml:10 `region: us-east-1` | not a placeholder — declared source of truth [READ aws/aws_config.yaml:7-9] | Set by hand once; read by aws_bootstrap.sh [READ scripts/aws_bootstrap.sh:17] and aws_batch_setup.sh [READ scripts/aws_batch_setup.sh:37]; both refuse a CLI arg that disagrees [READ scripts/aws_bootstrap.sh:22-24] [READ scripts/aws_batch_setup.sh:45-48] | Nothing (no fake value to detect). Runtime: preflight queue check names the region in its error [READ aws/submit_campaign.py:331-334] |
| aws/aws_config.yaml:13 `bucket: vega4d-campaigns` | real-looking default; comment says "must already exist" [READ aws/aws_config.yaml:13] | aws_batch_setup.sh reads it from YAML [READ scripts/aws_batch_setup.sh:38] and creates it if `head-bucket` fails [READ scripts/aws_batch_setup.sh:83-92]; prints nothing back | Nothing before AWS calls. Runtime only: `preflight` `head_bucket` [READ aws/submit_campaign.py:335-338]. fetch_results.py: no check [READ aws/fetch_results.py:275-282] |
| aws/aws_config.yaml:21 `ecr_image: "123456789012.dkr.ecr.us-east-1.amazonaws.com/vega4d:latest"` | account id 123456789012 + `:latest` tag (comment at :18-20 demands `arm64-<git sha>` tag) [READ aws/aws_config.yaml:18-21] | aws_bootstrap.sh PRINTS `ecr_image: "<URI>:<ARCH>-<sha>"` [READ scripts/aws_bootstrap.sh:69-71]; operator pastes by hand [READ docs/CAMPAIGN_RUNBOOK.md:51-52] [READ scripts/aws_batch_setup.sh:191] | `"123456789012" in image` → SystemExit [READ aws/submit_campaign.py:424-427], but this sits AFTER `if args.dry_run: ... return 0` [READ aws/submit_campaign.py:403-422]. Nothing checks the `:latest` tag. `--image` CLI flag replaces the config value before the check [READ aws/submit_campaign.py:378] |
| aws/aws_config.yaml:24 `job_queue: vega4d-queue` | default name, not fake | aws_batch_setup.sh reads it [READ scripts/aws_batch_setup.sh:39], creates it [READ scripts/aws_batch_setup.sh:180-185]; CE name derived `${QUEUE%-queue}-ce` → `vega4d-ce` [READ scripts/aws_batch_setup.sh:65] | Runtime only: preflight `describe_job_queues` must be ENABLED/VALID [READ aws/submit_campaign.py:329-334] |
| aws/aws_config.yaml:25 `job_definition: vega4d-sim` | default name, not fake | Registered (new revision) by submit_campaign.py itself [READ aws/submit_campaign.py:444-450] | Nothing; with `--no-register` the latest active revision must already exist, unchecked [READ aws/submit_campaign.py:444-446] |
| aws/aws_config.yaml:33 `job_role_arn: "arn:aws:iam::123456789012:role/vega4d-batch-job-role"` | account id 123456789012 | aws_batch_setup.sh creates role `vega4d-batch-job-role` [READ scripts/aws_batch_setup.sh:66,123-128] and PRINTS `job role: <ARN> <-- put this in aws/aws_config.yaml (batch.job_role_arn)` [READ scripts/aws_batch_setup.sh:131-132,189]; by hand | Same check as ecr_image [READ aws/submit_campaign.py:424] — AFTER the dry-run return. Runtime: preflight compares STS account vs ARN substring [READ aws/submit_campaign.py:324-328]. If the key is deleted entirely, `b.get("job_role_arn")` is falsy and no jobRoleArn is set — silently accepted despite ":32 Required for real runs" [READ aws/submit_campaign.py:225-226] [READ aws/aws_config.yaml:31-32] |
| aws/aws_config.yaml:34 `# execution_role_arn: ""` | commented-out key | by hand (Fargate only) | Nothing (optional) [READ aws/submit_campaign.py:227-228] |
| aws/aws_config.yaml:37 `name: vega4d_full_v1` | real campaign name (matches configs/campaign_full.yaml:8) [READ configs/campaign_full.yaml:8] | by hand or `--campaign` override [READ aws/submit_campaign.py:351-352,374]; `load_config` defaults to `"campaign"` if absent [READ aws/submit_campaign.py:82] | Nothing; the manifest's own `name` is never compared [READ aws/submit_campaign.py:104-116] |
| aws/aws_config.yaml:14-16,19 `s3://<bucket>/...`, `<git sha>` | comment-only angle tokens [READ aws/aws_config.yaml:14-19] | n/a | n/a |

No `_comment`, `<ANGLE>`-in-value, `REPLACE` or `CHANGEME` tokens exist in the YAML values ([RAN] grep). The `REPLACED-PER-JOB` strings are job-definition default parameters, not config placeholders [READ aws/submit_campaign.py:232-238]; array children override the command to `["batch"]` so they are never used [READ aws/submit_campaign.py:280].

### Placeholder inventory — aws/iam_policy_min.json

| file:line | placeholder | what substitutes it | which code REFUSES |
|---|---|---|---|
| aws/iam_policy_min.json:8,19 `__BUCKET__` | bucket | (a) aws_batch_setup.sh Python heredoc `str.replace` from YAML `s3.bucket` [READ scripts/aws_batch_setup.sh:113-121], then keeps ONLY `S3*` Sids for the job role [READ scripts/aws_batch_setup.sh:119]; (b) aws/README.md sed with hardcoded `vega4d-campaigns` [READ aws/README.md:48-49] | None in repo. README states IAM itself rejects the raw file [READ aws/README.md:30-31] |
| aws/iam_policy_min.json:43 `__ACCOUNT__` (PassRole) | account | same two paths; setup script uses STS account [READ scripts/aws_batch_setup.sh:52-53]; README sed uses `$ACCOUNT` from STS [READ aws/README.md:47-48] | None |
| aws/iam_policy_min.json:59,65,71 `__REGION__`/`__ACCOUNT__` (ECR, Logs) | region+account | same; README sed hardcodes `us-east-1` [READ aws/README.md:48] | None |
| role name `vega4d-batch-job-role` :43 | hardcoded, consistent with [READ scripts/aws_batch_setup.sh:66] and [READ aws/aws_config.yaml:33] | n/a | n/a |

Validity: the file parses as JSON with top-level keys `Version`, `Statement` only; no `_comment` or other comment keys [READ aws/iam_policy_min.json:1-74] (parsed with python `json.load` during the audit; read-only). `aws/render_iam_policy.py` is absent; the two substitution paths above are the only ones. The non-S3 statements (submitting-user policy: `BatchSubmitAndInspect`, `PassJobRoleToBatch`, `LogsRead`; instance-role ECR/Logs) are substituted and attached by NO script — docs say by hand [READ aws/README.md:34-40] [READ docs/CAMPAIGN_RUNBOOK.md:14-19]; the instance role instead gets the AWS managed policy [READ scripts/aws_batch_setup.sh:100].

### Direct answers

| question | answer |
|---|---|
| fetch_results.py checks any placeholder? | No. It requires only `region` and `s3` [READ aws/fetch_results.py:276-278] and optionally reads `campaign.name` [READ aws/fetch_results.py:279]; never reads `ecr_image`/`job_role_arn`; a placeholder bucket surfaces only as a boto3 error in `download` [READ aws/fetch_results.py:62-67] |
| entrypoint.sh checks any placeholder? | No. It reads no config file; `batch` mode requires only env `VEGA4D_TASKS_S3` [READ docker/entrypoint.sh:180-182]; `single` requires 5 positional args [READ docker/entrypoint.sh:217-219]; S3 URIs are validated for `s3://` shape only in s3util [READ docker/s3util.py:21] |
| aws_batch_setup.sh writes back into aws_config.yaml? | No — reads via `cfgval` [READ scripts/aws_batch_setup.sh:36-39], only prints the job-role ARN [READ scripts/aws_batch_setup.sh:132,189] |
| aws_bootstrap.sh writes back? | No — reads `region` only [READ scripts/aws_bootstrap.sh:17], prints `ecr_image:` line [READ scripts/aws_bootstrap.sh:70-71]; tags `-dirty` when the tree is dirty [READ scripts/aws_bootstrap.sh:49-53] (it is dirty now: [RAN] "working tree dirty: 17 tracked files modified") |
| iam_policy_min.json real bucket/account | setup script heredoc (job role, S3 statements only) [READ scripts/aws_batch_setup.sh:113-130]; README sed for the rest, by hand [READ aws/README.md:46-56] |
| Test coverage of the refusal | `test_placeholder_account_aborts_before_any_aws_import` [READ tests/test_aws_submit.py:107-112] asserts SystemExit containing "placeholder" with boto3 import blocked. `test_dry_run_on_genscenes_manifest` [READ tests/test_aws_submit.py:97-104] asserts dry-run returns 0 WITH the placeholder config — the test suite locks in the "check after dry-run" ordering. Fixture re-writes the same placeholder values rather than asserting the shipped YAML still contains them [READ tests/test_aws_submit.py:42-48]. No test touches `__BUCKET__`/`__ACCOUNT__` substitution ([RAN] grep of tests/). Consistent with [RAN] "111 passed in 6.44s". |

Dry-run behaviour confirmed by [RAN]: "aws/submit_campaign.py --dry-run (script printed "DRY RUN: no AWS calls were made."; the dry-run branch returns BEFORE the placeholder-account check, so the placeholder config did not block it)".

### Fail-fast gaps

| gap | evidence |
|---|---|
| Dry-run never warns that the config still holds 123456789012 | check is at :424, return at :422 [READ aws/submit_campaign.py:403-427]; dry-run "config" block prints the placeholder image verbatim without flagging it [READ aws/submit_campaign.py:404-407] |
| `:latest` tag is never rejected despite the YAML comment and bootstrap "Next" step demanding `arm64-<sha>` | [READ aws/aws_config.yaml:18-21] [READ scripts/aws_bootstrap.sh:12-13]; only the account substring is checked [READ aws/submit_campaign.py:424] |
| Absent `job_role_arn` is silently accepted | [READ aws/submit_campaign.py:225-226] vs "Required for real runs" [READ aws/aws_config.yaml:32] |
| Bucket name is checked only at runtime (`head_bucket`), never in config load; fetch has no check at all | [READ aws/submit_campaign.py:335-338] [READ aws/fetch_results.py:275-282] |
| Image architecture vs compute environment (arm64) is asserted at build [READ scripts/aws_bootstrap.sh:43-47] but never at submit | preflight checks account/queue/bucket only [READ aws/submit_campaign.py:317-339] |
| With `--image`, the YAML's `ecr_image` goes unchecked (the placeholder guard still runs, but on the override value) | [READ aws/submit_campaign.py:378,424] |
| iam_policy_min.json: nothing in repo validates a substituted copy against IAM (the setup script only `json.loads` it, syntactic check [READ scripts/aws_batch_setup.sh:118]); README's `accessanalyzer validate-policy` step is manual [READ aws/README.md:50] and its sed hardcodes bucket/region instead of reading the YAML [READ aws/README.md:48] | — |
| Submitting-user and instance-role statements of iam_policy_min.json have no automated substitution or attachment | [READ aws/README.md:34-40] [READ scripts/aws_batch_setup.sh:119] |
| docker/README.md's push recipe uses the literal placeholder `AWS_ACCOUNT=123456789012` and pushes only `:latest` | [READ docker/README.md:90-95] |

Required order of operations (which output feeds which config line):

1. Hand-edit `region:` (aws/aws_config.yaml:10) and, if desired, `s3.bucket` (:13), `batch.job_queue` (:24), `campaign.*` (:36-40). Every script reads region from here [READ scripts/aws_bootstrap.sh:17] [READ scripts/aws_batch_setup.sh:37].
2. `bash scripts/aws_batch_setup.sh` → creates bucket/roles/CE/queue, substitutes `__BUCKET__/__REGION__/__ACCOUNT__` for the job role [READ scripts/aws_batch_setup.sh:113-130] → PRINTS job role ARN [READ scripts/aws_batch_setup.sh:132] → paste into aws/aws_config.yaml:33 by hand.
3. By hand: sed-substitute aws/iam_policy_min.json [READ aws/README.md:47-50] and attach the submitter statements to the IAM user [READ docs/CAMPAIGN_RUNBOOK.md:16-19]; no script does this.
4. `bash scripts/aws_bootstrap.sh` → PRINTS `ecr_image: "<account>.dkr.ecr.<region>.amazonaws.com/vega4d:<arch>-<sha>"` [READ scripts/aws_bootstrap.sh:70-71] → paste into aws/aws_config.yaml:21 by hand.
5. `aws/submit_campaign.py --dry-run` — passes regardless of steps 2-4 [READ aws/submit_campaign.py:403-422].
6. `aws/submit_campaign.py` (real) — first gate is the 123456789012 substring check [READ aws/submit_campaign.py:424-427], then `preflight` (STS account vs ARNs, queue ENABLED/VALID, head_bucket) [READ aws/submit_campaign.py:317-339].
7. `aws/fetch_results.py` — no gate; requires `region`/`s3` and optionally reads `campaign.name`, nothing else from the config [READ aws/fetch_results.py:275-283].

Doc ordering differs: docs/CAMPAIGN_RUNBOOK.md [READ docs/CAMPAIGN_RUNBOOK.md:36-52] and scripts/aws_batch_setup.sh [READ scripts/aws_batch_setup.sh:188-191] do setup → bootstrap; aws/README.md §0 [READ aws/README.md:19-25] and docs/AWS.md [READ docs/AWS.md:9-11] list the image build first (see disagreements).


---

## 6. Job shape and budget as coded (Task 6)

### Throughput assumption (muons/s per core)

| Item | Value | Where | Tag |
|---|---|---|---|
| Estimator default | `--mups` 25.0, help text "paper-1 anchor" | scripts/estimate_campaign.py:31-32 | [READ scripts/estimate_campaign.py:31-32] |
| Job-def comment | "~8x a 20k-muon window at 25 muons/s" | aws/aws_config.yaml:30 | [READ aws/aws_config.yaml:30] |
| Builder comment | "2 h is ~8x a 20k-muon window at 25 muons/s/core" | aws/submit_campaign.py:252 | [READ aws/submit_campaign.py:252] |
| Runbook | "≈ $60–150 at 25 μ/s/core (pin with step 4)"; measurement recipe `muons_per_sec = 5000 / elapsed` | docs/CAMPAIGN_RUNBOOK.md:128, :66 | [READ docs/CAMPAIGN_RUNBOOK.md:66-69] |
| `batch.geant4_muons_per_sec` config key | **absent** — the 25 muons/s figure exists only in comments and the estimator default; no code reads it (the `batch:` block holds job_queue, job_definition, vcpus, memory_mib, retries, timeout_seconds, job_role_arn) | grep `muons ?/ ?s|muons_per_sec|mups|per core` over repo (excl. .venv/data*) | [READ aws/aws_config.yaml:23-34] |

- The 25 muons/s number is never consumed by `aws/submit_campaign.py`; the timeout is a literal (see below). [READ aws/submit_campaign.py:253]
- Arithmetic check of the comment: 20 000 / 25 = 800 s; 7200 / 800 = **9x**, not "~8x" (minor). [READ aws/aws_config.yaml:30]
- [UNKNOWN] No measured throughput exists in the repo (the smoke test in runbook §4 has not been run; no image exists locally per [RAN] "NO vega4d image exists locally"). Whether 25 muons/s/core holds for the full 0.2–500 GeV Gaisser spectrum with FTFP_BERT is undetermined.

### Windows × muons per window, by source

| Source | windows (K) | muons/window (N) | scenes | name / seed | Tag |
|---|---|---|---|---|---|
| aws/aws_config.yaml `campaign:` | 4 | 20000 | from manifest | `vega4d_full_v1`, base_seed 20260907 | [READ aws/aws_config.yaml:36-40] |
| configs/campaign_full.yaml | per_step 4 | 20000 | 300 traj × 12 steps = 3600 | `vega4d_full_v1`, seed 42600907 | [READ configs/campaign_full.yaml:7-16] |
| configs/campaign_demo.yaml | per_step 2 | 2000 | 2 × 4 = 8 | `demo`, seed 20260907 | [READ configs/campaign_demo.yaml:3-12] |
| configs/campaign_gold_geant4.yaml / pilot / bulk | **absent** | — | — | — | [RAN] `ls configs/` shows only campaign_demo.yaml, campaign_full.yaml, degradation.yaml |

- `submit_campaign.py` reads K and N **only** from `aws_config.yaml` (with `--windows/--muons` overrides) and never opens `configs/campaign_*.yaml`; the two "4 × 20000" values are duplicated by hand, with no cross-check. [READ aws/submit_campaign.py:373-376] [READ aws/submit_campaign.py:83-84]
- Builder: one task per (scene, window), `seed = base_seed + idx`, `nmuons = muons`. [READ aws/submit_campaign.py:175-194]
- Calibration path: `grep -rniI calib` hits only statistical/false-alarm calibration (configs/campaign_full.yaml:4, docs/THEORY.md:31-32, docs/RESEARCH_PLAN.md:39 and :83, src/vega4d/theory/validate.py:8, tests/test_theory.py:104). No calibration **campaign** (no 500 000 / 500k anywhere, no "gold" outside a C++ material-name test). [READ configs/campaign_full.yaml:4]
- The only slicing primitive is `--limit-trajectories N`, which keeps the **first N trajectories** in manifest order [READ aws/submit_campaign.py:112-116] [READ aws/submit_campaign.py:359-361]; it has no notion of degradation kind. In the generated manifest the kinds cycle in trajectory order, so `--limit-trajectories 6` happens to yield one trajectory per kind and is content-identical to the hand-built gold slice used for the dry run [RAN] (see §0); with any other N, or a manifest in a different order, the slice is not stratified, and the brief's `scripts/slice_manifest.py` remains absent.
- Runbook pilot = 4 trajectories × 12 × 4 = 192 tasks at default N (20000), "$5–25"; aws/README pilot = 20 traj × 12 × 4 = 960 tasks at 5 000 muons, "$15–65" — two different pilot definitions. [READ docs/CAMPAIGN_RUNBOOK.md:79-85] [READ aws/README.md:150]

### Per-child resources and threading

| Item | As coded | Tag |
|---|---|---|
| vCPU | config `vcpus: 1` ("paper-1 baseline used 1 vCPU"); builder `VCPU = str(b.get("vcpus", 1))` | [READ aws/aws_config.yaml:26] [READ aws/submit_campaign.py:216-219] |
| Memory | config `memory_mib: 2048`; builder `MEMORY = str(b.get("memory_mib", 2048))` | [READ aws/aws_config.yaml:27] [READ aws/submit_campaign.py:218] |
| Run manager | `G4RunManagerFactory::CreateRunManager(G4RunManagerType::SerialOnly)`; header: "Strictly serial for deterministic, ordered output" | [READ sim/main.cc:166-168] [READ sim/main.cc:13-14] |
| Thread CLI flag | none — `--threads`/`-t` not in `parseCli`; only `--help/-h --scene --out --nmuons --seed --generator --physics` | [READ sim/main.cc:72-103] |
| `G4FORCENUMBEROFTHREADS` | not set in Dockerfile or entrypoint.sh; appears only in docs/BUILD.md:96 troubleshooting | grep `G4FORCENUMBEROFTHREADS` → docs/BUILD.md:96 only [READ docs/BUILD.md:96] |
| Geant4 library build | `-DGEANT4_BUILD_MULTITHREADED=ON` (Docker and native recipe) | [READ docker/Dockerfile:84] [READ docs/BUILD.md:34] |
| App CMake | no MT option; links `${Geant4_LIBRARIES}` as-is | [READ sim/CMakeLists.txt:24-45] |
| Entrypoint | runs `vega4d_sim` once per task; no thread env, no `nproc` use | [READ docker/entrypoint.sh:93-102] |

- Coherence: an MT-built Geant4 with the application hard-wired to `SerialOnly` uses exactly one worker, so **1 vCPU per child is coherent**; that the MT build only adds thread-local-storage overhead is inference (external knowledge, not verifiable from the repo). [READ sim/main.cc:168] [READ docker/Dockerfile:84]
- docs/BUILD.md:96 ("identical seeds give differently ordered hit rows in MT builds … run single-threaded (`G4FORCENUMBEROFTHREADS=1`)") describes a situation that cannot arise with `SerialOnly`; the env var is ignored by a serial run manager. [READ docs/BUILD.md:96] vs [READ sim/main.cc:168]
- [UNKNOWN] Whether 2048 MiB is sufficient for Geant4 11.2.2 + FTFP_BERT + full datasets on arm64 is unmeasured (no image, no smoke run).

### Timeout rule

| Item | As coded | Tag |
|---|---|---|
| Config | `timeout_seconds: 7200  # per-attempt cap; ~8x a 20k-muon window at 25 muons/s` | [READ aws/aws_config.yaml:30] |
| Builder | `"timeout": {"attemptDurationSeconds": int(b.get("timeout_seconds", 7200))}` — a literal from config; **not derived from muons or mups** | [READ aws/submit_campaign.py:251-253] |
| `--muons` flow | override → `tasks[].nmuons` and job-def `parameters.nmuons` (also passed through at :386, :394 and the log at :400-401); **never** reaches `timeout` | [READ aws/submit_campaign.py:355-356] [READ aws/submit_campaign.py:235] [READ aws/submit_campaign.py:191] |
| Docs | "Each child has a 2 h attempt timeout" | [READ docs/CAMPAIGN_RUNBOOK.md:130] |
| Test | asserts only `attemptDurationSeconds > 0` | [READ tests/test_aws_submit.py:90] |

**Arithmetic flag.** At the repo's own 25 muons/s: 20 000 muons → 800 s (7200 s = 9x headroom). A 500 000-muon window → **20 000 s per attempt vs a 7200 s cap**: every attempt of the brief's calibration shape would be killed at 2 h and produce no sidecar, under the unchanged default config. The builder gives no warning — `--muons 500000 --dry-run` prints the payload with `attemptDurationSeconds: 7200` unchanged. [READ aws/submit_campaign.py:253] [READ aws/submit_campaign.py:380-381] Headroom collapses at N ≈ 7200 × 25 ≈ 180 000 muons/window (1x).

### Retry strategy

| Item | As coded | Tag |
|---|---|---|
| attempts | `int(b.get("retries", 3))`; config `retries: 3  # total attempts` | [READ aws/submit_campaign.py:245] [READ aws/aws_config.yaml:28] |
| evaluateOnExit[0] | `{"onStatusReason": "Host EC2*", "action": "RETRY"}` | [READ aws/submit_campaign.py:247] |
| evaluateOnExit[1] | `{"onReason": "*", "action": "EXIT"}` | [READ aws/submit_campaign.py:248] |
| Code comment | "Retry ONLY Spot reclamations (statusReason "Host EC2 (instance i-...) terminated") … Pattern from the AWS Batch user guide" | [READ aws/submit_campaign.py:240-243] |
| Config comment | "ONLY Spot reclamations are retried … code bugs exit at once" | [READ aws/aws_config.yaml:28-29] |
| Runbook | "retried only on Spot reclamation (job definition `timeout` / `evaluateOnExit`)" | [READ docs/CAMPAIGN_RUNBOOK.md:130-132] |
| aws/README | "`retries: 2` re-runs of spot-interrupted children"; "spot interruptions are absorbed by `batch.retries`" | [READ aws/README.md:165] [READ aws/README.md:81-83] |
| Test | asserts rules[0] == Host EC2* RETRY and rules[-1].action == EXIT | [READ tests/test_aws_submit.py:91-93] |

- The rule text is `onStatusReason "Host EC2*"` [READ aws/submit_campaign.py:247]. That this matches the Batch `statusReason` set when the **EC2 host** is terminated — Spot reclamation being the common cause, but any host termination (scale-in, hardware retirement) also matching — is AWS semantics (external knowledge, not verifiable from the repo). The code comment says "Spot-only" [READ aws/aws_config.yaml:28-29]; both readings are given here and neither is adjudicated.
- [UNKNOWN] Whether a per-attempt **timeout** (statusReason "Job attempt duration exceeded timeout") or an OOM kill hits rule [1] (`onReason "*"` matches the *container* reason) or falls through; per AWS semantics a job with no matching rule is retried until `attempts` is exhausted. If it falls through, the 500k-muon calibration shape would run 3 × 2 h per child before failing. The authors should verify against a real timed-out child.
- aws/README.md:165 says `retries: 2`; config and builder default say 3 — disagreement (see table at end).

### Compute environment: Spot, allocation, sizing, instance types

| Field | scripts/aws_batch_setup.sh (what gets created) | aws/README.md §2 (hand recipe) | Tag |
|---|---|---|---|
| type | `SPOT` (no On-Demand CE, no fallback queue) | `SPOT` | [READ scripts/aws_batch_setup.sh:153] [READ aws/README.md:70] |
| allocationStrategy | `SPOT_CAPACITY_OPTIMIZED` | `SPOT_PRICE_CAPACITY_OPTIMIZED` | [READ scripts/aws_batch_setup.sh:153] [READ aws/README.md:70] |
| minvCpus / maxvCpus / desiredvCpus | 0 / `$2` default **256** / not set | 0 / 256 / 0 | [READ scripts/aws_batch_setup.sh:43] [READ scripts/aws_batch_setup.sh:154] [READ aws/README.md:71] |
| instanceTypes | `c7g, m7g, c6g, m6g` (Graviton/arm64) | same | [READ scripts/aws_batch_setup.sh:155] [READ aws/README.md:71] |
| bidPercentage | not set (that the AWS default is 100% of On-Demand is external knowledge, not verifiable from the repo) | not set | [READ scripts/aws_batch_setup.sh:150-158] |
| CE name | `${QUEUE%-queue}-ce` → `vega4d-ce` | `vega4d-spot-ce` | [READ scripts/aws_batch_setup.sh:65] [READ aws/README.md:68] |
| serviceRole | deliberately omitted ("created automatically by AWS") | `--service-role …AWSServiceRoleForBatch` passed | [READ scripts/aws_batch_setup.sh:27-28] [READ aws/README.md:74] |
| Spot quota check | queries L-34B43A08, warns if quota < maxvCpus | runbook: default 32, request 256 | [READ scripts/aws_batch_setup.sh:72-80] [READ docs/CAMPAIGN_RUNBOOK.md:27-29] |
| Paper-1 anchor mix | — | "spot, `optimal` mix" (different strategy than either column) | [READ aws/README.md:143] |

- With `minvCpus: 0` and no On-Demand fallback, a Spot capacity shortage stalls the queue rather than failing over. [READ scripts/aws_batch_setup.sh:153-154]
- [UNKNOWN] Actual Spot vCPU quota in the target account/region (script prints it at run time; no run was permitted).

### Array chunking

| Item | As coded | Tag |
|---|---|---|
| `ARRAY_MAX = 10_000` "AWS Batch limit on array job size" | [READ aws/submit_campaign.py:48] |
| `build_submissions`: `n_chunks = ceil(n/ARRAY_MAX)`; per chunk `size = min(ARRAY_MAX, n - offset)`; env `VEGA4D_TASKS_S3`, `VEGA4D_TASK_OFFSET=offset`; `arrayProperties.size` only if size ≥ 2, else `VEGA4D_TASK_INDEX=0` | [READ aws/submit_campaign.py:260-288] |
| Child side: `index = (AWS_BATCH_JOB_ARRAY_INDEX ?? VEGA4D_TASK_INDEX ?? 0) + VEGA4D_TASK_OFFSET`, bounds-checked against the manifest | [READ docker/entrypoint.sh:182] [READ docker/entrypoint.sh:194-195] |
| Test pins full campaign to `[10000, 4400]` with offsets `["0", "10000"]` | [READ tests/test_aws_submit.py:79-83] |
| Docs agree: "14,400 tasks → 2 array jobs (10k array-size limit)" | [READ docs/CAMPAIGN_RUNBOOK.md:108] [READ aws/README.md:170-171] |

- Chunk 2 (size 4400) is submitted as a separate job with its own jobId; the runbook's monitoring/kill commands use a single `<array id>`, so the operator must repeat them per chunk. [READ docs/CAMPAIGN_RUNBOOK.md:132-133] [READ aws/submit_campaign.py:453-458]

### Budget: estimator vs docs (as coded)

| Source | Model | Full campaign result | Tag |
|---|---|---|---|
| scripts/estimate_campaign.py | `core_hours = muons / mups / 3600 × overhead(1.5)`; cost = core_hours × `$0.015`/vCPU-h; hits ≈ 60 B/muon gz | [RAN] "jobs 14,400; total muons 288.0 M; core-hours (x1.5 overhead) 4,800; hits size 17.3 GB gz; 64 vCPUs 3.1 days (~$72 spot compute)" | [READ scripts/estimate_campaign.py:38-56] |
| docs/CAMPAIGN_RUNBOOK.md | "≈ $60–150 at 25 μ/s/core"; "~19 h at 256 vCPUs, ~6 days at … 32-vCPU" (4800/256 = 18.75 h; 4800/32 = 6.25 d — consistent with estimator) | [READ docs/CAMPAIGN_RUNBOOK.md:128] [READ docs/CAMPAIGN_RUNBOOK.md:111] |
| aws/README.md §8 / docs/AWS.md | linear from "4.5 M muons ≈ $30" ⇒ $6.7/M ⇒ **$1,920 linear, $500–2,000 expected** | [READ aws/README.md:142-152] [READ docs/AWS.md:40-49] |

- The two budget models disagree by ~25x ($72 vs $1,920) for the same 288 M primaries; the $6.7/M anchor implies ~$0.60 per core-hour at 25 muons/s, 40x the estimator's `$0.015`. Both are in the repo; neither cites the other. [READ scripts/estimate_campaign.py:38-39] [READ aws/README.md:143-145]
- [UNKNOWN] Which anchor is right depends on the unmeasured mups and the real paper-1 wall time per 5 000-muon job.

### Dry runs [RAN]

The brief's `scripts/make_calibration_scenes.py`, `scripts/slice_manifest.py` and `configs/campaign_gold_geant4.yaml` are **absent** (`find`/`ls configs/ scripts/`; grep `gold|slice_manifest|make_calibration|500 ?000|500k` finds nothing relevant), so the orchestrator's rehearsal and calibration runs were **proxies** and the gold slice was hand-built. `submit_campaign.py --dry-run` prints **task counts and payloads only** — no budget line (its only summary is the `log(...)` at [READ aws/submit_campaign.py:399-401]) — so every cost/time figure below comes from `scripts/estimate_campaign.py`, which takes `--trajectories/--steps`, not a manifest. [READ scripts/estimate_campaign.py:33-36]

| Shape | submit_campaign.py --dry-run [RAN] | estimate_campaign.py [RAN] |
|---|---|---|
| Rehearsal PROXY (full manifest `--limit-trajectories 1 --windows 1 --muons 20000`) | "12 scenes x 1 windows = 12 tasks (20000 muons each, 240,000 primaries total)" | "12 jobs; 0.2 M; 4 core-hours; 64 vCPUs 4 min (~$0)" |
| Gold slice (hand-built, 72 scenes, defaults) | "72 scenes x 4 windows = 288 tasks (20000 muons each, 5,760,000 primaries total)"; "one submit_job with arrayProperties.size 288" | "288 jobs; 5.8 M muons; 96 core-hours; 0.3 GB; 64 vCPUs 1.5 h (~$1)" |
| Calibration PROXY (gold slice `--windows 40 --muons 500000`) | "72 scenes x 40 windows = 2880 tasks (500000 muons each, 1,440,000,000 primaries total)" | "2,880 jobs; 1,440.0 M muons; 24,000 core-hours; 86.4 GB gz; 64 vCPUs 15.6 days (~$360)" |
| Full manifest (defaults) | "3600 scenes x 4 windows = 14400 tasks (20000 muons each, 288,000,000 primaries total)"; "split into 2 submit_job payloads with arrayProperties.size 10000 and 4400" | "jobs 14,400; total muons 288.0 M; core-hours (x1.5 overhead) 4,800; hits size 17.3 GB gz; 64 vCPUs 3.1 days (~$72 spot compute)" |

Job-definition payload in all four dry runs [RAN]: `VCPU "1", MEMORY "2048", env AWS_DEFAULT_REGION=us-east-1 and AWS_REGION=us-east-1, retryStrategy attempts 3 with evaluateOnExit [{onStatusReason "Host EC2*", RETRY}, {onReason "*", EXIT}], timeout attemptDurationSeconds 7200, platformCapabilities ["EC2"], command ["single","Ref::scene","Ref::out","Ref::nmuons","Ref::window","Ref::seed"]`; submit_job `containerOverrides command ["batch"] with env VEGA4D_TASKS_S3 and VEGA4D_TASK_OFFSET`. Note the calibration proxy carried the **same 7200 s timeout** with 500 000 muons per child (20 000 s at 25 muons/s) — see Timeout rule. [RAN] "the dry-run branch returns BEFORE the placeholder-account check, so the placeholder config did not block it" — matches [READ aws/submit_campaign.py:403-427].

### Disagreements (summary)

| Topic | A | B |
|---|---|---|
| retries | aws/aws_config.yaml:28 `retries: 3`; builder default 3 (aws/submit_campaign.py:245) | aws/README.md:165 "`retries: 2`" |
| Spot allocation strategy | scripts/aws_batch_setup.sh:153 `SPOT_CAPACITY_OPTIMIZED` | aws/README.md:70 `SPOT_PRICE_CAPACITY_OPTIMIZED`; aws/README.md:143 anchor used `optimal` |
| CE name / serviceRole | scripts/aws_batch_setup.sh:65 `vega4d-ce`, :27-28 no serviceRole | aws/README.md:68 `vega4d-spot-ce`, :74 `--service-role` passed |
| Full-campaign budget | scripts/estimate_campaign.py defaults → ~$72; docs/CAMPAIGN_RUNBOOK.md:128 $60–150 | aws/README.md:152 / docs/AWS.md:49 $1,920 linear, $500–2,000 |
| Pilot definition | docs/CAMPAIGN_RUNBOOK.md:82 4 traj × 12 × 4 = 192 tasks @ 20k, $5–25 | aws/README.md:150 20 × 12 × 4 = 960 @ 5k, $15–65 |
| Threading guidance | sim/main.cc:168 `SerialOnly` (no thread control possible) | docs/BUILD.md:96 MT row-ordering caveat + `G4FORCENUMBEROFTHREADS=1` |
| Timeout headroom | aws/aws_config.yaml:30 "~8x" | arithmetic 7200/(20000/25) = 9x |


---

## 7. October-20 fix checklist and never-exercised list (Task 7)

### 7.1 October-20 fix checklist — status per item

Working tree is dirty: the files that carry most fixes below (`docker/entrypoint.sh`, `aws/iam_policy_min.json`, `sim/src/DetectorConstruction.cc`, `sim/src/SceneModel.cc`, `src/vega4d/scenes/geometry.py`, `aws/submit_campaign.py`, `aws/fetch_results.py`) are all `M` against the single commit, and `tests/test_aws_*.py` + `tests/test_entrypoint_sh.py` are untracked [RAN] "working tree dirty: 17 tracked files modified ... many untracked files"]; `git status --short` (read-only) also shows one staged addition (`A  docs/RESEARCH_PLAN.md`) and 17 untracked paths in total. Every fix below therefore exists only uncommitted.

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 1 | Engine banner → stderr inside `run_window` | **Done (uncommitted)** | Banner is the engine's own stdout: `std::cout << "vega4d_sim: scene ..."` [READ sim/main.cc:153-159] and `G4cout` lines [READ sim/src/RunAction.cc:99], [READ sim/src/RunAction.cc:142]. Inside `run_window()` [READ docker/entrypoint.sh:88-109] the engine is invoked as `"${cmd[@]}" 1>&2 \|\| die ...` [READ docker/entrypoint.sh:102]; `log()` itself writes `>&2` [READ docker/entrypoint.sh:44]; only the hits path goes to stdout [READ docker/entrypoint.sh:108]. `git diff docker/entrypoint.sh` (read-only) shows the `1>&2 \|\| die` line is an uncommitted addition. Test: `test_single_mode_uploads_hits_and_meta_without_stdout_leak` asserts `r.stdout.strip() == ""` [READ tests/test_entrypoint_sh.py:63-71]. |
| 2 | Non-zero exit on engine crash after output opens | **Partly done; untested for the "after open" case** | `set -euo pipefail` [READ docker/entrypoint.sh:40], `inherit_errexit` [READ docker/entrypoint.sh:42], explicit `\|\| die "vega4d_sim failed (rc=$?)"` [READ docker/entrypoint.sh:102], hits-exists check [READ docker/entrypoint.sh:103], sidecar-as-completion-marker check [READ docker/entrypoint.sh:107]. Uploads happen only after `run_window` returns [READ docker/entrypoint.sh:173-174], so a partial hits file is never uploaded; but there is **no `trap`**, and `rm -rf "$wd"` runs only on success [READ docker/entrypoint.sh:175] (a second success-only `rm -rf "$wd"` exists for `mode_batch`'s own tempdir [READ docker/entrypoint.sh:204]) → the partial file is left in the mktemp dir (lost with the container). Engine side: `gzopen` at `BeginOfRunAction` [READ sim/src/RunAction.cc:91]; meta written only in `EndOfRunAction` after `gzclose` [READ sim/src/RunAction.cc:137-141]; `BeamOn` has no try/catch and `main` returns 0 unconditionally afterwards [READ sim/main.cc:193-196]. The test `test_engine_failure_propagates_and_uploads_nothing` [READ tests/test_entrypoint_sh.py:88-94] uses a fake that exits 3 **before** creating the output file [READ tests/test_entrypoint_sh.py:27-28], so "crash after the file opens" is not exercised. [UNKNOWN] exit code when Geant4 raises `FatalException` or BeamOn aborts (depends on Geant4's default exception handler; a run aborted without abort() would return 0 with `n_primaries < nmuons`, caught only downstream by fetch completeness, see #9). |
| 3 | IAM JSON without `_comment` | **Done (uncommitted)** | File starts `{ "Version", "Statement" }` with no `_comment` [READ aws/iam_policy_min.json:1-3]; `grep -rn _comment` over json/yaml/sh/py/md (excl. .venv, data_full) → no hits. `git diff aws/iam_policy_min.json` (read-only) shows HEAD line 2 was a `_comment` key and that `YOUR_*` → `__BUCKET__/__REGION__/__ACCOUNT__` plus the `PassJobRoleToBatch` statement [READ aws/iam_policy_min.json:40-44] are uncommitted. Placeholders are substituted by [READ scripts/aws_batch_setup.sh:115-117]. |
| 4 | C++ defect clipping matches Python | **Same rule, with a 0.02 mm inset difference; G4 side untested** | C++: if any axis has `\|center\|+aabb > H - kCarveEpsMm` the solid is intersected with a cube of half-size `H - kCarveEpsMm` [READ sim/src/DetectorConstruction.cc:198-216], `kCarveEpsMm = 0.02` [READ sim/include/DetectorConstruction.hh:51]; validator allows protrusion but requires reaching the interior [READ sim/src/SceneModel.cc:330-338]. Python: points with any `\|coord\| > block_half_mm` are AIR [READ src/vega4d/scenes/geometry.py:15-16]; `inside` mask is inclusive `<= half` [READ src/vega4d/scenes/geometry.py:134-139]; defects painted only where `mask & inside` [READ src/vega4d/scenes/geometry.py:143]; rebar likewise [READ src/vega4d/scenes/geometry.py:157]. Fastsim uses the same lookup: `material_fn` injected [READ src/vega4d/fastsim/transport.py:14-16], resolved to `scenes.material_ids_at` [READ src/vega4d/fastsim/engine.py:57-67], queried per substep [READ src/vega4d/fastsim/transport.py:421]. Net: Python clips at exactly ±H (inclusive); Geant4 clips at ±(H−0.02 mm) — a 20 µm shell of block material instead of defect material. Tests: Python outside→AIR [READ tests/test_scenes_geometry.py:46]; C++ only tests the *validator* (protrude allowed / entirely-outside rejected) [READ sim/tests/test_scene_and_sampler.cc:174-183]; the `G4IntersectionSolid` clip itself needs Geant4 and has no test. Both the clip block and the validator relaxation are uncommitted hunks (`git diff -U0`: `@@ -196,0 +198,19 @@`, `@@ -329,0 +330,4 @@`). |
| 5 | Test running the validator over all 3,600 scenes | **Absent** | `test_full_campaign_manifest_loads` [READ tests/test_aws_submit.py:65-70] is `skipif` on `data_full/scenes/campaign_manifest.json` (present, so the skip condition is false here) but only asserts `len == 3600`; `load_manifest` checks `p.exists()` only [READ aws/submit_campaign.py:156]. The only test that validates scene *contents* is on 2×3 = 6 generated scenes [READ tests/test_scenes_trajectories_cli.py:179], [READ tests/test_scenes_trajectories_cli.py:195]. `scripts/validate_scenes.sh` absent [RAN] "scripts/validate_scenes.sh does not exist"]. grep `data_full\|3600\|validat` in tests/ → no other hits. |
| 6 | Architecture pinned end to end | **Pinned in scripts, not in Dockerfile/CI (see Task 1)** | `linux/arm64` default + post-build assert [READ scripts/aws_bootstrap.sh:20], [READ scripts/aws_bootstrap.sh:44-46]; Graviton `instanceTypes` [READ scripts/aws_batch_setup.sh:155]; config comment [READ aws/aws_config.yaml:19-20]. Dockerfile has `--platform` only in a usage comment [READ docker/Dockerfile:8] and plain `FROM ubuntu:22.04` [READ docker/Dockerfile:25]; CI `docker-build` passes no platform on `ubuntu-latest` [READ .github/workflows/ci.yml:63-80] (amd64 runner: external knowledge, not verifiable from the repo). `docs/BUILD.md:10` builds without `--platform` vs `docker/README.md:17` with it (disagreement). Job definition carries only `platformCapabilities: ["EC2"]` [READ aws/submit_campaign.py:254]. |
| 7 | One region in scripts and config (see Task 4) | **One source of truth, three hard-coded leftovers (four counting the test fixture `tests/test_aws_submit.py:44`)** | `region: us-east-1` [READ aws/aws_config.yaml:10]; scripts read the YAML and refuse a mismatch [READ scripts/aws_bootstrap.sh:17-23], [READ scripts/aws_batch_setup.sh:37-46]; submit sets `AWS_DEFAULT_REGION`/`AWS_REGION` from cfg [READ aws/submit_campaign.py:221-222] and the session region [READ aws/submit_campaign.py:430]; fetch likewise [READ aws/fetch_results.py:62]. Hard-coded `us-east-1` remains in [READ aws/README.md:48] (sed example), [READ docker/README.md:90], and the placeholder image URI [READ aws/aws_config.yaml:21]. |
| 8 | `evaluateOnExit` Spot-only retries | **Done** | `[{"onStatusReason": "Host EC2*", "action": "RETRY"}, {"onReason": "*", "action": "EXIT"}]`, `attempts = retries (3)` [READ aws/submit_campaign.py:244-250], [READ aws/aws_config.yaml:28]. Test `test_job_definition_has_timeout_and_spot_only_retry` asserts `rules[0]` exactly and `rules[-1]["action"] == "EXIT"` [READ tests/test_aws_submit.py:87-94]. Matches [RAN] dry-run payload. |
| 9 | Completeness check of returned windows | **Done (local path only)** | `check_completeness` requires each task's hits+meta pair and `n_primaries == nmuons`, writes `missing_tasks.json` [READ aws/fetch_results.py:146-166]; wired in `verify` [READ aws/fetch_results.py:219-221]; task manifest auto-discovered from S3 or `--tasks` [READ aws/fetch_results.py:283-288]. Test `test_completeness_reports_missing_and_short_tasks` [READ tests/test_aws_fetch.py:28-37]. No consumer of `missing_tasks.json` exists (grep → only writer, test, runbook); `submit_campaign.py` has no re-submit-from-file option [READ aws/submit_campaign.py:345-370]. |
| 10 | Job timeout | **Done** | `timeout.attemptDurationSeconds = timeout_seconds (7200)` [READ aws/submit_campaign.py:253], [READ aws/aws_config.yaml:30]. Test asserts only `> 0`, not the value [READ tests/test_aws_submit.py:90]. |

Substitute for the absent validator run (item 5): the audit executed the repo's own validators over all 3,600 scenes, see §0 "Scene validation by substitute" [RAN]: Python 3,600 ok; C++ working tree 3,600 ok; C++ committed HEAD 3,536 ok / 64 rejected.

### 7.2 Automated tests over the AWS/Docker path

| File | Test (name:line) | Asserts | Mocked / faked |
|---|---|---|---|
| tests/test_aws_submit.py | `test_load_manifest_reads_genscenes_layout`:51 | 8 scenes from demo manifest, files exist, first id | Module loaded via `importlib` [READ tests/test_aws_submit.py:19-24]; **real** `vega4d-genscenes` run on `configs/campaign_demo.yaml` [READ tests/test_aws_submit.py:33-38] |
| | `test_limit_trajectories_slices_pilot`:59 | first-trajectory slice ids | same |
| | `test_full_campaign_manifest_loads`:67 | `len == 3600` | `skipif` without data_full [READ tests/test_aws_submit.py:65]; existence only |
| | `test_tasks_seeds_unique_and_array_chunking`:73 | 14400 tasks, unique seeds, chunks [10000, 4400], offsets, `["batch"]` | pure functions; config from `aws_config.yaml` with placeholders [READ tests/test_aws_submit.py:41-48] |
| | `test_job_definition_has_timeout_and_spot_only_retry`:87 | timeout >0, retry rules, command `single` | pure |
| | `test_dry_run_on_genscenes_manifest`:97 | rc 0, "DRY RUN", array size | `--dry-run` only |
| | `test_placeholder_account_aborts_before_any_aws_import`:107 | `SystemExit` mentions "placeholder" | `sys.modules["boto3"] = None` [READ tests/test_aws_submit.py:108] |
| tests/test_aws_fetch.py | `test_completeness_reports_missing_and_short_tasks`:28 | rc 2 with missing+short, `missing_tasks.json` windows [1,2], rc 0 on complete subset | local dir only; `download()`, `load_tasks(s3://)`, `latest_tasks_s3()` [READ aws/fetch_results.py:54-84], [READ aws/fetch_results.py:118-123], [READ aws/fetch_results.py:132-143] untested |
| tests/test_entrypoint_sh.py | `test_single_mode_uploads_hits_and_meta_without_stdout_leak`:63 | rc 0, hits+meta "uploaded", meta values, empty stdout | fake `vega4d_sim` [READ tests/test_entrypoint_sh.py:19-31], fake s3util via `VEGA4D_S3UTIL` [READ tests/test_entrypoint_sh.py:33-40], [READ tests/test_entrypoint_sh.py:55]; host `bash`, no geant4.sh (warning branch [READ docker/entrypoint.sh:79]) |
| | `test_batch_mode_selects_task_by_array_index_plus_offset`:74 | task index 1+1 → window 2, seed 1002 | same fakes; local tasks.json |
| | `test_engine_failure_propagates_and_uploads_nothing`:88 | rc ≠ 0, "vega4d_sim failed", no results dir | fake exits before writing output |

Never executed by any test: `sync_scenes` [READ aws/submit_campaign.py:300], `preflight` [READ aws/submit_campaign.py:317], and the boto3 Batch-client calls inside `main()` — `batch.register_job_definition(**job_def)` [READ aws/submit_campaign.py:448] and `batch.submit_job(**sub)` [READ aws/submit_campaign.py:455]; `docker/s3util.py`; Dockerfile.

**CI** [READ .github/workflows/ci.yml:9-12]: triggers on `push: branches: [main]` and `pull_request`. Jobs: `python` — pytest on 3.10/3.11, `ubuntu-latest` [READ .github/workflows/ci.yml:19-35]; `cpp-lite` — `scripts/test_cpp.sh` if present, `ubuntu-latest` [READ .github/workflows/ci.yml:37-52]; `docker-build` — `--target appbuild`, `push: false`, only `github.ref == 'refs/heads/main'`, `ubuntu-latest`, 350 min [READ .github/workflows/ci.yml:63-80]. The repo branch is `master` [RAN] "branch master"] and `git remote -v` (read-only) prints nothing → no evidence CI has ever run; on `master` the `docker-build` gate can never be true. The `docker-build` job also lacks `docker/g4data/` tarballs, which the Dockerfile requires [READ docker/Dockerfile:64-70].

### 7.3 Never-exercised list

| Path | Evidence that would show it ran | What exists |
|---|---|---|
| C++ against a real Geant4 build | `sim/build/` with `CMakeCache.txt`, a `vega4d_sim` binary, a hits file with `engine: geant4` | `find` → only `sim/build-tests/` containing `test_scene_and_sampler` (dated 14 Nov 13:53, i.e. the orchestrator's g++ run; `BUILD_DIR` [READ scripts/test_cpp.sh:12]); no `CMakeCache.txt`/`vega4d_sim` anywhere outside .venv. Docs state it explicitly: "Step 4 is the first time the Geant4 C++ compiles" [READ docs/CAMPAIGN_RUNBOOK.md:7-8], "the C++ has never met a real Geant4 build" [READ docs/CAMPAIGN_RUNBOOK.md:55]. [RAN] "ALL TESTS PASSED (184368 checks)"] covers only the Geant4-free units. |
| Docker image build | tarballs in `docker/g4data/`, a local image, a recorded digest / `arm64-<sha>` URI in `aws_config.yaml` | `docker/g4data/` holds only a 0-byte `.gitkeep` (`ls -la`); the build would stop at the dataset check [READ docker/Dockerfile:69-70]; `scripts/fetch_g4data.sh` is listed in the Dockerfile header [READ docker/Dockerfile:7] but nothing downloaded. [RAN] "NO vega4d image exists locally"]. grep `sha256`/`@sha256` → none; `ecr_image` is still the placeholder `123456789012...:latest` [READ aws/aws_config.yaml:21]; `DIGEST` is only echoed at push time [READ scripts/aws_bootstrap.sh:61]. `docker/g4data/`, `docker/g4datasets.txt`, `scripts/fetch_g4data.sh` are untracked (git status). |
| Batch submission (non-dry-run) | job ids, a `tasks-<sha12>.json`, CloudWatch excerpts, `data_full/hits_pilot/` | grep `jobId` → only CLI placeholders [READ aws/README.md:127-128]; `job_ids` are printed to stdout, never persisted [READ aws/submit_campaign.py:460-462]; placeholder guard would abort a real run [READ aws/submit_campaign.py:424-427]; runbook pilot §6 outputs (`data_full/hits_pilot`) absent (`ls data_full` → `scenes` only). [RAN] dry-runs only. |
| Fetch / repair against real S3 | downloaded `hits_*.csv.gz` + `.meta.json`, `missing_tasks.json`, `data/hits` | `find` for `hits_*.csv.gz`, `*.meta.json`, `tasks-*.json`, `missing_tasks.json`, `*.log` (excl. .venv, data_full) → none; `data/` absent (`.gitignore` ignores it [READ .gitignore:39]); `data_full/` contains only `scenes/`; runbook smoke gate output `data_full/hits_smoke/` [READ docs/CAMPAIGN_RUNBOOK.md:57-64] absent. The "repair" half has no code: nothing reads `missing_tasks.json` (grep). |

Skipped/mocked summary: one conditional skip [READ tests/test_aws_submit.py:65] (not skipped here since data_full exists); no `xfail`; all AWS/Docker tests are fully faked (fake engine, fake s3util, `boto3` blocked) — see 7.2.


---

## 8. Questions for the authors

Every `[UNKNOWN]` raised in Sections 0 to 7, merged where several sections asked the same thing. One line each.

**Patch history and tests**
1. Were the 2026-09-22 and 2026-10-20 patches applied as discrete changes? The tree has one commit (2026-09-07) and two mtime clusters (Sep 7 GT-v2 work; Oct 23-24 AWS/Docker/C++ work). Is there a patch file or a second clone elsewhere?
2. Where do the expected test counts 122 (October in) / 100 (September only) come from? The tree collects 111 (106 `def test_` plus a 6-way parametrize).
3. Does `scripts/test_cpp.sh` compile warning-free under GCC 13 with `-Werror`? Only Apple clang 17 was run here; CI uses `ubuntu-latest`.
4. Has CI ever executed? The repo has no git remote, the branch is `master`, and `.github/workflows/ci.yml` triggers on `main`.

**Architecture and image**
5. Has the current (uncommitted, COPY-from-context) Dockerfile ever been built to completion on any host? No image, digest or `arm64-<sha>` URI is recorded anywhere.
6. On which host will the production image be built: Apple Silicon natively, or an x86 host under QEMU emulation of the Geant4 compile?
7. What architecture and tags does the `vega4d` image in ECR present today, if one was ever pushed?
8. Does AWS Batch pick the arm64 ECS-optimized AMI automatically for a managed CE whose `instanceTypes` are c7g/m7g/c6g/m6g with no `ec2Configuration`, or should `imageType` be set explicitly? Which AMI and root-volume size result, and does it hold a ~7 GB image?
9. Was the ECR repository created with tag immutability by other means, given `scripts/aws_bootstrap.sh` does not pass `--image-tag-mutability`?
10. Is the CI `docker-build` job intended to produce an amd64 image (`ubuntu-latest`, no `--platform`) while production is arm64, and how would `docker/g4data/*.tar.gz` be supplied to that runner?
11. Why is Geant4 built with `GEANT4_BUILD_MULTITHREADED=ON` when `sim/main.cc` hard-codes `SerialOnly` and the job definition gives 1 vCPU? Is MT intended for a future mode, or vestigial? Does the installed `Geant4_USE_FILE` inject `G4MULTITHREADED`?

**Geant4 engine behaviour (needs a real build to answer)**
12. What exit status does `vega4d_sim` return when Geant4 raises `G4Exception(FatalException)` (for example an unwritable `--out`), or when `BeamOn` aborts a run? Can `main.cc` reach `return 0` with a truncated run that `fetch_results.py` would then classify as "short"?
13. Which production cut and EM constructor are in effect in the Geant4 11.2.2 build, given the project sets none?
14. Does Geant4 fail loudly on a fully hollowed-out boolean defect solid, as `sim/README.md` asserts?
15. What is the start-up cost of `checkOverlaps=true` for 49 bars × N segments plus carved defects per task, and what is peak RSS of a 20k-muon window on arm64 (is 2048 MiB enough)?
16. What is the measured Geant4 throughput (muons/s/core) for the 0.2 to 500 GeV Gaisser spectrum with FTFP_BERT on Graviton? Every budget in the repo assumes 25.
17. Does the vendored `json.hpp` match the SHA-256 in `sim/vendor/README.md`? (No hashing was run.)

**Scene contract**
18. Does CONTRACTS.md §3 permit a defect AABB to protrude beyond a block face (as the working-tree C++ now allows and clips) or require it inside (as the committed HEAD rejected and as the comment at `sim/src/DetectorConstruction.cc:198` still says)? Should the Python model enforce either rule?
19. Is the Docker image for AWS built from the working tree or from committed HEAD? If HEAD, the cloud `vega4d_sim` still carries the strict "bounding box extends outside the block" rule.
20. Resolved during the audit: 64 of the 3,600 `data_full` scenes (32 on x, 18 on y, 14 on z) fail the committed HEAD rule "bounding box extends outside the block" and pass the working-tree rule `[RAN]`. Are these 64 the "64-scene problem" the brief refers to, and were they the trigger for relaxing the rule rather than regenerating the scenes?
21. Is the C++ prefix test `rfind("0.1.", 0)` meant to accept any patch version, matching Python's "patch may differ" policy, or should it be an exact match? Note `"0.1"` without a patch passes Python and fails C++.
22. Is `block_half_mm != 500` ever meant to be valid? The schema allows it, C++ partitions on it, Python partitions on a hard-coded 500, and the voxel grid assumes 500.
23. Is `world.moisture_saturation` required (C++) or optional with default 0.0 (schema, Python)? Is the 0.5 saturation threshold for CONCRETE → CONCRETE_WET a contract rule or a `sim/`-only decision?
24. Was the 0.02 mm clip inset (`kCarveEpsMm`) versus Python's exact `±block_half_mm` boundary deliberately accepted as equivalent, and does the planned three-way closure carry a tolerance that covers it?
25. Does the CONTRACTS.md §3 example JSON load through the C++ parser? No C++ test loads it.
26. Two semantic changes (GT-v2 labelling, defect protrusion) were made without a `schema_version` bump, although CONTRACTS.md says any change requires one. Intentional?

**Hits contract and science sufficiency**
27. What exactly do WP1.4 and WP1.5 require? They are not defined anywhere in the repo.
28. Is a `schema_version` bump planned to add creation-vertex / creator-process columns and a per-event summary (generated, stopped, exited) so per-material secondary yields and absorption closure are possible from the Geant4 output? Today neither is recorded.
29. For WP1.5, does "absorbed" mean muons ranging out inside the block, or also muons leaving through the block sides or outside the lower planes' acceptance? fastsim counts the latter; Geant4 counts nothing.
30. Should the C++ meta `seed` (the CLI seed: `S+w` in entrypoint pipeline mode, `base_seed + task index` in Batch mode) and the fastsim meta `seed` (base seed, window mixed into the RNG key) agree in meaning? Should `n_primaries` mean requested (fastsim) or processed (Geant4)?
31. Is a header / column-count check expected before featurize? No test compares `kHitsCsvHeader` with `HIT_COLUMNS`, and `load_hits` does not check columns.
32. The Geant4 planes are 0.1 mm of AIR (`sim/src/DetectorConstruction.cc:233-244`) while fastsim writes a fixed 0.02 MeV per primary: is `edep_MeV` from the two engines meant to be comparable at all, and are the two edep-derived feature channels expected to differ between engines?
33. Is the 60 bytes/muon hits-size heuristic in `scripts/estimate_campaign.py` measured or guessed?

**Campaign orchestration**
34. Which file is authoritative for windows K and muons N: `configs/campaign_full.yaml` (not read by the submitter) or the `campaign:` block of `aws/aws_config.yaml` (read by the submitter)? Should the submitter cross-check `campaign.name` against `campaign_manifest.json`?
35. How are tasks listed in `<dest>/missing_tasks.json` meant to be resubmitted? Nothing in the repo reads that file; is a hand `aws batch submit-job --parameters` with the `single` command intended, or a submitter flag?
36. Which pilot is intended: 20 trajectories × 5,000 muons (docs/AWS.md, aws/README.md) or 4 trajectories × 20,000 muons (docs/CAMPAIGN_RUNBOOK.md)? Is a kind-balanced gold slice (one trajectory per kind) wanted, given `--limit-trajectories` takes the first N and so covers only four of six kinds?
37. How is a 500k-muon calibration window supposed to run under the fixed 7200 s attempt cap (20,000 s at 25 muons/s)? A different `timeout_seconds`, or more, smaller windows?
38. Is the retry count intended to be 3 attempts (config, builder) or 2 re-runs (aws/README.md)? Is the allocation strategy `SPOT_CAPACITY_OPTIMIZED` (script) or `SPOT_PRICE_CAPACITY_OPTIMIZED` (README)? Is the CE named `vega4d-ce` (script) or `vega4d-spot-ce` (README)?
39. When a child hits `attemptDurationSeconds` or is OOM-killed, does the `onReason "*"` EXIT rule match, or can the job fall through and be retried up to 3 × 2 h?
40. Is the 10,000-child `ARRAY_MAX` the current Batch limit for this account, and are 14,400 near-concurrent children compatible with the account's job and array quotas?
41. What is the full-campaign tasks manifest size that every batch child downloads, and was the per-child download cost considered? Is boto3's default retry mode adequate for ~14,400 children hitting S3?
42. Is `AWS_BATCH_JOB_ARRAY_INDEX` unset for a size-1 plain job, so the `VEGA4D_TASK_INDEX=0` fallback is exercised?
43. Is it intended that `vega4d-featurize` silently substitutes all-zero ground truth when `<scene_id>_gt.npz` is missing, rather than failing?

**Region, account and placeholders**
44. Does the target region offer Spot capacity for c7g/m7g/c6g/m6g, and what is the account's actual Spot vCPU quota (L-34B43A08) there? The runbook assumes 32; the script defaults `maxvCpus` to 256.
45. In which region was the $30 / 4.5 M-muon anchor measured, and does the $0.015/vCPU-h default hold in the target region? Which full-campaign cost do the authors believe: ~$72 to $150 (estimator, runbook) or $500 to $2,000 (README, docs/AWS.md)? They differ by 10 to 25×.
46. Does a real (non-placeholder) `aws_config.yaml` exist outside the repo, or has a campaign never been submitted?
47. Does the `vega4d-admin` IAM user in the runbook exist, which statements of `iam_policy_min.json` are attached to it, and what extra permissions were granted to run the setup and bootstrap scripts (they call IAM, EC2, Service Quotas, Batch and S3 create actions that the "minimum" policy does not contain)?
48. Is `sts:GetCallerIdentity` (called by the submitter's preflight) relied on as needing no IAM permission, or should it be in the policy?
49. Is the `ecs-tasks.amazonaws.com` trust policy for `vega4d-batch-job-role` the one validated for EC2 (non-Fargate) Batch jobs in this account?
50. Is the bucket name `vega4d-campaigns` available in the target account? `head-bucket` also fails with 403 for a bucket owned by someone else, and the script then tries to create it.
51. Does boto3's S3 client with `region_name=cfg["region"]` transparently redirect when the bucket lives in another region, or would a mismatch fail only at runtime inside the containers? Would the ECS agent populate `AWS_REGION` if the job-definition env were omitted?
52. If the account has several VPCs in the target region, is `SecurityGroups[0]` with `group-name=default` guaranteed to belong to the default VPC whose subnets were selected?
53. Is the dry run intentionally allowed to pass with the placeholder account id (locked in by a test), or should it warn? Should an absent `batch.job_role_arn` and a `:latest` `ecr_image` be refused at submit time?
54. Is the submitting-user policy meant to be attached only by hand via the README sed recipe (which hard-codes `vega4d-campaigns` and `us-east-1` regardless of the YAML), and has that been done?
55. Does the intended order of operations follow the runbook (`aws_batch_setup.sh`, then `aws_bootstrap.sh`) or aws/README.md and docs/AWS.md (image first)?

**Container test mode**
56. Is `vega4d-entrypoint test` (pytest inside the image) expected to pass at all? `tests/test_entrypoint_sh.py` needs `/app/docker/entrypoint.sh`, which the runtime stage does not copy, and `.dockerignore` excludes `data*/`, `*.npz` and `*.csv.gz`; do the other 108 tests need any of those files?
