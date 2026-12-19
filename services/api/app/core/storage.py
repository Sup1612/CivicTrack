"""OWNER: M1. Object storage. S3Storage (MinIO in dev, S3 in prod) and MemoryStorage (tests / no MinIO).
Clients upload with a presigned PUT; the media worker reads the original, writes derivatives, deletes the original."""
from __future__ import annotations

from typing import Any, Protocol

from app.core.config import settings


class Storage(Protocol):
    def presign_put(self, key: str, content_type: str, expires_s: int = 900) -> str: ...
    def presign_get(self, key: str, expires_s: int = 900) -> str: ...
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...


class S3Storage:
    def __init__(self) -> None:
        import boto3

        self.bucket = settings.s3_bucket
        self.c: Any = boto3.client("s3", endpoint_url=settings.s3_endpoint, aws_access_key_id=settings.s3_access_key,
                                   aws_secret_access_key=settings.s3_secret_key, region_name="us-east-1")
        try:
            self.c.head_bucket(Bucket=self.bucket)
        except Exception:
            try:
                self.c.create_bucket(Bucket=self.bucket)
            except Exception:
                pass

    def presign_put(self, key: str, content_type: str, expires_s: int = 900) -> str:
        return str(self.c.generate_presigned_url("put_object", Params={"Bucket": self.bucket, "Key": key,
                                                                       "ContentType": content_type},
                                                 ExpiresIn=expires_s))

    def presign_get(self, key: str, expires_s: int = 900) -> str:
        return str(self.c.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key},
                                                 ExpiresIn=expires_s))

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.c.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get(self, key: str) -> bytes:
        return bytes(self.c.get_object(Bucket=self.bucket, Key=key)["Body"].read())

    def delete(self, key: str) -> None:
        self.c.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self.c.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def presign_put(self, key: str, content_type: str, expires_s: int = 900) -> str:
        return f"memory://{key}"

    def presign_get(self, key: str, expires_s: int = 900) -> str:
        return f"memory://{key}"

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    def get(self, key: str) -> bytes:
        return self.objects[key][0]

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def exists(self, key: str) -> bool:
        return key in self.objects


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        _storage = MemoryStorage() if settings.env == "test" else S3Storage()
    return _storage


def set_storage(s: Storage) -> None:
    global _storage
    _storage = s
