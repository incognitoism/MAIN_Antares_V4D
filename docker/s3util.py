#!/usr/bin/env python3
"""Minimal S3 get/put helper used by docker/entrypoint.sh (batch/single modes).

Kept deliberately tiny so the runtime image needs boto3 but not awscli.

Usage:
    vega4d-s3util get s3://bucket/key /local/path
    vega4d-s3util put /local/path s3://bucket/key
"""
from __future__ import annotations

import argparse
import os
import sys
from urllib.parse import urlparse


def split_s3_uri(uri: str) -> tuple[str, str]:
    parsed = urlparse(uri)
    if parsed.scheme != "s3" or not parsed.netloc or not parsed.path.lstrip("/"):
        raise SystemExit(f"not a valid s3://bucket/key URI: {uri!r}")
    return parsed.netloc, parsed.path.lstrip("/")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("op", choices=["get", "put"], help="get: S3->local, put: local->S3")
    parser.add_argument("src", help="get: s3://... ; put: local path")
    parser.add_argument("dst", help="get: local path ; put: s3://...")
    args = parser.parse_args(argv)

    # Validate everything *before* touching boto3 so misuse fails fast and
    # clearly, even where no AWS credentials are configured.
    if args.op == "get":
        bucket, key = split_s3_uri(args.src)
    else:
        if not os.path.isfile(args.src):
            raise SystemExit(f"local file not found: {args.src}")
        bucket, key = split_s3_uri(args.dst)

    try:
        import boto3  # imported lazily: keeps --help/arg errors dependency-free
    except ImportError:
        raise SystemExit("boto3 is required (pip install boto3)")

    s3 = boto3.client("s3")
    if args.op == "get":
        os.makedirs(os.path.dirname(os.path.abspath(args.dst)), exist_ok=True)
        s3.download_file(bucket, key, args.dst)
    else:
        s3.upload_file(args.src, bucket, key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
