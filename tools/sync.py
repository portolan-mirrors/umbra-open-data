#!/usr/bin/env python3
"""Find new or changed Umbra collects and rebuild the index when there are any.

The change signal is a listing diff. Listing the four upstream prefixes is
about 104,000 objects and takes about a minute, anonymously. The listing the
current published index was built from is kept in the mirror's bucket at
<public_base>/sync/listing.parquet. This script compares the two on
(key, size, ETag):

* no difference: prints "unchanged", writes changed=false to $GITHUB_OUTPUT
  and stops. Nothing is rebuilt or published.
* a difference: fetches only the new and replaced JSON files
  (fetch_metadata.py keys its cache on the ETag), rebuilds the item index,
  the subcatalogs and the footprint tiles, writes work/sync/diff.json, and
  writes changed=true.

Publishing is a separate step (tools/publish.py, then
tools/publish_state.py), so a failed build never reaches the bucket. The
rebuild regenerates every file, but publish.py uploads only the files whose
bytes changed, so a sync uploads the new and changed items, the month and
year catalogs that list them, the collection and the indexes.

Run: .venv/bin/python tools/sync.py [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

from umbra_common import LISTING, ROOT, WORK

STATE_URL = "https://data.source.coop/portolan-mirrors/umbra-open-data/sync/listing.parquet"
PREVIOUS = WORK / "sync" / "previous-listing.parquet"
DIFF = WORK / "sync" / "diff.json"
TOOLS = Path(__file__).resolve().parent


def run(script: str, *args: str) -> None:
    print(f"\n--- {script} {' '.join(args)}", flush=True)
    subprocess.run([sys.executable, str(TOOLS / script), *args], check=True, cwd=ROOT)


def fetch_previous() -> bool:
    """Download the published state listing. False when none exists yet."""
    PREVIOUS.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(STATE_URL, timeout=120) as resp:
            PREVIOUS.write_bytes(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise
    return True


def signature(path: Path) -> dict[str, tuple[int, str]]:
    rows = pq.read_table(path, columns=["key", "size", "etag"]).to_pylist()
    return {r["key"]: (r["size"], r["etag"]) for r in rows}


def diff(old: dict, new: dict) -> dict:
    added = sorted(new.keys() - old.keys())
    removed = sorted(old.keys() - new.keys())
    changed = sorted(k for k in new.keys() & old.keys() if new[k] != old[k])
    return {
        "added": len(added), "removed": len(removed), "changed": len(changed),
        "sample_added": added[:50], "sample_removed": removed[:50],
        "sample_changed": changed[:50],
    }


def output(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as fh:
            for k, v in values.items():
                fh.write(f"{k}={v}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true",
                        help="rebuild even when the listing is unchanged")
    args = parser.parse_args()

    run("list_bucket.py")
    had_state = fetch_previous()
    new = signature(LISTING)
    if had_state:
        report = diff(signature(PREVIOUS), new)
    else:
        report = {"added": len(new), "removed": 0, "changed": 0, "note": "no state in the bucket yet"}
    DIFF.parent.mkdir(parents=True, exist_ok=True)
    DIFF.write_text(json.dumps(report, indent=1))
    moved = report["added"] + report["removed"] + report["changed"]
    print(f"\nlisting diff: {report['added']} added, {report['removed']} removed, "
          f"{report['changed']} changed")
    if not moved and not args.force:
        print("unchanged: nothing to rebuild")
        output(changed="false")
        return 0

    run("fetch_metadata.py")
    run("build_index.py")
    run("assemble.py")
    run("footprints.py")
    output(changed="true")
    print("\nrebuilt; publish with tools/publish.py, then tools/publish_state.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
