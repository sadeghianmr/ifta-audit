from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT = "ifta-audit"
ZONES = ("raw", "bronze", "silver", "gold")
REPO_ROOT = Path(__file__).resolve().parents[2]
# on AWS the reference files are copied from S3 to a temp folder before the job starts
REFERENCE_DIR = Path(os.getenv("IFTA_REFERENCE_DIR", REPO_ROOT / "reference"))

# How ambiguous numeric dates (03-06-2016) are read, per source document. Log 1's two text
# dates only line up with their fuel receipts when read day first (receipts #1 and #11).
DATE_CONVENTIONS = {"distance_log_1": "day_first", "distance_log_2": "day_first"}


@dataclass(frozen=True)
class Settings:
    mode: str
    region: str
    profile: str | None
    bucket: str | None
    data_root: Path


def load_settings(mode: str | None = None) -> Settings:
    mode = mode or os.getenv("IFTA_MODE", "local")
    if mode not in ("local", "aws"):
        raise ValueError(f"unknown mode: {mode}")

    bucket = os.getenv("IFTA_BUCKET")
    if mode == "aws" and not bucket:
        raise ValueError("IFTA_BUCKET must be set in aws mode")

    return Settings(
        mode=mode,
        region=os.getenv("AWS_REGION", "us-east-2"),
        # exported credentials (aws configure export-credentials) take precedence over the profile
        profile=None if os.getenv("AWS_ACCESS_KEY_ID") else os.getenv("AWS_PROFILE", PROJECT),
        bucket=bucket,
        data_root=Path(os.getenv("IFTA_DATA_ROOT", REPO_ROOT / "data")),
    )
