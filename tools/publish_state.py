#!/usr/bin/env python3
"""Upload the listing the published index was built from, as the sync state.

Writes work/listing/objects.parquet to <write_prefix>/sync/listing.parquet,
outside the published catalog. tools/sync.py compares the next listing with
it. Run it only after tools/publish.py --confirm succeeded: the state must
never get ahead of the published index, or a change would be skipped.

Run: .venv/bin/python tools/publish_state.py [--via-proxy] --confirm
"""
from __future__ import annotations

import argparse
import sys

import publish
from umbra_common import LISTING


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually upload")
    parser.add_argument("--via-proxy", action="store_true",
                        help="write through data.source.coop (see publish.py)")
    args = parser.parse_args()
    config = publish.load_config()
    if args.via_proxy:
        config = publish.via_proxy(config)
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    key = f"{prefix}/sync/listing.parquet"
    print(f"target: s3://{bucket}/{key}")
    if not args.confirm:
        print("dry run. re-run with --confirm to upload.")
        return 0
    if not LISTING.exists():
        sys.exit(f"missing {LISTING}; run tools/sync.py first")
    client = publish.s3_client(publish.aws_session(config), config)
    client.upload_file(str(LISTING), bucket, key,
                       ExtraArgs={"ContentType": "application/vnd.apache.parquet"})
    print("uploaded the sync state")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
