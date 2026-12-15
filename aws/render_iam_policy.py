#!/usr/bin/env python3
"""Render aws/iam_policy_min.json into an attachable IAM policy document.

The template carries three placeholders — BUCKET_NAME, REGION_NAME, ACCOUNT_ID —
and no comment keys (IAM rejects unknown top-level fields and malformed ARNs,
which is why the template cannot be attached as-is). This script fills them
and optionally keeps only the statements a given principal needs:

    python3 aws/render_iam_policy.py --bucket vega4d-campaigns-123456789012 \
        --region us-east-1 --account 123456789012 --for job-role > /tmp/job.json
    python3 aws/render_iam_policy.py ... --for operator  > /tmp/operator.json
    python3 aws/render_iam_policy.py ... --for instance  > /tmp/instance.json
    python3 aws/render_iam_policy.py ...                 > /tmp/all.json   # union

Principals:
    job-role  — the Batch job role the containers assume: S3 read/write only
    operator  — the human/CI identity that submits and fetches: S3 + Batch +
                iam:PassRole on the job role (RegisterJobDefinition needs it) + log read
    instance  — the compute-environment instance role (ecsInstanceRole):
                ECR pull + CloudWatch log delivery (usually covered by the AWS
                managed policy AmazonEC2ContainerServiceforEC2Role already)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TEMPLATE = Path(__file__).with_name("iam_policy_min.json")

SIDS = {
    "job-role": {"S3CampaignBucketList", "S3CampaignObjectsRW"},
    "operator": {"S3CampaignBucketList", "S3CampaignObjectsRW", "BatchSubmitAndInspect",
                 "PassJobRoleToBatch", "LogsRead"},
    "instance": {"EcrAuthToken", "EcrPullVega4d", "LogsWrite"},
}


def render(bucket: str, region: str, account: str, principal: str | None = None) -> dict:
    if not re.fullmatch(r"\d{12}", account):
        raise SystemExit(f"--account must be the 12-digit AWS account id, got {account!r}")
    if not re.fullmatch(r"[a-z0-9.-]{3,63}", bucket):
        raise SystemExit(f"--bucket does not look like an S3 bucket name: {bucket!r}")
    if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", region):
        raise SystemExit(f"--region does not look like an AWS region: {region!r}")
    text = TEMPLATE.read_text()
    text = text.replace("BUCKET_NAME", bucket).replace("REGION_NAME", region).replace("ACCOUNT_ID", account)
    pol = json.loads(text)
    leftover = [k for k in ("BUCKET_NAME", "REGION_NAME", "ACCOUNT_ID", "YOUR_") if k in text]
    if leftover:
        raise SystemExit(f"unreplaced placeholders in template: {leftover}")
    if principal:
        keep = SIDS[principal]
        pol["Statement"] = [st for st in pol["Statement"] if st.get("Sid") in keep]
    for key in list(pol):
        if key not in ("Version", "Statement"):
            raise SystemExit(f"template has a non-IAM top-level key {key!r}; IAM rejects it")
    return pol


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--account", required=True, help="12-digit account id")
    ap.add_argument("--for", dest="principal", choices=sorted(SIDS), default=None,
                    help="keep only this principal's statements (default: all)")
    args = ap.parse_args(argv)
    json.dump(render(args.bucket, args.region, args.account, args.principal), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
