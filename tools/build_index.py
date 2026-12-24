#!/usr/bin/env python3
"""Build one STAC item per Umbra collect from the bucket listing.

Inputs (made by list_bucket.py and fetch_metadata.py):
  work/listing/objects.parquet   every object key under the collect prefixes
  work/meta/<key>                every .json object, fetched by key

Outputs:
  work/items/umbra-sar.ndjson    one STAC item per collect, without links
  work/items/build-report.json   counts, duplicates and every skipped file

Method, in order:

1. Group product files into copies. A copy is the set of files in one
   directory that share a collect stem, <YYYY-MM-DD-HH-MM-SS>_<UMBRA-NN>.
   Files outside this pattern are listed in the report as unindexed.
2. Read each copy's own metadata. The first usable one (a valid footprint and
   a time) wins: an Umbra STAC item (.stac.v2.json, _STAC-METADATA.json,
   <stem>.json), the Umbra extended metadata (_METADATA.json), the processor
   summary (_MM.json), the SICD XML at the end of the SICD NITF (one ranged
   read), then the GEC GeoTIFF bounds. The static STAC tree is never a source.
   A failed remote read fails the build.
3. Group copies into collects: copies that share an Umbra collect id or a
   stem are one collect (transitively). Its canonical copy is the one with a
   GEC, then the most product files, then sar-data/tasks/ before
   sar-data/task-data/ before open-data/, then the lowest key. The other
   copies are listed in uod:alternate_prefixes.
4. Cross-check against the static STAC tree: every stac/ item is matched to a
   collect by asset href, or by platform and start time within 5 seconds.

Run: .venv/bin/python tools/build_index.py
"""
from __future__ import annotations

import ast
import http.client
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlparse

import pyarrow.parquet as pq
from shapely.geometry import mapping, shape
from shapely.geometry.polygon import orient
from shapely.validation import make_valid

from umbra_common import (
    BUCKET,
    DATA_PREFIXES,
    ITEMS_NDJSON,
    LISTING,
    META,
    REPORT,
    STAC_PREFIX,
    STEM_RE,
    href,
    location_of,
)

# Product suffix (after the stem) -> asset key. Order inside a key is the
# preference when one copy holds two files for the same asset.
SUFFIX_ASSET = {
    "_GEC.tif": "gec",
    ".tif": "gec",
    "_MM.tif": "gec",
    "_SICD.nitf": "sicd",
    "_SICD_MM.nitf": "sicd",
    "_SIDD.nitf": "sidd",
    "_SIDD_MM.nitf": "sidd",
    "_CPHD.cphd": "cphd",
    ".cphd": "cphd",
    "_MM.cphd": "cphd",
    "_CSI.tif": "csi",
    "_CSI_MM.tif": "csi",
    "_CSI-SIDD.nitf": "csi-sidd",
    "_CSI_SIDD_MM.nitf": "csi-sidd",
    "_DI-GIF.gif": "di-gif",
    "_METADATA.json": "metadata",
    ".stac.v2.json": "umbra-stac",
    ".stac.v2.stac.v2.json": "umbra-stac",
    "_STAC-METADATA.json": "umbra-stac",
    ".json": "umbra-stac",
    "_MM.json": "processor-summary",
}

COG = "image/tiff; application=geotiff; profile=cloud-optimized"
NITF = "application/vnd.nitf"
ASSET_INFO = {
    "gec": (COG, ["data"], "GEC (COG)",
            "Geo-Ellipsoid Corrected (GEC) GeoTIFF: Umbra's detected (amplitude) image, projected to a surface at constant height above the WGS 84 ellipsoid. Sampled files are cloud-optimized."),
    "sicd": (NITF, ["data"], "SICD (NITF)",
             "Sensor Independent Complex Data: the complex image with its phase, in the NGA SICD standard, in a NITF container."),
    "sidd": (NITF, ["data"], "SIDD (NITF)",
             "Sensor Independent Derived Data: a derived (detected) image product in the NGA SIDD standard, in a NITF container."),
    "cphd": ("application/octet-stream", ["data"], "CPHD",
             "Compensated Phase History Data, the raw phase history before image formation "
             "([NGA standard](https://nsgreg.nga.mil/doc/view?i=4638))."),
    "csi": (COG, ["data"], "CSI (COG)",
            "Color Sub-Aperture Image: three sub-aperture images combined into one RGB cloud-optimized GeoTIFF that shows dynamic scene content over the collection."),
    "csi-sidd": (NITF, ["data"], "CSI SIDD (NITF)",
                 "The Color Subaperture Image as SIDD, in a NITF container."),
    "di-gif": ("image/gif", ["visual"], "DI-GIF",
               "Animated GIF that Umbra ships with a few collects under the name DI-GIF. Umbra's product guide does not document it."),
    "metadata": ("application/json", ["metadata"], "Umbra extended metadata",
                 "Umbra's per-collect metadata ([schema](https://docs.canopy.umbra.space/reference/get_schema))."),
    "umbra-stac": ("application/geo+json", ["metadata"], "Umbra STAC item",
                   "The STAC item Umbra ships beside the products. Its asset hrefs point at Umbra's internal buckets."),
    "processor-summary": ("application/json", ["metadata"], "Umbra processor summary",
                          "Processor quality and geometry summary that Umbra ships with a few collects."),
}
ASSET_ORDER = list(ASSET_INFO)
# sar:product_type of the item: its first product in this order
PRODUCT_TYPE = {"gec": "GEC", "sicd": "SICD", "sidd": "SIDD", "cphd": "CPHD"}
SUFFIX_RANK = {suffix: i for i, suffix in enumerate(SUFFIX_ASSET)}

LOCATION_RANK = {"sar-data/tasks": 0, "sar-data/task-data": 1, "open-data": 2}
STAC_MATCH_SECONDS = 5
MAX_COLLECT_SECONDS = 600
# a copy with no collect id joins a collect of the same satellite whose
# start time is this close: copies of one collect share the start time
SAME_START_SECONDS = 1.0
ACQUISITION_PREFIXES = ("view:", "sat:", "sar:observation_direction", "sar:polarizations",
                        "sar:instrument_mode", "sar:frequency_band")
# Remote reads (SICD tails, GEC headers) that failed during this build. A
# transient failure must fail the build, not silently drop a collect.
FETCH_FAILURES: list[str] = []


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.replace(" ", "T")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    text = dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return text.replace(".000Z", "Z")


def footprint(geom: dict | None):
    """A valid, counter-clockwise 2D polygon, or None."""
    if not geom:
        return None
    shp = shape(geom)
    if shp.has_z:
        from shapely import force_2d

        shp = force_2d(shp)
    if not shp.is_valid:
        shp = make_valid(shp)
    if shp.is_empty or shp.geom_type not in ("Polygon", "MultiPolygon"):
        return None
    if shp.geom_type == "Polygon":
        shp = orient(shp)
    return shp


def ghz(value):
    """sar:center_frequency is GHz. Some Umbra items carry Hz."""
    if value is None:
        return None
    value = float(value)
    return value / 1e9 if value > 1e6 else value


def lower(value):
    return value.lower() if isinstance(value, str) else value


def from_umbra_stac(doc: dict) -> dict:
    p = doc.get("properties", {})
    return {
        "source": "umbra-stac",
        "collect_id": p.get("umbra:collect_id"),
        "task_id": p.get("umbra:task_id"),
        "geometry": doc.get("geometry"),
        "start": parse_time(p.get("start_datetime") or p.get("datetime")),
        "end": parse_time(p.get("end_datetime")),
        "datetime": parse_time(p.get("datetime")),
        "props": {
            "sar:instrument_mode": p.get("sar:instrument_mode"),
            "sar:frequency_band": p.get("sar:frequency_band"),
            "sar:center_frequency": ghz(p.get("sar:center_frequency")),
            "sar:polarizations": p.get("sar:polarizations"),
            "sar:resolution_range": p.get("sar:resolution_range"),
            "sar:resolution_azimuth": p.get("sar:resolution_azimuth"),
            "sar:looks_range": p.get("sar:looks_range"),
            "sar:looks_azimuth": p.get("sar:looks_azimuth"),
            "sar:observation_direction": lower(p.get("sar:observation_direction")),
            "sat:orbit_state": lower(p.get("sat:orbit_state")),
            "view:incidence_angle": p.get("view:incidence_angle"),
            "view:azimuth": p.get("view:azimuth"),
            "umbra:grazing_angle_degrees": p.get("umbra:grazing_angle_degrees"),
            "umbra:slant_range_meters": p.get("umbra:slant_range_meters"),
            "umbra:squint_angle_degrees_off_broadside": p.get("umbra:squint_angle_degrees_off_broadside"),
            "processing:version": p.get("processing:version")
            or next(iter((p.get("processing:software") or {}).values()), None),
        },
    }


def from_umbra_metadata(doc: dict) -> dict:
    c = doc["collects"][0]
    res = c.get("maxGroundResolution") or {}
    return {
        "source": "metadata",
        "collect_id": c.get("id"),
        "task_id": c.get("taskId"),
        "geometry": c.get("footprintPolygonLla"),
        "start": parse_time(c.get("startAtUTC")),
        "end": parse_time(c.get("endAtUTC")),
        "datetime": parse_time(c.get("startAtUTC")),
        "props": {
            "sar:instrument_mode": doc.get("imagingMode"),
            "sar:frequency_band": c.get("radarBand"),
            "sar:center_frequency": ghz(c.get("radarCenterFrequencyHz")),
            "sar:polarizations": c.get("polarizations"),
            "sar:resolution_range": res.get("rangeMeters"),
            "sar:resolution_azimuth": res.get("azimuthMeters"),
            "sar:observation_direction": lower(c.get("observationDirection")),
            "sat:orbit_state": lower(c.get("satelliteTrack")),
            "view:incidence_angle": c.get("angleIncidenceDegrees"),
            "umbra:grazing_angle_degrees": c.get("angleGrazingDegrees"),
            "umbra:slant_range_meters": c.get("slantRangeMeters"),
            "umbra:product_sku": doc.get("productSku"),
            "umbra:scene_size": c.get("sceneSize"),
        },
    }


def from_processor_summary(doc: dict) -> dict:
    qa = ast.literal_eval(doc["qa"]) if isinstance(doc.get("qa"), str) else doc.get("qa", {})
    geom = doc.get("scene_extent_geojson")
    geom = ast.literal_eval(geom) if isinstance(geom, str) else geom
    if geom and "type" not in geom:
        geom = {"type": "Polygon", **geom}
    return {
        "source": "processor-summary",
        "collect_id": qa.get("collect_id"),
        "task_id": None,
        "geometry": geom,
        "start": parse_time(qa.get("collect_start_utc")),
        "end": parse_time(qa.get("collect_end_utc")),
        "datetime": parse_time(qa.get("collect_start_utc")),
        "props": {"sar:instrument_mode": "SPOTLIGHT"
                  if "Spotlight" in str(qa.get("collect_type")) else None},
    }


# Declare an extension only when the item carries the fields its schema needs.
EXTENSIONS = (
    ("https://stac-extensions.github.io/sar/v1.0.0/schema.json",
     ("sar:instrument_mode", "sar:frequency_band", "sar:polarizations", "sar:product_type"), all),
    ("https://stac-extensions.github.io/sat/v1.0.0/schema.json", ("sat:orbit_state",), any),
    ("https://stac-extensions.github.io/view/v1.0.0/schema.json",
     ("view:incidence_angle", "view:azimuth"), any),
    ("https://stac-extensions.github.io/processing/v1.2.0/schema.json", ("processing:version",), any),
)
FILE_EXT = "https://stac-extensions.github.io/file/v2.1.0/schema.json"


def extensions_for(props: dict) -> list[str]:
    out = [url for url, fields, test in EXTENSIONS if test(f in props for f in fields)]
    return out + [FILE_EXT]


def read_json(key: str) -> dict | None:
    path = META / key
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def usable(meta: dict | None) -> bool:
    """A metadata candidate needs a valid footprint and an acquisition time.

    Also normalizes the identifiers in place: a collect or task id that is not
    a non-empty string becomes None (the copy then groups by stem), and a
    non-string instrument mode is dropped.
    """
    if not meta or not (meta.get("start") or meta.get("datetime")):
        return False
    for field in ("collect_id", "task_id"):
        value = meta.get(field)
        meta[field] = value.strip() if isinstance(value, str) and value.strip() else None
    props = meta.setdefault("props", {})
    if not isinstance(props.get("sar:instrument_mode"), (str, type(None))):
        props.pop("sar:instrument_mode")
    try:
        return footprint(meta.get("geometry")) is not None
    except Exception:  # malformed geometry: shapely or a missing key
        return False


def stem_time(stem: str) -> datetime | None:
    try:
        return datetime.strptime(stem[:19], "%Y-%m-%d-%H-%M-%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def copy_metadata(files: dict[str, dict]) -> dict | None:
    """The first usable metadata among the copy's own sidecar files."""
    for asset in ("umbra-stac", "metadata", "processor-summary"):
        row = files.get(asset)
        if not row:
            continue
        doc = read_json(row["key"])
        if doc is None:
            continue
        meta = None
        try:
            if doc.get("type") == "Feature":
                meta = from_umbra_stac(doc)
            elif "collects" in doc:
                meta = from_umbra_metadata(doc)
            elif "qa" in doc:
                meta = from_processor_summary(doc)
        except Exception:  # malformed sidecar: try the next source
            meta = None
        if usable(meta):
            return meta
    return None


def gec_bounds(key: str) -> dict | None:
    """Footprint from the GEC GeoTIFF corners, read over HTTPS."""
    env = dict(os.environ, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR")
    out = subprocess.run(
        ["gdalinfo", "-json", "/vsicurl/" + href(key)],
        capture_output=True, text=True, env=env,
    )
    if out.returncode != 0:
        FETCH_FAILURES.append(f"{key}: gdalinfo exit {out.returncode}: {out.stderr.strip()[-300:]}")
        return None
    info = json.loads(out.stdout)
    return info.get("wgs84Extent")


SICD_TAIL_BYTES = 400_000


def sicd_metadata(key: str) -> dict | None:
    """Collect metadata from the SICD XML at the end of a SICD NITF.

    Umbra writes the SICD XML as the last segment of the NITF, so one ranged
    read of the file's tail holds it. Reads the corner points, the start time,
    the mode, the side of track and the task id.
    """
    import re
    import urllib.request

    req = urllib.request.Request(href(key), headers={"Range": f"bytes=-{SICD_TAIL_BYTES}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            tail = resp.read()
    except (OSError, http.client.HTTPException) as exc:  # incl. IncompleteRead
        FETCH_FAILURES.append(f"{key}: {exc!r}")  # reported at the end of the build
        return None
    i, j = tail.find(b"<SICD"), tail.find(b"</SICD>")
    if i < 0 or j < 0:
        return None
    xml = tail[i:j + 7].decode("utf-8", "replace")

    def tag(name):
        m = re.search(rf"<(?:\w+:)?{name}>([^<]*)<", xml)
        return m.group(1).strip() if m else None

    corners = re.search(r"<(?:\w+:)?ImageCorners>(.*?)</(?:\w+:)?ImageCorners>", xml, re.S)
    if not corners:
        return None
    pts = [(float(lon), float(lat)) for lat, lon in re.findall(
        r"<(?:\w+:)?Lat>([^<]+)</(?:\w+:)?Lat>\s*<(?:\w+:)?Lon>([^<]+)</(?:\w+:)?Lon>", corners.group(1))]
    if len(pts) < 3:
        return None
    start = parse_time(tag("CollectStart"))
    duration = tag("CollectDuration")
    end = start + timedelta(seconds=float(duration)) if start and duration else None
    side = {"L": "left", "R": "right"}.get(tag("SideOfTrack") or "")
    task = re.search(r'<(?:\w+:)?Parameter name="task_id">([^<]*)<', xml)
    return {
        "source": "sicd-xml",
        "collect_id": None,
        "task_id": task.group(1) if task else None,
        "geometry": {"type": "Polygon", "coordinates": [pts + [pts[0]]]},
        "start": start, "end": end, "datetime": start,
        "props": {"sar:instrument_mode": tag("ModeType"), "sar:observation_direction": side},
    }


def stac_tree_items(listed: set[str]) -> list[dict]:
    """Every item in the publisher's static STAC tree, linked or not.

    Only keys in the current listing count, so a stale cached file of an
    object deleted upstream is ignored.
    """
    items = []
    for key in sorted(k for k in listed if k.startswith(STAC_PREFIX) and k.endswith(".json")):
        doc = read_json(key)
        if doc and doc.get("type") == "Feature":
            doc["_key"] = key
            items.append(doc)
    return items


def stac_tree_reachable(listed: set[str]) -> set[str]:
    seen: set[str] = set()

    def walk(key: str) -> None:
        if key not in listed:
            return
        doc = read_json(key)
        if doc is None:
            return
        if doc.get("type") == "Feature":
            seen.add(key)
            return
        for link in doc.get("links", []):
            if link.get("rel") in ("child", "item"):
                walk(os.path.normpath(os.path.join(os.path.dirname(key), link["href"])))

    walk(STAC_PREFIX + "catalog.json")
    return seen


def href_key(value: str) -> str | None:
    """The bucket key an upstream asset href names, if it names this bucket."""
    if not value:
        return None
    url = urlparse(value)
    if url.scheme == "s3" and url.netloc == BUCKET:
        return unquote(url.path.lstrip("/"))
    if url.scheme in ("http", "https") and url.netloc.startswith(BUCKET + "."):
        return unquote(url.path.lstrip("/"))
    return None


def task_site(prefixes: list[str]) -> str | None:
    """The sar-data/tasks/ folder path of a collect, without stem and task uuid dirs."""
    for prefix in prefixes:
        if prefix.startswith("sar-data/tasks/"):
            parts = prefix.removeprefix("sar-data/tasks/").split("/")
            if parts and STEM_RE.match(parts[-1]):
                parts = parts[:-1]
            while parts and len(parts[-1].strip()) == 36 and parts[-1].strip().count("-") == 4:
                parts = parts[:-1]
            return "/".join(p.strip() for p in parts) or None
    return None


def fill_acquisition(props: dict, others: list[dict]) -> None:
    """Fill acquisition-level gaps in the canonical copy's properties.

    Product-level values (looks, resolution, processor version) come only
    from the canonical copy, whose files the item links.
    """
    for other in others:
        for k, v in other.items():
            if k.startswith(ACQUISITION_PREFIXES) and props.get(k) is None and v is not None:
                props[k] = v


def collect_task_id(recs: list[dict]) -> str | None:
    """The task id, preferring Umbra's JSON metadata over SICD XML.

    The SICD XML's task_id parameter can hold the collect id instead.
    """
    ranked = sorted(recs, key=lambda r: r["meta"].get("source") in ("sicd-xml", "gec-bounds"))
    return next((r["meta"]["task_id"] for r in ranked if r["meta"].get("task_id")), None)


def group_copies(records: list[dict]) -> dict[str, list[dict]]:
    """Group per-copy records into collects, canonical copy first.

    Keyed by the Umbra collect id, or "stem:<stem>" when no copy has one.
    """
    # Copies are one collect when they share an Umbra collect id, or when they
    # share a stem: one satellite cannot start two collects in the same second.
    parent = list(range(len(records)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_by: dict[str, int] = {}
    for i, rec in enumerate(records):
        for key in (rec["meta"]["collect_id"], "stem:" + rec["stem"]):
            if key is None:
                continue
            if key in first_by:
                parent[find(i)] = find(first_by[key])
            else:
                first_by[key] = i
    # A copy with no collect id (built from SICD XML or GEC bounds) and a
    # different stem joins the collect of the same satellite that started at
    # the same time.
    def start_of(rec):
        return rec["meta"].get("start") or rec["meta"].get("datetime")

    by_platform: dict[str, list[tuple]] = defaultdict(list)
    for i, rec in enumerate(records):
        if rec["meta"]["collect_id"] and start_of(rec):
            by_platform[rec["stem"].rsplit("_", 1)[1]].append((start_of(rec), i))
    for i, rec in enumerate(records):
        if rec["meta"]["collect_id"] or not start_of(rec):
            continue
        near = [(abs((t - start_of(rec)).total_seconds()), j)
                for t, j in by_platform.get(rec["stem"].rsplit("_", 1)[1], [])]
        near = [x for x in near if x[0] <= SAME_START_SECONDS]
        if near:
            parent[find(i)] = find(min(near)[1])

    groups: dict[int, list[dict]] = defaultdict(list)
    for i, rec in enumerate(records):
        groups[find(i)].append(rec)

    def rank(rec: dict):
        loc = location_of(rec["prefix"] + "/")
        products = [a for a in rec["files"] if ASSET_INFO[a][1] != ["metadata"]]
        return ("gec" not in rec["files"], -len(products), LOCATION_RANK[loc], rec["prefix"])

    by_collect: dict[str, list[dict]] = {}
    for recs in groups.values():
        recs.sort(key=rank)
        ids = [r["meta"]["collect_id"] for r in recs if r["meta"]["collect_id"]]
        by_collect[ids[0] if ids else "stem:" + recs[0]["stem"]] = recs
    return by_collect


def main() -> None:
    listing = pq.read_table(LISTING).to_pylist()
    report: dict = {"unindexed_files": [], "skipped_copies": []}

    # 1. copies
    copies: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
    for row in listing:
        key = row["key"]
        if not key.startswith(DATA_PREFIXES):
            continue
        if row["size"] == 0 and key.endswith("/"):
            continue
        directory, name = key.rsplit("/", 1)
        match = STEM_RE.match(name)
        asset = SUFFIX_ASSET.get(match.group(3)) if match else None
        if asset is None:
            report["unindexed_files"].append({"key": key, "size": row["size"]})
            continue
        stem = f"{match.group(1)}_{match.group(2).upper()}"
        files = copies[(directory, stem)]
        row = dict(row, _pref=SUFFIX_RANK[match.group(3)])
        if asset in files:
            # e.g. "<stem>.tif" beside "<stem>_GEC.tif": keep the preferred suffix
            keep, drop = sorted([files[asset], row], key=lambda r: r["_pref"])
            files[asset] = keep
            report["unindexed_files"].append(
                {"key": drop["key"], "size": drop["size"], "reason": f"second {asset} file in one copy"})
            continue
        files[asset] = row

    # publisher's STAC tree, indexed by the copy its hrefs name
    listed = {row["key"] for row in listing}
    tree = stac_tree_items(listed)
    reachable = stac_tree_reachable(listed)
    for doc in tree:
        doc["_copies"] = set()
        for asset in doc.get("assets", {}).values():
            key = href_key(asset.get("href", ""))
            if key and "/" in key:
                directory, name = key.rsplit("/", 1)
                match = STEM_RE.match(name)
                if match:
                    doc["_copies"].add((directory, f"{match.group(1)}_{match.group(2).upper()}"))

    # 2. per-copy metadata
    records = []
    for (directory, stem), files in copies.items():
        data_assets = [a for a in files if ASSET_INFO[a][1] != ["metadata"]]
        if not data_assets:
            report["skipped_copies"].append(
                {"prefix": directory, "stem": stem, "reason": "metadata only, no product files",
                 "files": sorted(r["key"].rsplit("/", 1)[1] for r in files.values())})
            continue
        meta = copy_metadata(files)
        if meta is None and "sicd" in files:
            try:
                meta = sicd_metadata(files["sicd"]["key"])
            except Exception as exc:  # malformed SICD XML
                print(f"warning: unreadable SICD XML in {directory}/{stem}: {exc}", file=sys.stderr)
                meta = None
            if meta and not (meta.get("start") or meta.get("datetime")):
                meta["start"] = meta["datetime"] = stem_time(stem)
            meta = meta if usable(meta) else None
        if meta is None and "gec" in files:
            t = stem_time(stem)
            meta = {"source": "gec-bounds", "collect_id": None, "task_id": None,
                    "geometry": gec_bounds(files["gec"]["key"]),
                    "start": t, "end": None, "datetime": t, "props": {}}
        if not usable(meta):
            report["skipped_copies"].append(
                {"prefix": directory, "stem": stem, "reason": "no footprint in any source",
                 "files": sorted(r["key"].rsplit("/", 1)[1] for r in files.values())})
            continue
        records.append({"prefix": directory, "stem": stem, "files": files, "meta": meta})

    # 3. collects
    by_collect = group_copies(records)
    stems = Counter(recs[0]["stem"] for recs in by_collect.values())

    items = []
    dropped_ends: list[str] = []
    dup_patterns = Counter()
    for collect, recs in by_collect.items():
        canon = recs[0]
        meta = canon["meta"]
        fill_acquisition(meta["props"], [r["meta"]["props"] for r in recs[1:]])
        geom = footprint(meta["geometry"])
        stem = canon["stem"]
        item_id = stem if stems[stem] == 1 else f"{stem}_{collect.removeprefix('stem:')[:8]}"
        platform = "umbra-" + stem.rsplit("-", 1)[1]
        start = meta["start"] or meta["datetime"]
        end = meta["end"]
        if end is not None and start is not None and (
                end < start or (end - start).total_seconds() > MAX_COLLECT_SECONDS):
            # Umbra's STAC end time is sometimes the task window, or corrupt
            # (years in the 2040s); a collect lasts seconds to a minute
            end = None
            dropped_ends.append(stem)
        site = task_site([r["prefix"] for r in recs])
        props = {
            "datetime": iso(start),
            "start_datetime": iso(start),
            "end_datetime": iso(end) if end else iso(start),
            "constellation": "umbra",
            "platform": platform,
            "instruments": ["sar"],
        }
        props.update({k: v for k, v in meta["props"].items() if v is not None})
        primary = next((PRODUCT_TYPE[a] for a in PRODUCT_TYPE if a in canon["files"]), None)
        if primary:
            props["sar:product_type"] = primary
        props.setdefault("sar:frequency_band", "X")
        if props.get("sar:polarizations") is None:
            props.pop("sar:polarizations", None)
        if collect.startswith("stem:"):
            props["umbra:collect_id"] = None
        else:
            props["umbra:collect_id"] = collect
        props["umbra:task_id"] = collect_task_id(recs)
        props["uod:site"] = site
        props["uod:location"] = location_of(canon["prefix"] + "/")
        props["uod:prefix"] = canon["prefix"]
        other_ids = sorted({r["meta"]["collect_id"] for r in recs
                            if r["meta"]["collect_id"] and r["meta"]["collect_id"] != collect})
        if other_ids:
            props["uod:alternate_collect_ids"] = other_ids
        props["uod:copies"] = len(recs)
        props["uod:alternate_prefixes"] = [r["prefix"] for r in recs[1:]]
        props["uod:metadata_source"] = meta["source"]
        props = {k: v for k, v in props.items() if v is not None}
        if len(recs) > 1:
            dup_patterns[" + ".join(sorted(location_of(r["prefix"] + "/") for r in recs))] += 1

        assets = {}
        for name in ASSET_ORDER:
            row = canon["files"].get(name)
            if not row:
                continue
            media, roles, title, desc = ASSET_INFO[name]
            assets[name] = {
                "href": href(row["key"]),
                "type": media,
                "title": title,
                "description": desc,
                "roles": roles,
                "file:size": row["size"],
            }
        items.append({
            "type": "Feature",
            "stac_version": "1.1.0",
            "stac_extensions": extensions_for(props),
            "id": item_id,
            "geometry": mapping(geom),
            "bbox": list(geom.bounds),
            "properties": props,
            "links": [],
            "assets": assets,
            "collection": "umbra-sar",
        })

    items.sort(key=lambda it: (it["properties"]["datetime"], it["id"]))
    ids = Counter(it["id"] for it in items)
    assert max(ids.values()) == 1, "item ids are not unique"

    # 4. cross-check against the static STAC tree
    by_platform_time: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    indexed_copies = {(r["prefix"], r["stem"]) for r in records}
    for it in items:
        p = it["properties"]
        by_platform_time[p["platform"]].append((parse_time(p["start_datetime"]), it["id"]))
    tree_stats = Counter()
    unmatched_tree = []
    for doc in tree:
        year = doc["_key"].split("/")[1]
        tree_stats[f"{year} items"] += 1
        tree_stats[f"{year} reachable from root"] += doc["_key"] in reachable
        hrefs = [a.get("href", "") for a in doc.get("assets", {}).values()]
        if not any(hrefs):
            tree_stats[f"{year} items with only empty asset hrefs"] += 1
        matched = None
        if doc["_copies"] & indexed_copies:
            matched = "href"
        else:
            p = doc.get("properties", {})
            t = parse_time(p.get("start_datetime") or p.get("datetime"))
            plat = "umbra-" + str(p.get("platform", "")).replace("_", "-").split("-")[-1]
            if t and any(abs((t - t2).total_seconds()) <= STAC_MATCH_SECONDS
                         for t2, _ in by_platform_time.get(plat, [])):
                matched = "time"
        tree_stats[f"{year} matched by {matched}" if matched else f"{year} unmatched"] += 1
        if not matched:
            unmatched_tree.append(doc["_key"])

    years = Counter(it["properties"]["datetime"][:4] for it in items)
    report.update({
        "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "objects_listed": len(listing),
        "copies": len(copies),
        "copies_indexed": len(records),
        "collects": len(items),
        "collects_by_year": dict(sorted(years.items())),
        "collects_by_location": dict(Counter(it["properties"]["uod:location"] for it in items)),
        "collects_by_mode": dict(Counter(it["properties"].get("sar:instrument_mode") for it in items)),
        "metadata_source": dict(Counter(it["properties"]["uod:metadata_source"] for it in items)),
        "collects_with_asset": {a: sum(a in it["assets"] for it in items) for a in ASSET_ORDER},
        "collects_published_more_than_once": sum(1 for it in items if it["properties"]["uod:copies"] > 1),
        "duplicate_patterns": dict(dup_patterns),
        "end_times_dropped": dropped_ends,
        "stac_tree": dict(sorted(tree_stats.items())),
        "stac_tree_unmatched": unmatched_tree,
    })

    report["fetch_failures"] = FETCH_FAILURES
    if FETCH_FAILURES:
        # keep the diagnostics, withhold the index
        failed = REPORT.with_name("build-failed.json")
        failed.parent.mkdir(parents=True, exist_ok=True)
        failed.write_text(json.dumps({"fetch_failures": FETCH_FAILURES}, indent=1))
        for line in FETCH_FAILURES[:20]:
            print(f"failed read: {line}", file=sys.stderr)
        sys.exit(f"{len(FETCH_FAILURES)} remote metadata read(s) failed (all in {failed}); "
                 "the index was not written. Rerun.")

    # cheap correctness guards
    assert len(items) > 11000, f"only {len(items)} collects"
    assert all(it["assets"] for it in items)

    ITEMS_NDJSON.parent.mkdir(parents=True, exist_ok=True)
    with open(ITEMS_NDJSON, "w") as fh:
        for it in items:
            fh.write(json.dumps(it, separators=(",", ":")) + "\n")
    with open(REPORT, "w") as fh:
        json.dump(report, fh, indent=1)
    summary = {k: v for k, v in report.items() if k not in ("unindexed_files", "skipped_copies", "stac_tree_unmatched")}
    summary["unindexed_files"] = len(report["unindexed_files"])
    summary["skipped_copies"] = len(report["skipped_copies"])
    summary["stac_tree_unmatched"] = len(unmatched_tree)
    summary["end_times_dropped"] = len(dropped_ends)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
