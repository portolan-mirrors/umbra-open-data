# Umbra Open SAR Data (Portolan mirror)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/umbra-open-data/catalog.json) · [Source repository](https://github.com/portolan-mirrors/umbra-open-data) · [Report a problem](https://github.com/portolan-mirrors/umbra-open-data/issues) · [Hosting repository](https://source.coop/portolan-mirrors/umbra-open-data)

This repository builds and publishes a [Portolan](https://www.portolan-sdi.org/)
catalog of the [Umbra Open Data Program](https://umbra.space/open-data): one STAC
item for each synthetic aperture radar collect in the public AWS bucket
`s3://umbra-open-data-catalog`, from 2023 on and synced daily, plus a stac-geoparquet index of all
of them. The items link Umbra's GEC, SICD, SIDD, CPHD and CSI files in place. No
imagery is copied.

- Published catalog: <https://data.source.coop/portolan-mirrors/umbra-open-data/catalog.json>
- Item index: <https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet>
- Catalog documentation: [catalog/README.md](catalog/README.md) and
  [catalog/umbra-sar/README.md](catalog/umbra-sar/README.md)
- Tracking issue: [portolan-sdi/portolan-data#164](https://github.com/portolan-sdi/portolan-data/issues/164)

```sql
-- collects by year, straight from the published index
SELECT year(datetime AT TIME ZONE 'UTC') AS year, count(*) AS collects
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
GROUP BY 1 ORDER BY 1;
```

## How this mirror stays current

A scheduled GitHub Actions workflow, [`sync.yml`](.github/workflows/sync.yml), runs
daily. It lists Umbra's bucket (about 104,000 objects, about a minute, no
credentials) and compares the listing on key, size and ETag with the one the
published index was built from, which is stored in the mirror's bucket at
`sync/listing.parquet`. If nothing was added, replaced or removed, the run ends
there. Otherwise it fetches only the new and replaced metadata files, rebuilds the
index, the subcatalogs and the footprint tiles, runs the same gates as a pull
request, uploads only the files that changed, and commits the regenerated
collection metadata. It writes to Source Cooperative through the portolan-mirrors
org's IAM role over GitHub OIDC, with no stored secret. Details are in
[AGENTS.md](AGENTS.md#sync-how-this-mirror-stays-current).

## License and contact

The data is © Umbra Lab, Inc. under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit it as Umbra asks:
"SAR data © [year] Umbra Lab, Inc. (Licensed under CC BY 4.0)".

[AGENTS.md](AGENTS.md) explains how the catalog is built, what is tracked, and how
it publishes. Report a problem with the metadata in the
[issue tracker](https://github.com/portolan-mirrors/umbra-open-data/issues), or
contact nissim@radiant.earth.
