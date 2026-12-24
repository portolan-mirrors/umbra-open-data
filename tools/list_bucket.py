#!/usr/bin/env python3
"""List every object under the collect prefixes and the static STAC tree.

Writes work/listing/objects.parquet with one row per object: key, size,
last_modified, etag. The listing is the ground truth the item index is built
from. Nothing is downloaded and nothing is written to the bucket.

Run: .venv/bin/python tools/list_bucket.py
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pyarrow as pa
import pyarrow.parquet as pq

from umbra_common import BUCKET, LIST_PREFIXES, LISTING, s3_client


def list_prefix(prefix: str) -> list[dict]:
    client = s3_client()
    rows = []
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=BUCKET, Prefix=prefix
    ):
        for obj in page.get("Contents", []):
            rows.append(
                {
                    "key": obj["Key"],
                    "size": obj["Size"],
                    "last_modified": obj["LastModified"],
                    "etag": obj["ETag"].strip('"'),
                }
            )
    print(f"{prefix}: {len(rows):,} objects", flush=True)
    return rows


def main() -> None:
    with ThreadPoolExecutor(len(LIST_PREFIXES)) as pool:
        rows = [r for part in pool.map(list_prefix, LIST_PREFIXES) for r in part]
    rows.sort(key=lambda r: r["key"])
    LISTING.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), LISTING)
    total = sum(r["size"] for r in rows)
    print(f"wrote {LISTING}: {len(rows):,} objects, {total / 1e12:.1f} TB")


if __name__ == "__main__":
    main()
