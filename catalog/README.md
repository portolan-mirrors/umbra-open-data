# Umbra Open SAR Data

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/umbra-open-data/catalog.json) · [Source repository](https://github.com/portolan-mirrors/umbra-open-data) · [Report a problem](https://github.com/portolan-mirrors/umbra-open-data/issues) · [Hosting repository](https://source.coop/portolan-mirrors/umbra-open-data)

A Portolan catalog of every collect in the
[Umbra Open Data Program](https://umbra.space/open-data) bucket on AWS,
`s3://umbra-open-data-catalog`. Umbra Space publishes X-band synthetic aperture
radar (SAR) imagery there: almost all of it spotlight collects, from January 2023
on. A daily sync adds new collects. SAR images through cloud and at night. Umbra says the program
"monitors 20+ global locations, leveraging SAR's unique capabilities for change
monitoring", so many sites have long time series.

This catalog is a **mirror of the metadata only**. It copies no imagery. Each STAC
item links the collect's products where Umbra publishes them, and the bucket
serves them with HTTP range requests and CORS. Read the
[agent guide](AGENTS.md) before you query.

## What is here

| Collection | What it holds | Docs |
|---|---|---|
| [Umbra SAR collects](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/collection.json) (`umbra-sar`) | One STAC item per collect, grouped into year and month subcatalogs, and one stac-geoparquet index of every item (`items.parquet`). Items link the GEC cloud-optimized GeoTIFF, SICD, SIDD, CPHD, CSI and metadata files in place. A footprint map (PMTiles) shows where the collects are. | [README](umbra-sar/README.md) · [agent guide](umbra-sar/AGENTS.md) |

## Why this mirror exists

Umbra's own static STAC catalog, at
[stac/catalog.json](https://s3.us-west-2.amazonaws.com/umbra-open-data-catalog/stac/catalog.json),
reached 1,556 items at the first build (2026-12-24), and most of the 2025 items have empty asset hrefs. Its 2023
tree exists in the bucket but the root does not link it. Nothing in it covers
2026, and the folders under `sar-data/tasks/`, `sar-data/task-data/` and
`open-data/` have no catalog. This mirror lists the whole bucket instead and builds
one item per collect from the metadata files Umbra ships beside each collect. The
[collection README](umbra-sar/README.md#provenance) gives the method and the
counts.

## License

The data is licensed
[Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/)
by Umbra Lab, Inc. Umbra's
[licensing and attribution page](https://help.umbra.space/product-guide/customer-support/licensing-and-attribution)
says "you must give Umbra credit" and gives this credit line:
"SAR data © [2023] Umbra Lab, Inc. (Licensed under CC BY 4.0)". Put the year of
the data in the brackets. The metadata in this catalog is published under the same
license.

## Provenance

- Producer, processor and licensor: [Umbra Lab, Inc.](https://umbra.space/open-data)
- Original source: the
  [Registry of Open Data on AWS entry](https://registry.opendata.aws/umbra-open-data/),
  bucket `umbra-open-data-catalog` in `us-west-2`.
- Mirror host: Portolan Mirrors, contact nissim@radiant.earth. The STAC items, the
  item index, the footprint tiles and this documentation are built by the scripts in
  the [source repository](https://github.com/portolan-mirrors/umbra-open-data).
  Each collection's `updated` field records the latest rebuild of the index.

## Access

Count the collects by year, straight from the published item index. DuckDB reads
only the columns it needs over HTTPS:

```sql
SELECT year(datetime AT TIME ZONE 'UTC') AS year, count(*) AS collects
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
GROUP BY 1
ORDER BY 1;
```

The [collection agent guide](umbra-sar/AGENTS.md) has queries for footprints,
sites and asset URLs, and shows how to read a GEC image with GDAL.
