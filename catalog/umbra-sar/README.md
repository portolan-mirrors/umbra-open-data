# Umbra SAR collects

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/collection.json) · [Source repository](https://github.com/portolan-mirrors/umbra-open-data) · [Report a problem](https://github.com/portolan-mirrors/umbra-open-data/issues) · [Hosting repository](https://source.coop/portolan-mirrors/umbra-open-data)

One STAC item for each collect in the
[Umbra Open Data Program](https://umbra.space/open-data) bucket on AWS, from
January 2023 on, kept current by a daily sync. A collect is one acquisition by one Umbra
satellite: an X-band synthetic aperture radar image of a spot a few kilometres
across, at resolutions down to a few tens of centimetres. Each item links the
collect's products in place in Umbra's bucket. Nothing is copied. Read the
[agent guide](AGENTS.md) before querying.

## Contents

- **Items.** One per collect, in year subcatalogs (for example
  [2025](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/2025/catalog.json))
  and month subcatalogs under them. The item id is the collect's file stem,
  `<YYYY-MM-DD-HH-MM-SS>_<UMBRA-NN>`, for example `2025-12-20-14-11-49_UMBRA-07`.
  The timestamp is Umbra's folder name, not the acquisition time, which is in
  `datetime`.
- **`items.parquet`.** The stac-geoparquet index of every item, one row per
  collect. Use it for queries. It is the same content as the item JSON.
- **`footprints.pmtiles`.** The collect footprints (from zoom 6) and one point per
  collect (every zoom), for the map in the data browser. Two styles: by year (the
  default) and by finest resolution.

Count the collects by year from the published index:

```sql
SELECT year(datetime AT TIME ZONE 'UTC') AS year, count(*) AS collects
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
GROUP BY 1
ORDER BY 1;
```

The result at the first build, on 2026-12-24. Later syncs add collects, so run
the query for current numbers; `extent` and `summaries` in `collection.json` are
regenerated on every sync.

| year | collects |
|---:|---:|
| 2023 | 3,221 |
| 2024 | 4,130 |
| 2025 | 3,722 |
| 2026 | 711 |

## Assets on each item

The definitions are from Umbra's
[product specifications](https://help.umbra.space/product-guide/umbra-products/umbra-product-specifications).
An item has only the assets its collect has in the bucket.

| Key | Product | Media type | Roles |
|---|---|---|---|
| `gec` | Geo-Ellipsoid Corrected (GEC) GeoTIFF, the "detected" amplitude image. Every item but one has one. | `image/tiff; application=geotiff; profile=cloud-optimized` | `data` |
| `sicd` | Sensor Independent Complex Data, in NITF | `application/vnd.nitf` | `data` |
| `sidd` | Sensor Independent Derived Data, in NITF | `application/vnd.nitf` | `data` |
| `cphd` | Compensated Phase History Data, "the least processed form of data Umbra provides" | `application/octet-stream` | `data` |
| `csi` | Color Sub-Aperture Image, an RGB cloud-optimized GeoTIFF | `image/tiff; application=geotiff; profile=cloud-optimized` | `data` |
| `csi-sidd` | The Color Sub-Aperture Image as SIDD, in NITF | `application/vnd.nitf` | `data` |
| `di-gif` | An animated GIF named DI-GIF, on a few collects. Umbra does not document it. | `image/gif` | `visual` |
| `metadata` | Umbra's extended metadata JSON | `application/json` | `metadata` |
| `umbra-stac` | The STAC item Umbra ships beside the products | `application/geo+json` | `metadata` |
| `processor-summary` | A processor summary JSON, on a few collects | `application/json` | `metadata` |

Each asset carries `file:size` from the bucket listing. There is no
`file:checksum`: the bucket's ETags are multipart hashes, not checksums of the
file, and hashing 386 TB is out of scope.

A fixed-seed sample of 40 GEC files and 21 CSI files, stratified by year and by
bucket folder, all passed rio-cogeo's COG validation at the first build (`tools/cog_check.py`).

## License

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), by Umbra Lab, Inc. The
AWS registry entry says "All data is provided with a Creative Commons License
(CC by 4.0)". Umbra's
[licensing and attribution page](https://help.umbra.space/product-guide/customer-support/licensing-and-attribution)
asks for this credit: "SAR data © [2023] Umbra Lab, Inc. (Licensed under CC BY 4.0)",
with the year of the data in the brackets.

## Provenance

The source is the [Registry of Open Data on AWS](https://registry.opendata.aws/umbra-open-data/)
bucket `s3://umbra-open-data-catalog` (`us-west-2`), read without credentials. The
first build ran on 2026-12-24. The collection's `updated` field records the
latest rebuild. The counts below are from the first build. The scripts are in the
[source repository](https://github.com/portolan-mirrors/umbra-open-data/tree/main/tools):

1. `list_bucket.py` lists every object under `open-data/`, `sar-data/tasks/`,
   `sar-data/task-data/` and `stac/`: 104,408 objects, 386.3 TB.
2. `fetch_metadata.py` downloads only the JSON files, about 26,800 of them.
3. `build_index.py` groups the product files of each folder by collect stem into
   18,170 copies. It reads each copy's own metadata: Umbra's STAC item
   (`.stac.v2.json`), else Umbra's extended metadata (`_METADATA.json`), else the
   processor summary (`_MM.json`). For the five copies with none of these, it reads
   the SICD XML at the end of the SICD file with one ranged request: the image
   corners, the collect start and duration, the radar mode and the side of track.
4. It then merges copies into one item when they carry the same Umbra collect id
   or the same stem (one satellite cannot start two collects in the same second). See
   [Collects published more than once](#collects-published-more-than-once).
5. `assemble.py` writes `items.parquet` in Hilbert order and writes the item JSON
   from the Parquet rows, so the two cannot differ. `footprints.py` tiles the map.

### Collects published more than once

At the first build, Umbra had published 6,268 of the 11,784 collects in two or three folders, usually once
under `sar-data/task-data/<task id>/` and once under a named site folder in
`sar-data/tasks/`. The copies often differ by a second or two in their folder
name, so this mirror matches them on Umbra's collect id, not on the name. Each
collect is one item. Its assets come from one canonical copy, chosen in this
order: it has a GEC; it has the most product files; it is in `sar-data/tasks/`,
then `sar-data/task-data/`, then `open-data/`; it has the lowest key. The item
records the choice:

- `uod:copies`: how many folders hold the collect.
- `uod:prefix`: the folder the assets come from.
- `uod:alternate_prefixes`: the other folders, which hold the same collect.
- `uod:alternate_collect_ids`: other collect ids found on copies merged by stem.
  One collect has one.
- `uod:site`: the `sar-data/tasks/` folder name, from any copy, when one exists.

### What Umbra's own STAC catalog covers

`build_index.py` also reads all 7,561 items in Umbra's `stac/` tree and matches each
one to an item here, on asset href or on platform and start time within five
seconds. At the first build:

| `stac/` tree | Items | Reachable from `stac/catalog.json` | Only empty asset hrefs | Matched to an item here |
|---|---:|---:|---:|---:|
| 2023 | 3,445 | 0 | 0 | 3,309 |
| 2024 | 2,480 | 28 | 218 | 2,457 |
| 2025 | 1,636 | 1,528 | 1,538 | 1,630 |

Of the 165 tree items with no match, 151 point at files that are no longer in the
bucket, 13 have only empty hrefs, and 1 points at a folder that holds only a STAC
file. The tree has no 2026 items. This mirror links Umbra's tree with a `canonical`
link, but it builds its items from the bucket.

### What is not indexed

At the first build: the one item with no GEC, `2023-07-14-02-27-37_UMBRA-04` under
`sar-data/tasks/ad hoc/Interference/`, has only a SICD in the bucket. It is indexed
from that SICD's XML.

- 86 folders hold only a STAC JSON and no product (for example under
  `sar-data/tasks/Bingham Copper Mine/`). Their collects are indexed from their
  other copy where one exists.
- `sar-data/tasks/ad hoc/bistatic/tarbela_dam/2024-02-20-16-57-20.tif` has no
  satellite in its name, and one GEC under `Santa Paula, CA` is a second copy named
  `... (1).tif`.

Each build writes a report that lists every skipped file (`work/items/build-report.json` in a local checkout; it is not published).

## Known issues

- The bucket serves CORS, but its `Access-Control-Expose-Headers` lists only `ETag`
  and `x-amz-meta-custom-header`, not `Content-Range`, and it serves the files as
  `binary/octet-stream`. Browser clients that need the file size from a ranged
  response may not get it.
- Metadata depth varies by copy. Items built from Umbra's extended metadata have no
  `view:azimuth`, no looks and no processor version, and their
  `sar:resolution_range` and `sar:resolution_azimuth` are Umbra's
  `maxGroundResolution`. Items built from Umbra's STAC item use its own
  `sar:resolution_*` values. `uod:metadata_source` says which applies.
- Almost every collect is SPOTLIGHT. At the first build 6 were STRIPMAP.

## How this mirror stays current

A scheduled GitHub Actions workflow
([`sync.yml`](https://github.com/portolan-mirrors/umbra-open-data/blob/main/.github/workflows/sync.yml))
runs daily. It lists Umbra's bucket again (about a minute, without credentials) and
compares the listing, on key, size and ETag, with the listing the published index
was built from, which is kept at `sync/listing.parquet` beside this catalog. When
nothing was added, replaced or removed, it does nothing. Otherwise it downloads
only the new and replaced JSON files, rebuilds the index, the subcatalogs and the
footprint tiles, runs the same checks as a pull request, and publishes. Only the
files whose bytes changed are uploaded. A collect that Umbra removes leaves the
index at the next sync; its old item JSON stays in the bucket, unlinked. The
thumbnail is not re-rendered by the sync.
