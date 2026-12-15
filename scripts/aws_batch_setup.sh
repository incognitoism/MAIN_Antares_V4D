#!/usr/bin/env bash
# One-shot AWS Batch environment for Vega-4D campaigns (EC2 Spot, Graviton/arm64).
#
# Usage:
#   bash scripts/aws_batch_setup.sh --dry-run          # print what would run
#   bash scripts/aws_batch_setup.sh [region] [maxvcpus]
#
# Region precedence: explicit argument > aws/aws_config.yaml `region:` > AWS CLI
# default. aws/submit_campaign.py uses the YAML region, so the script refuses to
# run if an explicit argument disagrees with it (no split-brain deployments).
#
# Creates (idempotent — skips anything that already exists):
#   * S3 bucket, public access blocked   (name from aws/aws_config.yaml s3.bucket)
#   * IAM ecsInstanceRole + profile       (managed policy AmazonEC2ContainerServiceforEC2Role:
#                                          ECR pull + CloudWatch Logs for the instances)
#   * IAM vega4d-batch-job-role           (the two S3 statements of aws/iam_policy_min.json
#                                          rendered by aws/render_iam_policy.py --for job-role)
#   * Batch compute environment           (MANAGED / SPOT / SPOT_CAPACITY_OPTIMIZED,
#                                          Graviton c7g/m7g/c6g/m6g by default, min 0, max $MAXVCPUS)
#   * Batch job queue                     (name from aws/aws_config.yaml batch.job_queue)
#
# ARCHITECTURE: VEGA4D_ARCH, else batch.image_arch in aws/aws_config.yaml, else
# arm64 (Graviton), because scripts/aws_bootstrap.sh builds the image for the
# same value. amd64 selects c7a/m7a/c6i/m6i/c7i/c5/m5. Image and instance types
# MUST match or every child fails with "exec format error"; aws/submit_campaign.py
# checks this again before submitting.
#
# Prereqs: AWS CLI v2 authenticated as a scoped IAM identity (not root — see
# docs/CAMPAIGN_RUNBOOK.md §1), a default VPC in the region. Batch's service-linked
# role is created automatically by AWS on first use, so no serviceRole is passed.
set -euo pipefail

DRY=0
if [ "${1:-}" = "--dry-run" ]; then DRY=1; shift; fi

CFG="aws/aws_config.yaml"
[ -f "$CFG" ] || { echo "run from the repository root ($CFG not found)"; exit 1; }
cfgval() { python3 -c "import yaml,sys; c=yaml.safe_load(open('$CFG')); print(eval('c'+sys.argv[1]) or '')" "$1"; }
CFG_REGION=$(cfgval "['region']")
BUCKET=$(cfgval "['s3']['bucket']")
QUEUE=$(cfgval "['batch']['job_queue']")
CLI_REGION=$(aws configure get region 2>/dev/null || true)
CFG_ARCH=$(python3 -c "import yaml; print(yaml.safe_load(open('$CFG'))['batch'].get('image_arch') or 'arm64')" 2>/dev/null || echo arm64)
ARCH="${VEGA4D_ARCH:-$CFG_ARCH}"
case "$ARCH" in
  arm64) INSTANCE_TYPES="c7g,m7g,c6g,m6g" ;;
  amd64) INSTANCE_TYPES="c7a,m7a,c6i,m6i,c7i,c5,m5" ;;
  *) echo "VEGA4D_ARCH / batch.image_arch must be arm64 or amd64"; exit 1 ;;
esac

REGION="${1:-${CFG_REGION:-$CLI_REGION}}"
MAXVCPUS="${2:-256}"
[ -n "$REGION" ] || { echo "No region: pass one, set 'region:' in $CFG, or run 'aws configure'"; exit 1; }
if [ -n "$CFG_REGION" ] && [ "$REGION" != "$CFG_REGION" ]; then
  echo "ERROR: region '$REGION' disagrees with $CFG region: '$CFG_REGION' (submit_campaign.py uses the YAML). Fix one of them."
  exit 1
fi
[ -z "$CLI_REGION" ] || [ "$CLI_REGION" = "$REGION" ] || \
  echo "NOTE: AWS CLI default region is '$CLI_REGION'; every call below passes --region $REGION explicitly."
export AWS_DEFAULT_REGION="$REGION"

# Refuse to create anything from placeholder values. Only the bucket name and the
# image region are checked here: ecr_image and batch.job_role_arn are filled in
# AFTER this script and scripts/aws_bootstrap.sh have printed them.
case "$BUCKET" in
  *123456789012*|*YOUR_*|"")
    echo "ERROR: s3.bucket in $CFG is still a placeholder ('$BUCKET'). Bucket names are global:"
    echo "       set it to e.g. vega4d-campaigns-<your 12-digit account id> first."; exit 1 ;;
esac
IMAGE=$(cfgval "['ecr_image']")
case "$IMAGE" in
  *123456789012*|"") ;;                                   # not built yet
  *".dkr.ecr.${REGION}.amazonaws.com/"*) ;;
  *) echo "ERROR: ecr_image '$IMAGE' is not in region $REGION (ECR repositories are regional)"; exit 1 ;;
esac

IDENTITY=$(aws sts get-caller-identity --output json)
ACCOUNT=$(printf '%s' "$IDENTITY" | python3 -c "import json,sys; print(json.load(sys.stdin)['Account'])")
CALLER_ARN=$(printf '%s' "$IDENTITY" | python3 -c "import json,sys; print(json.load(sys.stdin)['Arn'])")
case "$CALLER_ARN" in
  *:root)
    if [ "${VEGA4D_ALLOW_ROOT:-0}" != 1 ]; then
      echo "ERROR: authenticated as the account ROOT user ($CALLER_ARN)."
      echo "       Use a scoped IAM identity (docs/CAMPAIGN_RUNBOOK.md §1), or set VEGA4D_ALLOW_ROOT=1 to override."
      exit 1
    fi
    echo "WARNING: running as root (VEGA4D_ALLOW_ROOT=1)";;
esac

CE="${QUEUE%-queue}-ce"
JOBROLE="vega4d-batch-job-role"

run() { if [ "$DRY" -eq 1 ]; then echo "DRY> $*"; else eval "$*"; fi; }

echo "== account=$ACCOUNT region=$REGION bucket=$BUCKET queue=$QUEUE ce=$CE maxvCpus=$MAXVCPUS arch=$ARCH =="

# --- Spot vCPU quota (L-34B43A08 = all standard Spot instance requests) --------
QUOTA=$(aws service-quotas get-service-quota --region "$REGION" --service-code ec2 --quota-code L-34B43A08 \
          --query 'Quota.Value' --output text 2>/dev/null || echo unknown)
echo "Spot vCPU quota in $REGION: $QUOTA"
if [ "$QUOTA" != unknown ] && python3 -c "import sys; sys.exit(0 if float('$QUOTA') < float('$MAXVCPUS') else 1)"; then
  echo "WARNING: maxvCpus=$MAXVCPUS exceeds the Spot quota ($QUOTA); the compute environment will stall at the quota."
  echo "         Request an increase (1-2 business days), then re-run:"
  echo "         aws service-quotas request-service-quota-increase --region $REGION --service-code ec2 --quota-code L-34B43A08 --desired-value $MAXVCPUS"
fi

# --- S3 bucket -------------------------------------------------------------------
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  echo "s3://$BUCKET exists"
else
  if [ "$REGION" = "us-east-1" ]; then
    run "aws s3api create-bucket --bucket '$BUCKET' --region us-east-1"
  else
    run "aws s3api create-bucket --bucket '$BUCKET' --region '$REGION' --create-bucket-configuration LocationConstraint='$REGION'"
  fi
  run "aws s3api put-public-access-block --bucket '$BUCKET' --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"
fi

# --- IAM instance role (ECR pull + log delivery for the EC2 hosts) ----------------
if aws iam get-role --role-name ecsInstanceRole >/dev/null 2>&1; then
  echo "role ecsInstanceRole exists"
else
  TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
  run "aws iam create-role --role-name ecsInstanceRole --assume-role-policy-document '$TRUST'"
  run "aws iam attach-role-policy --role-name ecsInstanceRole --policy-arn arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceforEC2Role"
fi
if aws iam get-instance-profile --instance-profile-name ecsInstanceRole >/dev/null 2>&1; then
  echo "instance profile exists"
else
  run "aws iam create-instance-profile --instance-profile-name ecsInstanceRole"
  run "aws iam add-role-to-instance-profile --instance-profile-name ecsInstanceRole --role-name ecsInstanceRole"
  [ "$DRY" -eq 1 ] || sleep 15   # IAM propagation before Batch validates the profile
fi
PROFILE_ARN=$(aws iam get-instance-profile --instance-profile-name ecsInstanceRole \
  --query 'InstanceProfile.Arn' --output text 2>/dev/null || echo "arn:aws:iam::${ACCOUNT}:instance-profile/ecsInstanceRole")

# --- IAM job role (S3 access for the containers) ----------------------------------
# Rendered from the template (BUCKET_NAME / REGION_NAME / ACCOUNT_ID); IAM rejects the raw file.
POLICY=$(python3 aws/render_iam_policy.py --bucket "$BUCKET" --region "$REGION" --account "$ACCOUNT" --for job-role \
           | python3 -c "import json,sys; print(json.dumps(json.load(sys.stdin)))")
if aws iam get-role --role-name "$JOBROLE" >/dev/null 2>&1; then
  echo "role $JOBROLE exists"
else
  TRUST_TASKS='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
  run "aws iam create-role --role-name '$JOBROLE' --assume-role-policy-document '$TRUST_TASKS'"
fi
# (re)put the inline policy every run: idempotent, and picks up a bucket rename
run "aws iam put-role-policy --role-name '$JOBROLE' --policy-name vega4d-s3 --policy-document '$POLICY'"
JOBROLE_ARN=$(aws iam get-role --role-name "$JOBROLE" --query 'Role.Arn' --output text 2>/dev/null || echo "arn:aws:iam::${ACCOUNT}:role/$JOBROLE")
echo "job role: $JOBROLE_ARN   <-- put this in aws/aws_config.yaml (batch.job_role_arn)"

# --- default VPC networking -------------------------------------------------------
SUBNETS=$(aws ec2 describe-subnets --region "$REGION" \
  --filters Name=default-for-az,Values=true \
  --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
SG=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters Name=group-name,Values=default \
  --query 'SecurityGroups[0].GroupId' --output text)
[ -n "$SUBNETS" ] && [ "$SUBNETS" != "None" ] || { echo "No default VPC subnets in $REGION — create a VPC first (or pass subnets manually in the CE JSON)"; exit 1; }
echo "subnets: $SUBNETS  sg: $SG"

# --- compute environment ----------------------------------------------------------
CE_STATUS=$(aws batch describe-compute-environments --region "$REGION" \
     --compute-environments "$CE" --query 'computeEnvironments[0].status' --output text 2>/dev/null || echo None)
if [ "$CE_STATUS" != "None" ] && [ -n "$CE_STATUS" ]; then
  echo "compute environment $CE exists ($CE_STATUS)"
else
  CE_JSON=$(python3 - "$MAXVCPUS" "$SUBNETS" "$SG" "$PROFILE_ARN" "$INSTANCE_TYPES" <<'PYEOF'
import json, sys
maxv, subnets, sg, profile, itypes = sys.argv[1:6]
print(json.dumps({"type": "SPOT", "allocationStrategy": "SPOT_CAPACITY_OPTIMIZED",
                  "minvCpus": 0, "maxvCpus": int(maxv),
                  "instanceTypes": [t for t in itypes.split(",") if t],
                  "subnets": [s for s in subnets.split(",") if s],
                  "securityGroupIds": [sg], "instanceRole": profile}))
PYEOF
)
  run "aws batch create-compute-environment --region '$REGION' --compute-environment-name '$CE' --type MANAGED --state ENABLED --compute-resources '$CE_JSON'"
  if [ "$DRY" -eq 0 ]; then
    printf 'waiting for compute environment to become VALID'
    for _ in $(seq 1 60); do
      ST=$(aws batch describe-compute-environments --region "$REGION" --compute-environments "$CE" \
             --query 'computeEnvironments[0].status' --output text 2>/dev/null || echo "")
      [ "$ST" = "VALID" ] && break
      if [ "$ST" = "INVALID" ]; then
        echo; echo "ERROR: compute environment INVALID:"
        aws batch describe-compute-environments --region "$REGION" --compute-environments "$CE" --query 'computeEnvironments[0].statusReason' --output text
        exit 1
      fi
      printf '.'; sleep 5
    done
    echo " ${ST:-timeout}"
    [ "$ST" = "VALID" ] || { echo "ERROR: compute environment not VALID after 5 min"; exit 1; }
  fi
fi

# --- job queue --------------------------------------------------------------------
if aws batch describe-job-queues --region "$REGION" --job-queues "$QUEUE" \
     --query 'jobQueues[0].state' --output text 2>/dev/null | grep -q ENABLED; then
  echo "job queue $QUEUE exists"
else
  run "aws batch create-job-queue --region '$REGION' --job-queue-name '$QUEUE' --state ENABLED --priority 1 --compute-environment-order order=1,computeEnvironment='$CE'"
fi

echo ""
echo "Done. Next:"
echo "  1. put the job role ARN above into aws/aws_config.yaml (batch.job_role_arn)"
echo "  2. bash scripts/aws_bootstrap.sh                 # build (linux/$ARCH) + push image to ECR"
echo "  3. put the printed <sha>-tagged image URI into aws/aws_config.yaml (ecr_image:)"
echo "  4. python3 aws/submit_campaign.py --config aws/aws_config.yaml \\"
echo "       --manifest data_full/scenes/campaign_manifest.json --dry-run"
