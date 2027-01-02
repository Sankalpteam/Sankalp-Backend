"""Cloudflare R2, using the same bucket and credential names as files and photos.

The browser never talks to R2. Only the server reads and writes objects, so these values
stay on the server and are never returned in a response or written to a log.
"""

from __future__ import annotations

import os

R2_ACCOUNT_ID = "R2_ACCOUNT_ID"
R2_BUCKET = "R2_BUCKET"
R2_ACCESS_KEY_ID = "R2_ACCESS_KEY_ID"
R2_SECRET_ACCESS_KEY = "R2_SECRET_ACCESS_KEY"
R2_ENV_NAMES = (R2_ACCOUNT_ID, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY)


def _setting(name: str) -> str:
    return os.getenv(name, "").strip()


def r2_settings() -> dict[str, str]:
    return {name: _setting(name) for name in R2_ENV_NAMES}


def missing_r2_settings() -> list[str]:
    """The names of the R2 variables that are not set. Never returns a value."""
    return [name for name in R2_ENV_NAMES if not _setting(name)]


def r2_configured() -> bool:
    return not missing_r2_settings()


def r2_partially_configured() -> bool:
    values = [_setting(name) for name in R2_ENV_NAMES]
    return any(values) and not all(values)


def r2_bucket() -> str:
    bucket = _setting(R2_BUCKET)
    if not bucket:
        raise RuntimeError(f"{R2_BUCKET} is not configured.")
    return bucket


def r2_client():
    """Build an S3 client pointed at this account's R2 endpoint.

    The endpoint and client shape match the attachment store already in use:
    ``https://<account id>.r2.cloudflarestorage.com``, region ``auto``, signature v4.
    """
    missing = missing_r2_settings()
    if missing:
        raise RuntimeError(
            "Cloudflare R2 is not configured; missing: " + ", ".join(missing)
        )

    import boto3
    from botocore.config import Config

    account_id = _setting(R2_ACCOUNT_ID)
    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=_setting(R2_ACCESS_KEY_ID),
        aws_secret_access_key=_setting(R2_SECRET_ACCESS_KEY),
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )
