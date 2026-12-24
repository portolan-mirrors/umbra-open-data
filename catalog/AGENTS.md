# AGENTS.md: Umbra Open SAR Data

Guidance for AI agents and automated clients working with this catalog.

**One rule survives every edit to this file.** Every claim here is either quoted
from a source or measured from the data. If you cannot point at where a fact
came from, it does not belong in this file.

## What this catalog holds

The root is `https://data.source.coop/portolan-mirrors/umbra-open-data/catalog.json`.
It has one collection, `umbra-sar`, at `umbra-sar/collection.json`. The collection
has one STAC item per Umbra collect. The items sit in year subcatalogs
(`umbra-sar/2025/catalog.json`) and month subcatalogs
(`umbra-sar/2025/2025-06/catalog.json`). Those subcatalogs only make the items
browsable. They hold no data of their own.

The imagery is not in this catalog's bucket. Every data asset href points at the
public AWS bucket `umbra-open-data-catalog` (`us-west-2`), which serves range
requests and CORS to any origin.

## How to read it

Do not crawl the item JSON. Query the item index, which has one row per item and
every item field:

```sql
SELECT year(datetime AT TIME ZONE 'UTC') AS year, count(*) AS collects
FROM read_parquet('https://data.source.coop/portolan-mirrors/umbra-open-data/umbra-sar/items.parquet')
GROUP BY 1
ORDER BY 1;
```

The [collection agent guide](umbra-sar/AGENTS.md) documents the columns, the
asset keys, the duplicate rule, and the traps.

## Join keys

There is one collection, so nothing joins inside the catalog. To join to Umbra's
own metadata, use `umbra:collect_id` (Umbra's collect UUID, unique per item where
it is present) and `umbra:task_id` (Umbra's tasking request, shared by the collects
of a task).

## Quirks that produce silently wrong answers

- A collect that Umbra published in two or three folders is **one** item. Do not
  add `uod:copies` into a count of collects. See the collection guide.
- `datetime` is the collect start, in UTC. A collect near midnight belongs to the
  day it started.

## Structure

Structural links are relative. The root carries an absolute `self` link to its
published URL. Asset hrefs to the imagery are absolute HTTPS URLs on
`umbra-open-data-catalog.s3.us-west-2.amazonaws.com`.
