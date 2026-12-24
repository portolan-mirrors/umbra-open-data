#!/usr/bin/env python3
"""Download the small per-collect metadata files the index is built from.

Fetches every .json object in the listing (the per-collect METADATA.json and
.stac.v2.json files, and the publisher's static STAC tree) into work/meta/,
keeping the bucket key as the path. work/meta-etags.json records the ETag
each file was fetched at; a file whose listed ETag is unchanged is skipped, so
a rerun fetches only new and replaced objects. Imagery is never downloaded.

Run: .venv/bin/python tools/fetch_metadata.py
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import json

import pyarrow.parquet as pq

from umbra_common import BUCKET, LISTING, META, WORK, s3_client

ETAGS = WORK / "meta-etags.json"

WORKERS = 16


def main() -> None:
    table = pq.read_table(LISTING, columns=["key", "size", "etag"]).to_pylist()
    wanted = [r for r in table if r["key"].endswith(".json")]
    etags = json.loads(ETAGS.read_text()) if ETAGS.exists() else {}
    todo = [r for r in wanted
            if etags.get(r["key"]) != r["etag"] or not (META / r["key"]).exists()]
    print(f"{len(wanted):,} metadata files listed, {len(todo):,} to fetch")
    client = s3_client()

    def fetch(row: dict) -> None:
        path = META / row["key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        client.download_file(BUCKET, row["key"], str(tmp))
        tmp.replace(path)
        return row

    try:
        with ThreadPoolExecutor(WORKERS) as pool:
            for n, row in enumerate(pool.map(fetch, todo), 1):
                etags[row["key"]] = row["etag"]
                if n % 2000 == 0:
                    print(f"  {n:,}/{len(todo):,}", flush=True)
    finally:
        listed = {r["key"] for r in wanted}
        ETAGS.write_text(json.dumps({k: v for k, v in etags.items() if k in listed}))
    print("done")


if __name__ == "__main__":
    main()
