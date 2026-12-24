#!/usr/bin/env python3
"""Download the small per-collect metadata files the index is built from.

Fetches every .json object in the listing (the per-collect METADATA.json and
.stac.v2.json files, and the publisher's static STAC tree) into work/meta/,
keeping the bucket key as the path. A file already present with the listed
size is skipped, so a rerun only fetches what changed. Imagery is never
downloaded.

Run: .venv/bin/python tools/fetch_metadata.py
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pyarrow.parquet as pq

from umbra_common import BUCKET, LISTING, META, s3_client

WORKERS = 16


def main() -> None:
    table = pq.read_table(LISTING, columns=["key", "size"]).to_pylist()
    wanted = [r for r in table if r["key"].endswith(".json")]
    todo = []
    for row in wanted:
        path = META / row["key"]
        if not (path.exists() and path.stat().st_size == row["size"]):
            todo.append(row)
    print(f"{len(wanted):,} metadata files listed, {len(todo):,} to fetch")
    client = s3_client()

    def fetch(row: dict) -> None:
        path = META / row["key"]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        client.download_file(BUCKET, row["key"], str(tmp))
        tmp.replace(path)

    with ThreadPoolExecutor(WORKERS) as pool:
        for n, _ in enumerate(pool.map(fetch, todo), 1):
            if n % 2000 == 0:
                print(f"  {n:,}/{len(todo):,}", flush=True)
    print("done")


if __name__ == "__main__":
    main()
