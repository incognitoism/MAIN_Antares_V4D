#!/usr/bin/env bash
# One-command build + push of the Vega-4D image to ECR (linux/arm64), ready for AWS Batch.
#
# Usage:
#   bash scripts/aws_bootstrap.sh [region] [repo-name]
# Region precedence: argument > aws/aws_config.yaml `region:` > AWS CLI default
# (an argument that disagrees with the YAML is an error — submit uses the YAML).
# Architecture: VEGA4D_ARCH, else batch.image_arch in the YAML, else arm64; it MUST
# match the compute environment scripts/aws_batch_setup.sh creates (same variable).
# VEGA4D_PLATFORM overrides the docker platform string (default linux/<arch>).
#
# Prereqs: docker running with >= 30 GB free build scratch, AWS CLI v2 authenticated.
# After this script: put the printed <sha> image URI into aws/aws_config.yaml
# (ecr_image:) — the immutable tag, not :latest — then dry-run the submitter.
set -euo pipefail

CFG="aws/aws_config.yaml"
CFG_REGION=$(python3 -c "import yaml; print(yaml.safe_load(open('$CFG')).get('region') or '')" 2>/dev/null || true)
REGION="${1:-${CFG_REGION:-$(aws configure get region 2>/dev/null || true)}}"
REPO="${2:-vega4d}"
WANT_ARCH="${VEGA4D_ARCH:-$(python3 -c "import yaml; print(yaml.safe_load(open('$CFG'))['batch'].get('image_arch') or 'arm64')" 2>/dev/null || echo arm64)}"
case "$WANT_ARCH" in arm64|amd64) ;; *) echo "VEGA4D_ARCH / batch.image_arch must be arm64 or amd64"; exit 1 ;; esac
PLATFORM="${VEGA4D_PLATFORM:-linux/${WANT_ARCH}}"
HOST_ARCH="$(docker version --format '{{.Server.Arch}}' 2>/dev/null || uname -m)"
case "$HOST_ARCH" in aarch64) HOST_ARCH=arm64 ;; x86_64) HOST_ARCH=amd64 ;; esac
if [ "$HOST_ARCH" != "$WANT_ARCH" ]; then
  echo "WARNING: building a linux/$WANT_ARCH image on a $HOST_ARCH docker host — Geant4 under emulation"
  echo "         takes many hours. Build on a native host instead (docs/AWS_LAUNCH_RUNBOOK.md)."
fi
# Geant4 from source needs ~30 GB of scratch inside the Docker VM/daemon.
FREE_GB=$(df -Pk "${DOCKER_DATA_ROOT:-/var/lib/docker}" 2>/dev/null | awk 'NR==2{printf "%d", $4/1024/1024}' || echo "")
if [ -n "$FREE_GB" ] && [ "$FREE_GB" -lt 30 ]; then
  echo "WARNING: only ${FREE_GB} GB free for Docker; the Geant4 build needs ~30 GB (docker system prune -af, or use an EC2 builder)"
fi
[ -n "$REGION" ] || { echo "No region: pass one, set 'region:' in $CFG, or run 'aws configure'"; exit 1; }
if [ -n "$CFG_REGION" ] && [ "$REGION" != "$CFG_REGION" ]; then
  echo "ERROR: region '$REGION' disagrees with $CFG region: '$CFG_REGION'"; exit 1
fi

ACCOUNT=$(aws sts get-caller-identity --query Account --output text --region "$REGION")
URI="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${REPO}"

echo "==> ECR repo ${URI}"
aws ecr describe-repositories --repository-names "$REPO" --region "$REGION" >/dev/null 2>&1 \
  || aws ecr create-repository --repository-name "$REPO" --region "$REGION" \
       --image-scanning-configuration scanOnPush=true >/dev/null

echo "==> docker login"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"

echo "==> Geant4 datasets (host-side, resumable; skipped when already verified)"
bash scripts/fetch_g4data.sh

echo "==> build ${PLATFORM} (Geant4 from source: expect 10-60 min on first build, ~30 GB scratch)"
docker build --platform "$PLATFORM" -f docker/Dockerfile -t "${REPO}:latest" .

ARCH=$(docker image inspect --format '{{.Architecture}}' "${REPO}:latest")
case "$PLATFORM" in
  *"$ARCH"*) ;;
  *) echo "ERROR: built image architecture '$ARCH' does not match requested $PLATFORM"; exit 1;;
esac

GIT_SHA=$(git rev-parse --short HEAD 2>/dev/null || echo dev)
if ! git diff --quiet HEAD 2>/dev/null || [ -n "$(git ls-files --others --exclude-standard 2>/dev/null | head -1)" ]; then
  GIT_SHA="${GIT_SHA}-dirty"
  echo "NOTE: working tree has uncommitted/untracked files; tag marked -dirty (commit for clean provenance)"
fi
TAG="${GIT_SHA}"
docker tag "${REPO}:latest" "${URI}:latest"
docker tag "${REPO}:latest" "${URI}:${TAG}"

echo "==> push"
docker push "${URI}:latest"
docker push "${URI}:${TAG}"
DIGEST=$(aws ecr describe-images --region "$REGION" --repository-name "$REPO" \
           --image-ids imageTag="$TAG" --query 'imageDetails[0].imageDigest' --output text 2>/dev/null || echo unknown)

echo ""
echo "Image pushed:"
echo "  ${URI}:${TAG}    (digest ${DIGEST})"
echo "  ${URI}:latest"
echo ""
echo "Next:"
echo "  1. Pin the campaign to this build in aws/aws_config.yaml:"
echo "       ecr_image: \"${URI}:${TAG}\""
echo "  2. Local smoke test (MANDATORY GATE, docs/CAMPAIGN_RUNBOOK.md §4):"
echo "       mkdir -p data_full/hits_smoke && time docker run --rm -v \$PWD/data_full:/data ${REPO}:latest \\"
echo "         sim --scene /data/scenes/traj_0001_t00.json --out /data/hits_smoke/smoke.csv.gz --nmuons 5000 --seed 1"
echo "  3. Dry-run the submitter:"
echo "       python3 aws/submit_campaign.py --config aws/aws_config.yaml --manifest data_full/scenes/campaign_manifest.json --dry-run"
