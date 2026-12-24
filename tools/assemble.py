#!/usr/bin/env python3
"""Write the generated part of the catalog from the item index.

Input, one of:
  work/items/umbra-sar.ndjson        made by build_index.py (the default)
  --from-published                   the published items.parquet, for CI

Output, all under catalog/umbra-sar/:
  items.parquet                      the stac-geoparquet item mirror, Hilbert-sorted
  <YYYY>/catalog.json, README.md, AGENTS.md            one subcatalog per year
  <YYYY>/<YYYY-MM>/catalog.json, README.md, AGENTS.md  one subcatalog per month
  <YYYY>/<YYYY-MM>/<id>/<id>.json                      one item per collect
and, in the tracked collection.json, the fields this script owns: extent,
summaries, the year `child` links and the navigation links.

The item JSON is written from the Parquet rows read back, so the mirror and the
items cannot drift (PORTO-FMT-042). The year directories are generated and
ignored by git; the CI gate rebuilds them from the published items.parquet.

Run: .venv/bin/python tools/assemble.py [--from-published]
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import shutil
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import rustac

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish import load_config  # noqa: E402
from umbra_common import ITEMS_NDJSON, REPORT, ROOT  # noqa: E402

CATALOG = ROOT / "catalog"
COLLECTION_ID = "umbra-sar"
COLL = CATALOG / COLLECTION_ID
CONFIG = load_config()
PUBLIC_BASE = CONFIG["public_base"].rstrip("/")
REPO = "https://github.com/portolan-mirrors/umbra-open-data"
ABOUT = "https://source.coop/portolan-mirrors/umbra-open-data"
BROWSER = "https://browser.portolan-sdi.org/#/external/"
PARQUET_URL = f"{PUBLIC_BASE}/{COLLECTION_ID}/items.parquet"
SQL_PARQUET = PARQUET_URL


def browser_url(rel: str) -> str:
    """The data browser page for a published JSON document."""
    return BROWSER + f"{PUBLIC_BASE}/{rel}".split("://", 1)[1]


def nav_links(rel: str) -> list[dict]:
    """The four navigation links every catalog and collection carries."""
    return [
        {"rel": "alternate", "href": browser_url(rel), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": REPO + "/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": ABOUT, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_markdown(rel: str) -> str:
    return (f"[Open in data browser]({browser_url(rel)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({ABOUT})")


def upsert_links(doc: dict, owned_rels: set[str], new: list[dict]) -> None:
    """Replace the links this script owns, keep every other link in place."""
    kept = [link for link in doc.get("links", []) if link.get("rel") not in owned_rels]
    doc["links"] = kept + new


def dump(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def hilbert(x: float, y: float, order: int = 16) -> int:
    """Hilbert index of a lon/lat point on a 2^order grid."""
    n = 1 << order
    xi = min(n - 1, int((x + 180) / 360 * n))
    yi = min(n - 1, int((y + 90) / 180 * n))
    d = 0
    s = n >> 1
    while s:
        rx = 1 if xi & s else 0
        ry = 1 if yi & s else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                xi, yi = s - 1 - xi, s - 1 - yi
            xi, yi = yi, xi
        s >>= 1
    return d


def md_value(value) -> str:
    """An upstream value made safe to embed in one Markdown line.

    Site names and modes come from Umbra's folder names and metadata. A
    newline or backtick in one could open a code fence, and the documented
    query check runs fenced SQL, so both are neutralized.
    """
    return " ".join(str(value).split()).replace("`", "'").replace("|", "\\|")


def month_name(ym: str) -> str:
    year, month = ym.split("-")
    return f"{calendar.month_name[int(month)]} {year}"


def fmt_res(props: dict) -> str:
    r, a = props.get("sar:resolution_range"), props.get("sar:resolution_azimuth")
    return f"{r:.2f} × {a:.2f}" if r is not None and a is not None else "—"


def load_items(from_published: bool) -> list[dict]:
    if from_published:
        # Download the published mirror into place; the item JSON is then
        # written from its rows, exactly as a local build does.
        tmp = COLL / "items.parquet.part"
        with urllib.request.urlopen(PARQUET_URL, timeout=120) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh)
        tmp.replace(COLL / "items.parquet")
        return rustac.read_sync(str(COLL / "items.parquet"))["features"]
    with open(ITEMS_NDJSON) as fh:
        return [json.loads(line) for line in fh]


def write_parquet(items: list[dict]) -> list[dict]:
    """Write items.parquet in Hilbert order and return the rows read back."""
    def key(item):
        x0, y0, x1, y1 = item["bbox"]
        return hilbert((x0 + x1) / 2, (y0 + y1) / 2), item["id"]

    ordered = sorted(items, key=key)
    for item in ordered:
        item["links"] = []
    out = COLL / "items.parquet"
    rustac.write_sync(str(out), ordered)
    return rustac.read_sync(str(out))["features"]


def item_links() -> list[dict]:
    return [
        {"rel": "root", "href": "../../../../catalog.json", "type": "application/json",
         "title": "Umbra Open SAR Data"},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
        {"rel": "collection", "href": "../../../collection.json", "type": "application/json",
         "title": "Umbra SAR collects"},
    ]


def month_docs(year: str, ym: str, items: list[dict]) -> tuple[str, str]:
    name = month_name(ym)
    rel = f"{COLLECTION_ID}/{year}/{ym}/catalog.json"
    modes = Counter(it["properties"].get("sar:instrument_mode") for it in items)
    sites = Counter(it["properties"].get("uod:site") for it in items if it["properties"].get("uod:site"))
    lines = [
        f"# Umbra SAR collects, {name}",
        "",
        nav_markdown(rel),
        "",
        f"The {len(items):,} collects in this mirror whose acquisition started in {name} (UTC).",
        "Each item links the collect's products in place in the Umbra Open Data bucket on AWS.",
        "The data is licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) by Umbra Space.",
        "See the [collection README](../../README.md) for the provenance and the asset roles,",
        "and this folder's [agent guide](AGENTS.md) before querying.",
        "",
        "Imaging modes: " + ", ".join(f"{md_value(m)} {n:,}" for m, n in modes.most_common()) + ".",
    ]
    if sites:
        lines.append("Most frequent `uod:site` folders: "
                     + ", ".join(f"{md_value(s)} ({n})" for s, n in sites.most_common(5)) + ".")
    lines += [
        "",
        "| Collect | Start (UTC) | Platform | Site folder | Resolution, range × azimuth (m) |",
        "|---|---|---|---|---|",
    ]
    for it in items:
        p = it["properties"]
        site = md_value(p.get("uod:site") or "—")
        lines.append(
            f"| [{it['id']}]({it['id']}/{it['id']}.json) | {p['datetime']} | {p['platform']} "
            f"| {site} | {fmt_res(p)} |")
    readme = "\n".join(lines) + "\n"
    agents = "\n".join([
        f"# Agent guide: Umbra SAR collects, {name}",
        "",
        f"This subcatalog only groups the {len(items):,} item JSON files for {name} so the data",
        "browser can page through them. Do not crawl it to query collects. Read the",
        "collection's [agent guide](../../AGENTS.md), and query `items.parquet`, which holds",
        "every item of every month in one file:",
        "",
        "```sql",
        "INSTALL spatial; LOAD spatial;",
        "SELECT id, datetime, \"sar:instrument_mode\", assets.gec.href AS gec",
        f"FROM read_parquet('{SQL_PARQUET}')",
        f"WHERE strftime(datetime AT TIME ZONE 'UTC', '%Y-%m') = '{ym}'",
        "ORDER BY datetime",
        "LIMIT 5;",
        "```",
        "",
    ])
    return readme, agents


def year_docs(year: str, months: dict[str, list[dict]]) -> tuple[str, str]:
    rel = f"{COLLECTION_ID}/{year}/catalog.json"
    total = sum(len(v) for v in months.values())
    lines = [
        f"# Umbra SAR collects, {year}",
        "",
        nav_markdown(rel),
        "",
        f"The {total:,} collects in this mirror whose acquisition started in {year} (UTC),",
        "grouped by month. The data is licensed",
        "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) by Umbra Space. See the",
        "[collection README](../README.md) for the provenance and the asset roles, and this",
        "folder's [agent guide](AGENTS.md) before querying.",
        "",
        "| Month | Collects | Docs |",
        "|---|---:|---|",
    ]
    for ym in sorted(months):
        lines.append(
            f"| [{month_name(ym)}]({browser_url(f'{COLLECTION_ID}/{year}/{ym}/catalog.json')}) "
            f"| {len(months[ym]):,} | [README]({ym}/README.md) |")
    agents = "\n".join([
        f"# Agent guide: Umbra SAR collects, {year}",
        "",
        f"This subcatalog only groups the monthly subcatalogs of {year}. Do not crawl it to query",
        "collects. Read the collection's [agent guide](../AGENTS.md), and query `items.parquet`:",
        "",
        "```sql",
        "SELECT strftime(datetime AT TIME ZONE 'UTC', '%Y-%m') AS month, count(*) AS collects",
        f"FROM read_parquet('{SQL_PARQUET}')",
        f"WHERE year(datetime AT TIME ZONE 'UTC') = {year}",
        "GROUP BY 1 ORDER BY 1;",
        "```",
        "",
    ])
    return "\n".join(lines) + "\n", agents


COUNTS_BEGIN = "<!-- assemble:counts:begin (generated by tools/assemble.py on every rebuild) -->"
COUNTS_END = "<!-- assemble:counts:end -->"


def write_counts(rows: list[dict], by_month: dict) -> None:
    """Regenerate the counts block of the collection README from the rows."""
    path = COLL / "README.md"
    text = path.read_text()
    i, j = text.index(COUNTS_BEGIN), text.index(COUNTS_END)
    lines = ["", "The result at the latest rebuild:", "", "| year | collects |", "|---:|---:|"]
    for y in sorted(by_month):
        lines.append(f"| {y} | {sum(len(v) for v in by_month[y].values()):,} |")
    dup = sum(1 for r in rows if r["properties"].get("uod:copies", 1) > 1)
    lines += ["", f"{dup:,} of the {len(rows):,} collects are published in more than one bucket "
              "folder and are one item each here.", ""]
    path.write_text(text[:i + len(COUNTS_BEGIN)] + "\n".join(lines) + text[j:])


UPDATED: str | None = None  # the collection's updated, copied into each subcatalog


def subcatalog(cid: str, title: str, description: str, rel: str, root_href: str,
               children: list[dict]) -> dict:
    doc = {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": ["https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"],
        "id": cid,
        "title": title,
        "description": description,
        **({"updated": UPDATED} if UPDATED else {}),
        "links": [
            {"rel": "root", "href": root_href, "type": "application/json",
             "title": "Umbra Open SAR Data"},
            {"rel": "parent", "href": "../" + ("catalog.json" if rel.count("/") > 2 else "collection.json"),
             "type": "application/json"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown",
             "title": "README"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
             "title": "Agent guide"},
            *children,
            *nav_links(rel),
        ],
    }
    return doc


# Fixed per year, so a year keeps its color when a later one is added.
YEAR_COLORS = {
    "2023": ("#4c6ef5", "blue"), "2024": ("#12b886", "green"),
    "2025": ("#f59f00", "amber"), "2026": ("#e03131", "red"),
    "2027": ("#7048e8", "violet"), "2028": ("#0c8599", "teal"),
    "2029": ("#d6336c", "pink"), "2030": ("#5c940d", "olive"),
}
OTHER_YEAR = "#adb5bd"


def year_style(years: list[str], coll: dict) -> None:
    """Point the by-year style's color match at exactly the years present.

    Every legend entry must hold collects and every collect must have an
    entry, so the match is regenerated from the data on every build.
    """
    missing = [y for y in years if y not in YEAR_COLORS]
    if missing:
        sys.exit(f"no color for year(s) {missing}: add them to YEAR_COLORS")
    path = COLL / "styles" / "by-year.json"
    style = json.loads(path.read_text())
    match = ["match", ["get", "year"]]
    for y in years:
        match += [int(y), YEAR_COLORS[y][0]]
    match.append(OTHER_YEAR)
    for layer in style["layers"]:
        for prop, value in layer.get("paint", {}).items():
            if isinstance(value, list) and value[:2] == ["match", ["get", "year"]]:
                layer["paint"][prop] = match
    names = ", ".join(f"{YEAR_COLORS[y][1]} {y}" for y in years)
    description = (
        f"Points, then footprints from zoom 6, colored by the year the collect started: {names}. "
        "Sites Umbra revisits show as stacked footprints of several colors.")
    coll["assets"]["style-by-year"]["description"] = description
    style.setdefault("metadata", {})["description"] = description
    dump(path, style)


# One color per satellite, in launch order; a new satellite needs an entry.
PLATFORM_COLORS = {
    "umbra-04": ("#4c6ef5", "blue"), "umbra-05": ("#12b886", "green"),
    "umbra-06": ("#f59f00", "amber"), "umbra-07": ("#e03131", "red"),
    "umbra-08": ("#7048e8", "violet"), "umbra-09": ("#0c8599", "teal"),
    "umbra-10": ("#d6336c", "pink"), "umbra-11": ("#5c940d", "olive"),
    "umbra-12": ("#495057", "dark grey"), "umbra-13": ("#e8590c", "orange"),
    "umbra-14": ("#1971c2", "dark blue"), "umbra-15": ("#2b8a3e", "dark green"),
}


def platform_style(platforms: list[str], coll: dict) -> None:
    """Write the by-platform style from the by-year one, matching exactly the
    satellites present (every legend entry holds collects)."""
    missing = [p for p in platforms if p not in PLATFORM_COLORS]
    if missing:
        sys.exit(f"no color for platform(s) {missing}: add them to PLATFORM_COLORS")
    style = json.loads((COLL / "styles" / "by-year.json").read_text())
    match = ["match", ["get", "platform"]]
    for p in platforms:
        match += [p, PLATFORM_COLORS[p][0]]
    match.append(OTHER_YEAR)
    for layer in style["layers"]:
        for prop, value in layer.get("paint", {}).items():
            if isinstance(value, list) and value[:2] == ["match", ["get", "year"]]:
                layer["paint"][prop] = match
    style["name"] = "Umbra collects by satellite"
    names = ", ".join(f"{PLATFORM_COLORS[p][1]} {p}" for p in platforms)
    description = (f"Points, then footprints from zoom 6, colored by the satellite that made the collect: {names}.")
    style.setdefault("metadata", {})["description"] = description
    dump(COLL / "styles" / "by-platform.json", style)
    coll["assets"]["style-by-platform"] = {
        "href": "./styles/by-platform.json",
        "type": "application/vnd.mapbox.style+json",
        "roles": ["style"],
        "title": "Collects by satellite",
        "description": description,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-published", action="store_true",
                        help="read the published items.parquet instead of work/items")
    args = parser.parse_args()

    items = load_items(args.from_published)
    for old in COLL.iterdir():
        if old.is_dir() and old.name.isdigit():
            shutil.rmtree(old)
    rows = items if args.from_published else write_parquet(items)

    global UPDATED
    coll_path = COLL / "collection.json"
    coll = json.loads(coll_path.read_text())
    if not args.from_published and REPORT.exists():
        # the time of the latest index rebuild
        coll["updated"] = json.loads(REPORT.read_text())["built"].replace("+00:00", "Z")
    UPDATED = coll.get("updated")

    by_month: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for row in sorted(rows, key=lambda r: (r["properties"]["datetime"], r["id"])):
        ym = row["properties"]["datetime"][:7]
        by_month[ym[:4]][ym].append(row)

    for year, months in sorted(by_month.items()):
        ydir = COLL / year
        for ym, its in sorted(months.items()):
            mdir = ydir / ym
            for it in its:
                it = dict(it)
                it["links"] = item_links()
                dump(mdir / it["id"] / f"{it['id']}.json", it)
            readme, agents = month_docs(year, ym, its)
            (mdir / "README.md").write_text(readme)
            (mdir / "AGENTS.md").write_text(agents)
            children = [{"rel": "item", "href": f"./{it['id']}/{it['id']}.json",
                         "type": "application/geo+json", "title": it["id"]} for it in its]
            dump(mdir / "catalog.json", subcatalog(
                f"{COLLECTION_ID}-{ym}", f"Umbra SAR collects, {month_name(ym)}",
                f"The {len(its):,} Umbra SAR collects whose acquisition started in "
                f"{month_name(ym)} (UTC). Read the [agent guide](AGENTS.md) before querying.",
                f"{COLLECTION_ID}/{year}/{ym}/catalog.json", "../../../catalog.json", children))
        readme, agents = year_docs(year, months)
        (ydir / "README.md").write_text(readme)
        (ydir / "AGENTS.md").write_text(agents)
        children = [{"rel": "child", "href": f"./{ym}/catalog.json", "type": "application/json",
                     "title": f"{month_name(ym)} ({len(months[ym]):,} collects)"}
                    for ym in sorted(months)]
        total = sum(len(v) for v in months.values())
        dump(ydir / "catalog.json", subcatalog(
            f"{COLLECTION_ID}-{year}", f"Umbra SAR collects, {year}",
            f"The {total:,} Umbra SAR collects whose acquisition started in {year} (UTC), "
            "in one subcatalog per month. Read the [agent guide](AGENTS.md) before querying.",
            f"{COLLECTION_ID}/{year}/catalog.json", "../../catalog.json", children))

    # the fields of the tracked collection.json that this script owns
    xs0, ys0, xs1, ys1 = zip(*(r["bbox"] for r in rows))
    starts = sorted(r["properties"]["start_datetime"] for r in rows)
    ends = sorted(r["properties"].get("end_datetime") or r["properties"]["datetime"] for r in rows)
    coll["extent"] = {
        "spatial": {"bbox": [[min(xs0), min(ys0), max(xs1), max(ys1)]]},
        "temporal": {"interval": [[starts[0], ends[-1]]]},
    }

    def values(field):
        return sorted({r["properties"][field] for r in rows if r["properties"].get(field) is not None})

    def span(field):
        vals = [r["properties"][field] for r in rows if r["properties"].get(field) is not None]
        # rounded outward, so every item value falls inside the range
        return {"minimum": math.floor(min(vals) * 1e4) / 1e4, "maximum": math.ceil(max(vals) * 1e4) / 1e4}

    coll["summaries"] = {
        "constellation": ["umbra"],
        "platform": values("platform"),
        "instruments": ["sar"],
        "sar:instrument_mode": values("sar:instrument_mode"),
        "sar:frequency_band": values("sar:frequency_band"),
        "sar:product_type": values("sar:product_type"),
        "sar:polarizations": sorted({p for r in rows for p in r["properties"].get("sar:polarizations", [])}),
        "sar:observation_direction": values("sar:observation_direction"),
        "sat:orbit_state": values("sat:orbit_state"),
        "sar:resolution_range": span("sar:resolution_range"),
        "sar:resolution_azimuth": span("sar:resolution_azimuth"),
        "view:incidence_angle": span("view:incidence_angle"),
        "uod:location": values("uod:location"),
    }
    years = sorted(by_month)
    write_counts(rows, by_month)
    year_style(years, coll)
    platform_style(values("platform"), coll)
    upsert_links(coll, {"child", "alternate", "vcs", "issues", "about"}, [
        *({"rel": "child", "href": f"./{y}/catalog.json", "type": "application/json",
           "title": f"{y} ({sum(len(v) for v in by_month[y].values()):,} collects)"} for y in years),
        *nav_links(f"{COLLECTION_ID}/collection.json"),
    ])
    dump(coll_path, coll)

    root_path = CATALOG / "catalog.json"
    root = json.loads(root_path.read_text())
    upsert_links(root, {"alternate", "vcs", "issues", "about"}, nav_links("catalog.json"))
    if coll.get("updated"):
        root["updated"] = coll["updated"]
    dump(root_path, root)

    print(f"{len(rows):,} items in {sum(len(m) for m in by_month.values())} months, "
          f"years {', '.join(f'{y}: {sum(len(v) for v in by_month[y].values()):,}' for y in years)}")


if __name__ == "__main__":
    main()
