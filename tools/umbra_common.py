"""Shared constants and helpers for the Umbra Open SAR Data mirror tools.

The upstream bucket is public and read anonymously. Nothing here writes to it.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
LISTING = WORK / "listing" / "objects.parquet"
META = WORK / "meta"
ITEMS_NDJSON = WORK / "items" / "umbra-sar.ndjson"
REPORT = WORK / "items" / "build-report.json"

BUCKET = "umbra-open-data-catalog"
REGION = "us-west-2"
HTTPS_BASE = f"https://{BUCKET}.s3.{REGION}.amazonaws.com/"

# Every prefix that holds collects, plus the publisher's static STAC tree.
DATA_PREFIXES = ("open-data/", "sar-data/tasks/", "sar-data/task-data/")
STAC_PREFIX = "stac/"
LIST_PREFIXES = DATA_PREFIXES + (STAC_PREFIX,)

# A collect is named by its start second and satellite, for example
# 2025-12-20-14-11-49_UMBRA-07. Every product file of a collect starts with it.
STEM_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})_(UMBRA-\d+)(.*)$", re.IGNORECASE)


def href(key: str) -> str:
    """The public HTTPS URL of a bucket key, percent-encoded per path segment."""
    return HTTPS_BASE + quote(key, safe="/")


def s3_client():
    """An anonymous (unsigned) S3 client for the public bucket."""
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    return boto3.client(
        "s3",
        region_name=REGION,
        config=Config(signature_version=UNSIGNED, max_pool_connections=32),
    )


def location_of(key: str) -> str:
    """Which of the three publication areas a key sits in."""
    for prefix in DATA_PREFIXES:
        if key.startswith(prefix):
            return prefix.rstrip("/")
    return "other"
