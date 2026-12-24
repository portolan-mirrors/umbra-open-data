<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

# Umbra Open SAR Data: git-backed Portolan mirror

The metadata of a Portolan catalog of every collect in the Umbra Open Data
Program bucket (`s3://umbra-open-data-catalog`, `us-west-2`), published to
Source Cooperative at `s3://portolan-mirrors/umbra-open-data` and served at
<https://data.source.coop/portolan-mirrors/umbra-open-data/catalog.json>.
Tracking issue: [portolan-data#164](https://github.com/portolan-sdi/portolan-data/issues/164).
Contact: nissim@radiant.earth.

The imagery (about 386 TB) is never copied. Items link it in place.

## What is tracked and what is generated

| Path | Tracked | Published | Made by |
|---|---|---|---|
| `catalog/catalog.json`, `catalog/**/README.md`, `catalog/**/AGENTS.md` at root and collection level | yes | yes | hand-written |
| `catalog/umbra-sar/collection.json` | yes | yes | hand-written; `tools/assemble.py` owns `extent`, `summaries`, `updated`, the year `child` links, the navigation links and the by-year style description |
| `catalog/umbra-sar/README.md` | yes | yes | hand-written, except the block between the `assemble:counts` markers, which `tools/assemble.py` regenerates |
| `catalog/umbra-sar/styles/by-year.json` | yes | yes | hand-written; `tools/assemble.py` owns the year color match and the description |
| `catalog/umbra-sar/styles/by-platform.json` | yes | yes | `tools/assemble.py`, from by-year.json with a match on the satellites present |
| `catalog/umbra-sar/styles/*.json`, `catalog/umbra-sar/thumbnail.png` | yes | yes | hand-written styles; thumbnail from the `portolan-thumbnails` skill |
| `catalog/umbra-sar/<YYYY>/...` (year and month subcatalogs, item JSON) | no (ignored) | yes | `tools/assemble.py` |
| `catalog/umbra-sar/items.parquet` | no | yes | `tools/assemble.py` |
| `catalog/umbra-sar/footprints.{parquet,pmtiles}` | no | yes | `tools/footprints.py` |
| `work/` (listing, metadata cache, item index, build report) | no | no | `tools/list_bucket.py`, `tools/fetch_metadata.py`, `tools/build_index.py` |

Never commit the item JSON or the Parquet and PMTiles files. Edit the tools, not
their output.

## Rebuild

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python tools/list_bucket.py      # list the bucket (anonymous), ~1 min
.venv/bin/python tools/fetch_metadata.py   # fetch the per-collect JSON, ~2 min
.venv/bin/python tools/build_index.py      # one item per collect -> work/items/
.venv/bin/python tools/assemble.py         # items.parquet, subcatalogs, item JSON
.venv/bin/python tools/footprints.py       # footprints.parquet and .pmtiles
.venv/bin/python tools/cog_check.py        # optional: COG spot-check of GEC and CSI
.venv/bin/python tests/test_build_index.py # offline tests of the copy grouping
.venv/bin/python tests/test_sync.py        # offline tests of the change detection
python3 tests/run_all.py                   # the gates
```

`tippecanoe`, `gpio` and GDAL must be on `PATH`. The gates also need `rashid`
(`pip install 'rashid>=0.5.2,<0.6.0'`) and `stac-node-validator`
(`npm install --global stac-node-validator@2.0.0`). The thumbnail only needs
re-rendering when the footprints change a lot (`portolan-thumbnails` skill).

## Decisions

- **One item per collect.** Copies are grouped on Umbra's collect id, because two
  copies of one collect often differ by a second or two in their folder name. The
  canonical copy and its alternates are recorded in `uod:*` properties. The
  published `catalog/umbra-sar/README.md` documents the rule.
- **Items are built from the bucket, not from Umbra's `stac/` tree**, which reaches
  only part of the archive and has empty asset hrefs. The tree is read as a
  cross-check and linked with `rel: canonical`.
- **No checksums.** The bucket's ETags are multipart hashes, so `file:checksum`
  would need the full 386 TB. `file:size` comes from the listing. PTL-AST-003
  warnings are expected.
- **No overview COG.** The collects are small, scattered spots; a world mosaic
  would be empty. The footprint PMTiles is the collection-level map. PTL-VIZ-007
  is a warning and is expected.

## Sync (how this mirror stays current)

`.github/workflows/sync.yml` runs daily at 06:41 UTC, and on demand with `force`
and `dry_run` inputs. `tools/sync.py` lists the upstream bucket and compares it on
(key, size, ETag) with the listing the published index was built from, stored at
`s3://us-west-2.opendata.source.coop/portolan-mirrors/umbra-open-data/sync/listing.parquet`
(served at `https://data.source.coop/portolan-mirrors/umbra-open-data/sync/listing.parquet`).
No difference: the run stops. A difference: it fetches the new and replaced JSON
files (the metadata cache persists through `actions/cache`), rebuilds with
`build_index.py`, `assemble.py` and `footprints.py`, runs `tests/run_all.py`, then
publishes the catalog and, last, the new state listing. A second job commits the
tracked files the rebuild rewrites (`catalog/catalog.json`,
`catalog/umbra-sar/collection.json`, `catalog/umbra-sar/README.md`,
`catalog/umbra-sar/styles/by-year.json`, `catalog/umbra-sar/styles/by-platform.json`). `check-docs.yml` runs every documented
query against the published index weekly. A
third opens or updates one "Scheduled sync failed" issue.

Credentials: the job assumes the org-wide role
`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors` through GitHub OIDC
(`id-token: write`). No repository secret is involved.

What to check when it fails:

- **Gates failed.** Nothing was published. Fix the tools against the new data and
  run the workflow with `force`.
- **A new year or satellite has no color.** `assemble.py` stops; add it to
  `YEAR_COLORS` or `PLATFORM_COLORS`.
- **Commit job failed after a publish.** The bucket is ahead of git and CI's
  `--from-published` diff fails. Rerun the commit job from the run page.
- **The schedule stopped.** GitHub disables a schedule after 60 days with no
  repository activity. Re-enable it in the Actions tab.

The sync never re-renders the thumbnail and never deletes: an item Umbra removes
leaves the index and the month catalog, and its old JSON stays unlinked.

Run it locally:

```bash
.venv/bin/python tools/sync.py           # detect; rebuild only if changed
.venv/bin/python tools/sync.py --force   # a fresh checkout: always build the tree
python3 tests/run_all.py                 # after a rebuild; needs the tree
```

## Publishing by hand

CI publishes on every sync. To publish a local rebuild, use the source-coop CLI
credentials and the gateway:

```bash
eval "$(~/.cargo/bin/source-coop creds --format env)"
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy            # dry run
# the state only after the catalog upload succeeded
env -u AWS_PROFILE .venv/bin/python tools/publish.py --via-proxy --confirm \
  && env -u AWS_PROFILE .venv/bin/python tools/publish_state.py --via-proxy --confirm
```

`tools/publish.py` (from firms-catalog) syncs `catalog/`, uploads only changed
files and never deletes. This repository does not use `portolan push`.

## CI

`ci.yml` lints the tools, runs `tests/test_build_index.py` and `tests/test_sync.py` (offline fixtures of
the copy grouping and the change detection), and cannot see the generated files, so it first runs
`tools/assemble.py --from-published`, which rebuilds the subcatalogs and item JSON
from the published `items.parquet`. The gates then check the whole tree, with
`CI_LIGHT=1` for the Parquet and PMTiles hrefs.

## Skills

`portolan:git-backed-catalog`, `portolan:portolan-bootstrap`,
`portolan:portolan-thumbnails`, `portolan:catalog-grader`.
