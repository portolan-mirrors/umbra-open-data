# Agent guide: Umbra SAR collects

Every claim here is quoted from Umbra's documentation or measured from the data.
Every query below was run against the published data (the item index, and in one case the footprint GeoParquet).

## Start here: the item index

`https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet`
holds every item of this collection, one row per collect, in stac-geoparquet
(GeoParquet 1.1, geometry in WGS 84 longitude and latitude, with a `bbox` covering
column). It is Hilbert-sorted, so neighbouring collects sit together in the file. Query it
instead of walking the year and month subcatalogs.

Collects by year:

```sql
SELECT year(datetime AT TIME ZONE 'UTC') AS year, count(*) AS collects
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
GROUP BY 1
ORDER BY 1;
```

Every collect whose footprint covers a point, here the Panama Canal site. Footprints
are polygons in WGS 84, so `ST_Intersects` with a lon/lat point is correct:

```sql
INSTALL spatial; LOAD spatial;
SELECT count(*) AS collects, (min(datetime) AT TIME ZONE 'UTC')::DATE AS first, (max(datetime) AT TIME ZONE 'UTC')::DATE AS last
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
WHERE ST_Intersects(geometry, ST_Point(-79.581, 8.974));
```

The GEC URLs of one site's time series. `uod:site` is the folder name under
`sar-data/tasks/`, exactly as Umbra spells it:

```sql
SELECT id, datetime, assets.gec.href AS gec
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
WHERE "uod:site" = 'Panama Canal, Panama'
ORDER BY datetime
LIMIT 3;
```

How many collects have each product:

```sql
SELECT count(*) AS collects, count(assets.gec) AS gec, count(assets.sicd) AS sicd,
       count(assets.sidd) AS sidd, count(assets.cphd) AS cphd, count(assets.csi) AS csi
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet');
```

Map columns only, from the smaller footprint GeoParquet:

```sql
SELECT year, mode, count(*) AS collects
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/footprints.parquet')
GROUP BY 1, 2
ORDER BY 1, 2;
```

## Columns

STAC fields come from Umbra's own metadata. `uod:` fields are this mirror's.

| Column | Meaning |
|---|---|
| `id` | The collect's file stem, `<YYYY-MM-DD-HH-MM-SS>_<UMBRA-NN>`. Unique. The timestamp in it is Umbra's file name, not the acquisition time: it can be seconds off, and a few stems carry years such as 2035. Use `datetime`. |
| `datetime`, `start_datetime`, `end_datetime` | The collect's start and end, UTC, to the millisecond. `datetime` equals `start_datetime` and decides the year and month subcatalog. Where Umbra's end time is more than ten minutes after the start (a task window, not the collect, or a corrupt date), `end_datetime` equals the start. Extract dates in UTC (`datetime AT TIME ZONE 'UTC'`): DuckDB otherwise uses the session time zone. |
| `platform` | The satellite, `umbra-04` to `umbra-12`, from the file name. |
| `sar:instrument_mode` | `SPOTLIGHT` or `STRIPMAP`. |
| `sar:resolution_range`, `sar:resolution_azimuth` | Resolution in metres. See the quirks. |
| `sar:polarizations`, `sar:frequency_band`, `sar:center_frequency` | Polarization (`VV` or `HH` in this build), band (`X`) and centre frequency in GHz. |
| `sar:observation_direction`, `sat:orbit_state` | `left`/`right`, `ascending`/`descending`, lower-cased from Umbra's values. |
| `view:incidence_angle`, `view:azimuth` | Degrees. `view:azimuth` only where Umbra's STAC item gives it. |
| `umbra:collect_id` | Umbra's collect UUID. Unique per item where present. Null only when no copy of the collect carries one; none was null at the first build. |
| `umbra:task_id` | Umbra's tasking request UUID. Several collects can share one. |
| `umbra:product_sku`, `umbra:scene_size` | From Umbra's extended metadata, for example `UMB-SPOTLIGHT-50-1` and `5x5_KM`. |
| `uod:site` | Folder name under `sar-data/tasks/`, for example `Panama Canal, Panama` or `ad hoc/Berlin_Germany`. Null for collects only under `sar-data/task-data/` or `open-data/`. |
| `uod:location` | Which bucket area the asset hrefs point into: `sar-data/tasks`, `sar-data/task-data` or `open-data`. |
| `uod:prefix`, `uod:alternate_prefixes`, `uod:copies` | The folder the assets come from, the other folders that hold the same collect, and how many folders that is. |
| `uod:alternate_collect_ids` | Other Umbra collect ids on copies merged because they share the stem. Null on all but one item. |
| `uod:metadata_source` | Which file the item was built from: `umbra-stac`, `metadata`, `processor-summary` or `sicd-xml`. Items built from `processor-summary` or `sicd-xml` can lack `sar:polarizations`, and then do not declare the SAR extension. |

Asset keys are `gec`, `sicd`, `sidd`, `cphd`, `csi`, `csi-sidd`, `di-gif`,
`metadata`, `umbra-stac` and `processor-summary`. Each has `href`, `type`, `roles`
and `file:size`. The [README](README.md#assets-on-each-item) describes them.

## Reading the imagery

The GEC is a cloud-optimized GeoTIFF, byte, one band, with overviews. Read it over
HTTPS with GDAL, without credentials:

```bash
GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR gdalinfo \
  "/vsicurl/https://umbra-open-data-catalog.s3.us-west-2.amazonaws.com/sar-data/tasks/Panama%20Canal%2C%20Panama/96192780-6cc9-4150-9541-188718b20b56/2023-02-03-15-14-53_UMBRA-05/2023-02-03-15-14-53_UMBRA-05_GEC.tif"
```

With the AWS CLI the same objects are under `s3://umbra-open-data-catalog/` and need
`--no-sign-request`. The asset hrefs are percent-encoded. Decode them before you
turn one into an `s3://` key, because many folder names contain spaces and commas.

## Quirks that produce silently wrong answers

- **Duplicates are already merged.** Many collects sit in two or three bucket
  folders (`uod:copies` > 1). Each is one row. Counting objects in the bucket, or rows in a listing of
  it, over-counts collects. `uod:alternate_prefixes` names the other copies.

Check the claims that each collect is one row and that ids are unique; this
returns no rows while they hold:

```sql
-- claim check: expect no rows
SELECT 'duplicate ' || key AS problem, n
FROM (SELECT 'id ' || id AS key, count(*) AS n
      FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
      GROUP BY id
      UNION ALL
      SELECT 'collect ' || "umbra:collect_id", count(*)
      FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
      WHERE "umbra:collect_id" IS NOT NULL
      GROUP BY "umbra:collect_id")
WHERE n > 1;
```

- **Copies can have different folder names.** The stems of two copies of one collect
  often differ by a second or two. Match copies on `umbra:collect_id`, never on the
  folder name.
- **The GEC CRS varies.** A 2026 GEC sampled is in EPSG:4326 and a 2023 GEC sampled
  is in UTM (EPSG:32735). Read the CRS from each file. The item index gives the
  footprint in WGS 84 for every collect.
- **Resolution depends on the metadata source.** Where `uod:metadata_source` is
  `metadata`, `sar:resolution_*` is Umbra's `maxGroundResolution`. Where it is
  `umbra-stac`, it is the value in Umbra's STAC item. Compare resolutions within one
  source.
- **`sar:product_type` names the primary product present**: `GEC` where the item
  has a GEC, else `SICD`, `SIDD` or `CPHD`. Every item had a GEC at the first
  build, but check that `assets.gec` is not null before you use its href.
- **Some collects are near the poles or near the antimeridian.** See `extent` in
  `collection.json`. Check `bbox` before you assume a footprint does not cross it.
- **`uod:site` is a folder name, not a place name.** Some are test sets, for
  example `ship_detection_testdata`, which spans many places.

## Not here

The imagery itself, Umbra's SAR video product and any tasking information beyond
the task id. For Umbra's own STAC, see the collection's `canonical` link. It covers
fewer collects (see the [README](README.md#what-umbras-own-stac-catalog-covers)).
