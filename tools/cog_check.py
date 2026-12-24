#!/usr/bin/env python3
"""Spot-check that the GEC (and CSI) GeoTIFFs the items link are valid COGs.

Draws a fixed-seed sample of items stratified by year and by bucket area,
opens each asset over HTTPS with GDAL (header reads only, no full download)
and runs rio-cogeo's validator. Writes work/items/cog-check.json and prints a
summary. A failure is reported, not fixed: the files are Umbra's.

Run: .venv/bin/python tools/cog_check.py [--per-stratum 4]
"""
from __future__ import annotations

import argparse
import json
import os
import random
from collections import defaultdict

from rio_cogeo.cogeo import cog_validate

from umbra_common import ITEMS_NDJSON, WORK

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-stratum", type=int, default=4)
    args = parser.parse_args()
    # one population per (asset, year, bucket area), so every nonempty
    # stratum of each asset is sampled
    strata = defaultdict(list)
    with open(ITEMS_NDJSON) as fh:
        for line in fh:
            it = json.loads(line)
            p = it["properties"]
            for name in ("gec", "csi"):
                if name in it["assets"]:
                    strata[(name, p["datetime"][:4], p["uod:location"])].append(it)
    rng = random.Random(164)
    results = []
    for stratum in sorted(strata):
        name = stratum[0]
        for it in rng.sample(strata[stratum], min(args.per_stratum, len(strata[stratum]))):
            href = it["assets"][name]["href"]
            try:
                valid, errors, warnings = cog_validate("/vsicurl/" + href, quiet=True)
            except Exception as exc:  # unreadable or deleted file: record it, go on
                valid, errors, warnings = False, [f"unreadable: {exc}"], []
            results.append({"item": it["id"], "asset": name, "stratum": list(stratum[1:]),
                            "valid": valid, "errors": errors, "warnings": warnings})
            print(f"{'ok  ' if valid else 'FAIL'} {name:4} {it['id']} {errors or ''}", flush=True)
    out = WORK / "items" / "cog-check.json"
    out.write_text(json.dumps(results, indent=1))
    for name in ("gec", "csi"):
        rows = [r for r in results if r["asset"] == name]
        print(f"{name}: {sum(r['valid'] for r in rows)}/{len(rows)} valid COGs")


if __name__ == "__main__":
    main()
