#!/usr/bin/env python3
"""Write the collect footprints as GeoParquet, then tile them to PMTiles.

Reads the item mirror (catalog/umbra-sar/items.parquet, written by
assemble.py) and writes:

  catalog/umbra-sar/footprints.parquet   one row per collect: a flat table of
      id, year, start (UTC), mode, platform, site (the sar-data/tasks/ folder,
      when there is one), res_m (the finer of the range and azimuth
      resolutions, in metres), gec (the GEC COG URL) and the footprint polygon.
      GeoParquet 1.1, Hilbert-sorted, with a bbox covering column.
  catalog/umbra-sar/footprints.pmtiles   two tippecanoe layers rendered from
      that table:
        collect_centroids  one point per collect at every zoom, carrying only
                           id, year, mode, platform and res_m to keep world tiles light
        collects           the footprint polygons, from zoom 6, every column

Run: .venv/bin/python tools/footprints.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from umbra_common import ROOT  # noqa: E402

COLL = ROOT / "catalog" / "umbra-sar"
POLYGON_MINZOOM = 6

SELECT = """
SELECT id,
       year(datetime AT TIME ZONE 'UTC')::INTEGER AS year,
       strftime(datetime AT TIME ZONE 'UTC', '%Y-%m-%dT%H:%M:%S.%gZ') AS start,
       "sar:instrument_mode" AS mode,
       platform,
       "uod:site" AS site,
       round(least("sar:resolution_range", "sar:resolution_azimuth"), 3) AS res_m,
       assets.gec.href AS gec,
       geometry
FROM read_parquet('{items}')
"""


def main() -> None:
    items = COLL / "items.parquet"
    out_parquet = COLL / "footprints.parquet"
    out_tiles = COLL / "footprints.pmtiles"
    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial;")
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "raw.parquet"
        con.execute(f"COPY ({SELECT.format(items=items)}) TO '{raw}' (FORMAT parquet)")
        subprocess.run([
            "gpio", "sort", "hilbert", str(raw), str(out_parquet), "--overwrite",
            "--add-bbox", "--geoparquet-version", "1.1",
            "--compression", "zstd",
        ], check=True, stdout=subprocess.DEVNULL)

        polys = Path(tmp) / "collects.geojsonl"
        points = Path(tmp) / "points.geojsonl"
        rows = con.execute(f"""
            SELECT id, year, start, mode, platform, site, res_m, gec,
                   ST_AsGeoJSON(geometry), ST_AsGeoJSON(ST_PointOnSurface(geometry))
            FROM read_parquet('{out_parquet}')""").fetchall()
        names = ["id", "year", "start", "mode", "platform", "site", "res_m", "gec"]
        with open(polys, "w") as fp, open(points, "w") as fq:
            for row in rows:
                attrs = {k: v for k, v in zip(names, row[:8]) if v is not None}
                fp.write(json.dumps({"type": "Feature", "properties": attrs,
                                     "tippecanoe": {"minzoom": POLYGON_MINZOOM},
                                     "geometry": json.loads(row[8])}) + "\n")
                light = {k: attrs[k] for k in ("id", "year", "mode", "platform", "res_m") if k in attrs}
                fq.write(json.dumps({"type": "Feature", "properties": light,
                                     "geometry": json.loads(row[9])}) + "\n")
        subprocess.run([
            "tippecanoe", "-o", str(out_tiles), "--force", "--quiet",
            "-Z0", "-z13",
            "--no-feature-limit", "--no-tile-size-limit", "-r1",
            "--no-tiny-polygon-reduction",
            "-n", "Umbra SAR collect footprints",
            "-L", f"collects:{polys}",
            "-L", f"collect_centroids:{points}",
        ], check=True)
    count = con.execute(f"SELECT count(*) FROM read_parquet('{out_parquet}')").fetchone()[0]
    expected = con.execute(f"SELECT count(*) FROM read_parquet('{items}')").fetchone()[0]
    assert count == expected, f"{count} footprints for {expected} items"
    print(f"wrote {out_parquet.name} ({count:,} rows) and {out_tiles.name} "
          f"({out_tiles.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
