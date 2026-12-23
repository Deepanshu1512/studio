"""Pluggable object storage backend (S3-compatible for production, local for dev).

Supports AWS S3, Cloudflare R2, Railway Buckets, MinIO, and Backblaze B2 via boto3.
Never assumes ephemeral container disk persists in production when USE_S3=True.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import List, Optional

from backend import config

_s3_client = None


def get_s3_client():
    global _s3_client
    if _s3_client is not None:
        return _s3_client
    import boto3
    from botocore.config import Config as BotoConfig

    kwargs = {
        "region_name": config.S3_REGION,
        "config": BotoConfig(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
    }
    if config.S3_ENDPOINT_URL:
        kwargs["endpoint_url"] = config.S3_ENDPOINT_URL
    if config.S3_ACCESS_KEY_ID and config.S3_SECRET_ACCESS_KEY:
        kwargs["aws_access_key_id"] = config.S3_ACCESS_KEY_ID
        kwargs["aws_secret_access_key"] = config.S3_SECRET_ACCESS_KEY

    _s3_client = boto3.client("s3", **kwargs)
    return _s3_client


def _object_key(rel_key: str) -> str:
    clean = rel_key.replace("\\", "/").lstrip("/")
    if config.S3_PREFIX:
        return f"{config.S3_PREFIX}/{clean}"
    return clean


def put_file(local_path: Path, rel_key: str, content_type: Optional[str] = None) -> str:
    """Persist a file to S3 when USE_S3 is enabled; return relative storage key."""
    if not config.USE_S3:
        return rel_key.replace("\\", "/")
    ctype = content_type or mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
    get_s3_client().upload_file(
        str(local_path),
        config.S3_BUCKET,
        _object_key(rel_key),
        ExtraArgs={"ContentType": ctype},
    )
    return rel_key.replace("\\", "/")


def put_bytes(data: bytes, rel_key: str, content_type: str = "application/octet-stream") -> str:
    if not config.USE_S3:
        return rel_key.replace("\\", "/")
    get_s3_client().put_object(
        Bucket=config.S3_BUCKET,
        Key=_object_key(rel_key),
        Body=data,
        ContentType=content_type,
    )
    return rel_key.replace("\\", "/")


def get_file(rel_key: str, local_dest: Path) -> bool:
    """Download object from S3 to a local temp path. Returns False if missing."""
    if not config.USE_S3:
        return local_dest.exists()
    from botocore.exceptions import ClientError

    local_dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        get_s3_client().download_file(config.S3_BUCKET, _object_key(rel_key), str(local_dest))
        return True
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def object_exists(rel_key: str) -> bool:
    if not config.USE_S3:
        return False
    from botocore.exceptions import ClientError

    try:
        get_s3_client().head_object(Bucket=config.S3_BUCKET, Key=_object_key(rel_key))
        return True
    except ClientError:
        return False


def delete_prefix(rel_prefix: str) -> int:
    if not config.USE_S3:
        return 0
    client = get_s3_client()
    full_prefix = _object_key(rel_prefix).rstrip("/") + "/"
    paginator = client.get_paginator("list_objects_v2")
    deleted = 0
    for page in paginator.paginate(Bucket=config.S3_BUCKET, Prefix=full_prefix):
        objs = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        if objs:
            client.delete_objects(Bucket=config.S3_BUCKET, Delete={"Objects": objs})
            deleted += len(objs)
    return deleted


def list_keys(rel_prefix: str) -> List[str]:
    if not config.USE_S3:
        return []
    client = get_s3_client()
    full_prefix = _object_key(rel_prefix).rstrip("/") + "/"
    strip_len = len(f"{config.S3_PREFIX}/") if config.S3_PREFIX else 0
    keys: List[str] = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=config.S3_BUCKET, Prefix=full_prefix):
        for obj in page.get("Contents", []):
            keys.append(obj["Key"][strip_len:])
    return keys


def create_presigned_download_url(rel_key: str, filename: Optional[str] = None, ttl_sec: Optional[int] = None) -> str:
    params = {"Bucket": config.S3_BUCKET, "Key": _object_key(rel_key)}
    if filename:
        params["ResponseContentDisposition"] = f'inline; filename="{filename}"'
    return get_s3_client().generate_presigned_url(
        "get_object",
        Params=params,
        ExpiresIn=ttl_sec or config.S3_PRESIGNED_TTL_SEC,
    )


def check_s3_health() -> dict:
    if not config.USE_S3:
        return {"mode": "local", "ok": True, "bucket": None}
    try:
        get_s3_client().head_bucket(Bucket=config.S3_BUCKET)
        return {"mode": "s3", "ok": True, "bucket": config.S3_BUCKET}
    except Exception as exc:
        return {"mode": "s3", "ok": False, "bucket": config.S3_BUCKET, "error": str(exc)}
