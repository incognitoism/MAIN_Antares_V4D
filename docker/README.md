# Vega-4D Docker image

One image contains everything needed for the Geant4 leg of the pipeline:
Geant4 11.3.2 (multithreaded, GDML off, no GUI) with its physics datasets, the
`vega4d_sim` binary built from `sim/`, and the `vega4d` Python package with its
CLIs (`vega4d-genscenes`, `vega4d-simulate`, `vega4d-featurize`) plus the test
suite. The same image runs locally and on AWS Batch (see `aws/README.md`).

## Build

From the **repository root** (the build context must be the repo root — the
Dockerfile copies `sim/`, `src/`, `configs/`, `schemas/`, `tests/`,
`pyproject.toml`, `README.md`, `CONTRACTS.md`):

```bash
bash scripts/fetch_g4data.sh      # once: ~2.5 GB of Geant4 datasets -> docker/g4data/ (resumable, MD5-checked)
docker build --platform linux/arm64 -f docker/Dockerfile -t vega4d:latest .
```

Be warned:

- **Build time ~30–60 minutes** on a modern 8–16 core machine (the `g4build`
  stage compiles Geant4 from source); multiple hours on a 2-core laptop or CI
  runner. Subsequent builds reuse the cached Geant4 layer as long as
  `docker/Dockerfile`'s first stage is unchanged.
- **Image size ~6–8 GB**, dominated by the Geant4 physics datasets
  (`docker/g4datasets.txt`; the tarballs live in `docker/g4data/`, fetched
  on the host by `scripts/fetch_g4data.sh` — never committed). Make sure the
  Docker VM/daemon has ≥ 30 GB of scratch disk.
- The build downloads only the Geant4 source from CERN GitLab (GitHub mirror
  as fallback); the datasets are copied from the build context.

Build stages (`--target` works for each):

| stage      | contents                                            |
|------------|-----------------------------------------------------|
| `g4build`  | Geant4 11.3.2 compiled + datasets in `/opt/geant4`  |
| `appbuild` | + `vega4d_sim` compiled against it                  |
| `runtime`  | slim final image (libs + data only, no headers)     |

## Run

The container entrypoint is `docker/entrypoint.sh`; `WORKDIR` is `/work`, so
mount your data directory there and use relative paths.

```bash
# Show modes
docker run --rm vega4d:latest help

# 1) Full per-scene pipeline: K windows of N muons, then featurize.
#    Writes hits_{scene_id}_w{www}.csv.gz (+ .meta.json) per CONTRACTS.md §6.
docker run --rm -v "$PWD/data:/work/data" vega4d:latest \
  pipeline --scene data/scenes/traj_0001_t05.json --out data/hits \
  --nmuons 20000 --windows 4 --seed 42 --featurize

# 2) Raw engine passthrough (exact vega4d_sim CLI, CONTRACTS.md §10)
docker run --rm -v "$PWD/data:/work/data" vega4d:latest \
  sim --scene data/scenes/traj_0001_t05.json \
      --out data/hits/hits_traj_0001_t05_w000.csv.gz \
      --nmuons 5000 --seed 7 --generator gaisser_plane

# 3) Run the bundled test suite inside the image
docker run --rm vega4d:latest test

# 4) Fast-engine pipeline entirely inside the container (no Geant4 involved)
docker run --rm -v "$PWD/data:/work/data" vega4d:latest shell -c \
  "vega4d-genscenes --config /app/configs/campaign_demo.yaml --out data/scenes \
   && vega4d-simulate --engine fastsim --scenes data/scenes --out data/hits \
   && vega4d-featurize --scenes data/scenes --hits data/hits --out data/datasets"

# 5) Debug shell (Geant4 env + G4*DATA variables already sourced)
docker run --rm -it -v "$PWD/data:/work/data" vega4d:latest shell
```

Notes:

- Written files belong to root by default; add `--user "$(id -u):$(id -g)"` on
  Linux hosts if that bothers you.
- The entrypoint sources `/opt/geant4/bin/geant4.sh` at startup, which exports
  all `G4*DATA` dataset variables — you never set them by hand.
- Determinism: same `--seed` ⇒ same output (the pipeline mode uses
  `seed + window` per window).
- The `single` and `batch` modes are the AWS Batch entrypoints (S3 in/out);
  they need AWS credentials (a Batch job role, or `-e AWS_*` variables when
  testing locally). See `aws/README.md`.

## Push to ECR (for AWS Batch)

```bash
AWS_ACCOUNT=123456789012 AWS_REGION=us-east-1
aws ecr create-repository --repository-name vega4d --region "$AWS_REGION" || true
aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "$AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com"
docker tag vega4d:latest "$AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/vega4d:latest"
docker push "$AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/vega4d:latest"
```

Then follow `aws/README.md` for the Batch compute environment, queue, and
campaign submission.
