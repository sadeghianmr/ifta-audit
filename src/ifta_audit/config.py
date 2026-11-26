from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT = "ifta-audit"
ZONES = ("raw", "bronze", "silver", "gold")
REPO_ROOT = Path(__file__).resolve().parents[2]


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
        profile=os.getenv("AWS_PROFILE", PROJECT),
        bucket=bucket,
        data_root=Path(os.getenv("IFTA_DATA_ROOT", REPO_ROOT / "data")),
    )
