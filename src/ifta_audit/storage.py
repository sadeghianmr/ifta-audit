from __future__ import annotations

from pathlib import Path
from typing import Protocol

from .config import Settings


class Store(Protocol):
    def read_bytes(self, key: str) -> bytes: ...
    def write_bytes(self, key: str, data: bytes) -> None: ...
    def list_keys(self, prefix: str) -> list[str]: ...
    def exists(self, key: str) -> bool: ...


class LocalStore:
    """Keys mirror the S3 layout, e.g. 'bronze/textract/receipt_01.json'."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key

    def read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def write_bytes(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def list_keys(self, prefix: str) -> list[str]:
        base = self._path(prefix)
        if not base.exists():
            return []
        return sorted(
            p.relative_to(self.root).as_posix()
            for p in base.rglob("*")
            if p.is_file() and p.name != ".gitkeep"
        )

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()


class S3Store:
    # Encryption is handled by the bucket's default SSE-KMS setting, not per call.

    def __init__(self, bucket: str, session):
        self.bucket = bucket
        self.s3 = session.client("s3")

    def read_bytes(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def write_bytes(self, key: str, data: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data)

    def list_keys(self, prefix: str) -> list[str]:
        keys = []
        paginator = self.s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys += [obj["Key"] for obj in page.get("Contents", [])]
        return sorted(keys)

    def exists(self, key: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except self.s3.exceptions.ClientError:
            return False


def aws_session(settings: Settings):
    import boto3
    from botocore.exceptions import ProfileNotFound

    try:
        return boto3.Session(profile_name=settings.profile, region_name=settings.region)
    except ProfileNotFound:
        # inside Lambda or Glue there is no named profile; the function's own role is used
        return boto3.Session(region_name=settings.region)


def get_store(settings: Settings) -> Store:
    if settings.mode == "aws":
        return S3Store(settings.bucket, aws_session(settings))
    return LocalStore(settings.data_root)
