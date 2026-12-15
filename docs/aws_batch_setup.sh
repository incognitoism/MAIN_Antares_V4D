#!/usr/bin/env bash
# One-shot AWS Batch environment for Vega-4D campaigns (EC2 Spot, Graviton).
#
# Usage:
#   bash scripts/aws_batch_setup.sh --dry-run          # print what would run
#   bash scripts/aws_batch_setup.sh [region] [maxvcpus]
#
# Creates (idempotent — skips anything that already exists):
#   * S3 bucket                      (name from aws/aws_config.yaml s3.bucket)
#   * IAM ecsInstanceRole + profile  (managed policy AmazonEC2ContainerServiceforEC2Role)
#   * Batch compute environment      (MANAGED / SPOT / SPOT_CAPACITY_OPTIMIZED,
#                                     Graviton c7g/m7g/c6g/m6g, min 0, max $MAXVCPUS)
#   * Batch job queue                (name from aws/aws_config.yaml batch.job_queue)
#
# ARCHITECTURE NOTE: the compute environment below is ARM64 (Graviton) because
# an image built natively on an Apple-Silicon Mac is arm64. If you build the
# image as linux/amd64 instead (docker buildx --platform linux/amd64 — slow
# under emulation for Geant4), change INSTANCE_TYPES to c7a/m7a/c6i/m6i.
#
# Prereqs: AWS CLI v2 authenticated (run `aws configure` yourself), a default
# VPC in the region. Batch's service-linked role is created automatically by
# AWS on first use, so no serviceRole is passed.
set -euo pipefail

DRY=0
if [ "${1:-}" = "--dry-run" ]; then DRY=1; shift; fi
REGION="${1:-$(aws configure get region)}"
MAXVCPUS="${2:-256}"
[ -n "$REGION" ] || { echo "No region configured; pass one or run 'aws configure'"; exit 1; }

CFG="aws/aws_config.yaml"
BUCKET=$(python3 -c "import yaml,sys; print(yaml.safe_load(open('$CFG'))['s3']['bucket'])")
QUEUE=$(python3 -c "import yaml,sys; print(yaml.safe_load(open('$CFG'))['batch']['job_queue'])")
CE="${QUEUE%-queue}-ce"
INSTANCE_TYPES='"c7g","m7g","c6g","m6g"'

run() { if [ "$DRY" -eq 1 ]; then echo "DRY> $*"; else eval "$*"; fi; }

echo "== region=$REGION bucket=$BUCKET queue=$QUEUE ce=$CE maxvCpus=$MAXVCPUS arch=arm64 =="

# --- S3 bucket -------------------------------------------------------------
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  echo "s3://$BUCKET exists"
else
  if [ "$REGION" = "us-east-1" ]; then
    run "aws s3api create-bucket --bucket '$BUCKET' --region us-east-1"
  else
    run "aws s3api create-bucket --bucket '$BUCKET' --region '$REGION' --create-bucket-configuration LocationConstraint='$REGION'"
  fi
fi

# --- IAM instance role -------------------------------------------------------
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
  [ "$DRY" -eq 1 ] || sleep 10   # IAM propagation
fi
PROFILE_ARN=$(aws iam get-instance-profile --instance-profile-name ecsInstanceRole \
  --query 'InstanceProfile.Arn' --output text 2>/dev/null || echo "arn:aws:iam::ACCOUNT:instance-profile/ecsInstanceRole")

# --- IAM job role (S3 access for the containers) ------------------------------
JOBROLE="vega4d-batch-job-role"
if aws iam get-role --role-name "$JOBROLE" >/dev/null 2>&1; then
  echo "role $JOBROLE exists"
else
  TRUST_TASKS='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
  run "aws iam create-role --role-name '$JOBROLE' --assume-role-policy-document '$TRUST_TASKS'"
  # scope the minimal policy to this bucket
  POLICY=$(python3 - <<PYEOF
import json
p = json.load(open('aws/iam_policy_min.json'))
print(json.dumps(json.loads(json.dumps(p).replace('BUCKET_NAME', '$BUCKET'))))
PYEOF
)
  run "aws iam put-role-policy --role-name '$JOBROLE' --policy-name vega4d-s3 --policy-document '$POLICY'"
fi
JOBROLE_ARN=$(aws iam get-role --role-name "$JOBROLE" --query 'Role.Arn' --output text 2>/dev/null || echo "arn:aws:iam::ACCOUNT:role/$JOBROLE")
echo "job role: $JOBROLE_ARN   <-- put this in aws/aws_config.yaml (batch.job_role_arn)"

# --- default VPC networking --------------------------------------------------
SUBNETS=$(aws ec2 describe-subnets --region "$REGION" \
  --filters Name=default-for-az,Values=true \
  --query 'Subnets[].SubnetId' --output text | tr '\t' ',')
SG=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters Name=group-name,Values=default \
  --query 'SecurityGroups[0].GroupId' --output text)
[ -n "$SUBNETS" ] && [ "$SUBNETS" != "None" ] || { echo "No default VPC subnets in $REGION — create a VPC first (or pass subnets manually in the CE JSON)"; exit 1; }
echo "subnets: $SUBNETS  sg: $SG"

# --- compute environment ------------------------------------------------------
if aws batch describe-compute-environments --region "$REGION" \
     --compute-environments "$CE" --query 'computeEnvironments[0].status' --output text 2>/dev/null | grep -qv None; then
  echo "compute environment $CE exists"
else
  SUBNET_JSON=$(python3 -c "print(','.join('\"%s\"' % s for s in '$SUBNETS'.split(',') if s))")
  CE_JSON=$(cat <<EOF
{"type":"SPOT","allocationStrategy":"SPOT_CAPACITY_OPTIMIZED","minvCpus":0,
 "maxvCpus":$MAXVCPUS,"instanceTypes":[$INSTANCE_TYPES],
 "subnets":[$SUBNET_JSON],"securityGroupIds":["$SG"],
 "instanceRole":"$PROFILE_ARN"}
EOF
)
  run "aws batch create-compute-environment --region '$REGION' --compute-environment-name '$CE' --type MANAGED --state ENABLED --compute-resources '$(echo $CE_JSON)'"
  [ "$DRY" -eq 1 ] || aws batch wait 2>/dev/null || sleep 20
fi

# --- job queue ---------------------------------------------------------------
if aws batch describe-job-queues --region "$REGION" --job-queues "$QUEUE" \
     --query 'jobQueues[0].state' --output text 2>/dev/null | grep -q ENABLED; then
  echo "job queue $QUEUE exists"
else
  run "aws batch create-job-queue --region '$REGION' --job-queue-name '$QUEUE' --state ENABLED --priority 1 --compute-environment-order order=1,computeEnvironment='$CE'"
fi

echo ""
echo "Done. Next:"
echo "  1. bash scripts/aws_bootstrap.sh $REGION        # build + push image to ECR"
echo "  2. put the printed image URI into aws/aws_config.yaml (ecr_image:)"
echo "  3. python3 aws/submit_campaign.py --config aws/aws_config.yaml \\"
echo "       --manifest data/scenes/campaign_manifest.json --dry-run"
