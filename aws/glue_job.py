"""Glue job entry point for the silver and gold steps.

The ifta_audit package arrives through --extra-py-files and the reference files are copied
from s3://<bucket>/reference/ to a temp folder, so the job runs the same code as local mode.
"""
import os
import sys

import boto3
from awsglue.utils import getResolvedOptions

args = getResolvedOptions(sys.argv, ["bucket", "step", "run_id"])
os.environ.update({"IFTA_MODE": "aws", "IFTA_BUCKET": args["bucket"], "IFTA_REFERENCE_DIR": "/tmp/reference"})

s3 = boto3.client("s3")
for page in s3.get_paginator("list_objects_v2").paginate(Bucket=args["bucket"], Prefix="reference/"):
    for obj in page.get("Contents", []):
        dest = os.path.join("/tmp", obj["Key"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        s3.download_file(args["bucket"], obj["Key"], dest)

from ifta_audit.config import load_settings  # noqa: E402  (needs the environment above)
from ifta_audit.storage import get_store  # noqa: E402

store = get_store(load_settings("aws"))
if args["step"] == "silver":
    from ifta_audit.silver.build import build_silver
    counts = build_silver(store, args["run_id"])
elif args["step"] == "gold":
    from ifta_audit.gold.build import build_gold
    counts = build_gold(store, args["run_id"])
else:
    raise ValueError(f"unknown step {args['step']}")
print(f"{args['step']}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
