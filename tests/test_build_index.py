#!/usr/bin/env python3
"""Offline tests of the collect grouping in tools/build_index.py.

Small fixtures, no network. Needs shapely, pyarrow and boto3 (the tools'
requirements). Run: .venv/bin/python tests/test_build_index.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import build_index as bi  # noqa: E402

SQUARE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def rec(prefix, stem, cid, assets):
    files = {a: {"key": f"{prefix}/{stem}_{a}", "size": 1} for a in assets}
    t = bi.stem_time(stem)
    meta = {"collect_id": cid, "geometry": SQUARE, "start": t, "datetime": t, "props": {}}
    return {"prefix": prefix, "stem": stem, "files": files, "meta": meta}


def test_same_id_different_stems() -> None:
    a = rec("sar-data/tasks/x/s1", "2024-01-01-00-00-00_UMBRA-04", "c1", ["gec", "metadata"])
    b = rec("sar-data/task-data/y/s2", "2024-01-01-00-00-02_UMBRA-04", "c1", ["gec", "metadata"])
    groups = bi.group_copies([a, b])
    assert list(groups) == ["c1"] and len(groups["c1"]) == 2


def test_same_stem_different_ids_and_transitive() -> None:
    a = rec("sar-data/tasks/x", "2024-01-01-00-00-00_UMBRA-04", "c1", ["gec"])
    b = rec("sar-data/tasks/y", "2024-01-01-00-00-00_UMBRA-04", "c2", ["gec"])
    c = rec("open-data/z", "2024-01-01-00-00-03_UMBRA-04", "c2", ["gec"])
    d = rec("open-data/w", "2024-01-01-00-00-03_UMBRA-04", None, ["sicd"])
    groups = bi.group_copies([a, b, c, d])
    assert len(groups) == 1 and len(next(iter(groups.values()))) == 4


def test_no_id_joins_same_start() -> None:
    a = rec("sar-data/tasks/x", "2024-01-01-00-00-01_UMBRA-04", "c1", ["gec"])
    b = rec("sar-data/tasks/y", "2024-01-01-00-00-02_UMBRA-04", None, ["sicd"])
    c = rec("sar-data/tasks/z", "2024-01-01-00-00-02_UMBRA-05", None, ["sicd"])
    groups = bi.group_copies([a, b, c])
    assert len(groups["c1"]) == 2 and len(groups) == 2


def test_distinct_collects_stay_apart() -> None:
    a = rec("sar-data/tasks/x", "2024-01-01-00-00-00_UMBRA-04", "c1", ["gec"])
    b = rec("sar-data/tasks/x", "2024-01-01-00-00-00_UMBRA-05", "c2", ["gec"])
    c = rec("sar-data/tasks/x", "2024-01-01-00-09-00_UMBRA-04", None, ["gec"])
    assert len(bi.group_copies([a, b, c])) == 3


def test_canonical_prefers_gec_then_products() -> None:
    no_gec = rec("sar-data/tasks/a", "2024-01-01-00-00-00_UMBRA-04", "c1", ["sicd", "sidd", "cphd"])
    meta_heavy = rec("sar-data/tasks/b", "2024-01-01-00-00-00_UMBRA-04", "c1",
                     ["gec", "sicd", "metadata", "umbra-stac"])
    rich = rec("open-data/c", "2024-01-01-00-00-00_UMBRA-04", "c1", ["gec", "sicd", "cphd", "metadata"])
    canon = bi.group_copies([no_gec, meta_heavy, rich])["c1"][0]
    assert canon is rich, canon["prefix"]


def test_fill_acquisition_only() -> None:
    props = {"sar:instrument_mode": "SPOTLIGHT", "sar:looks_azimuth": 4}
    bi.fill_acquisition(props, [{"view:azimuth": 12.0, "sar:instrument_mode": "STRIPMAP",
                                 "sar:looks_azimuth": 1, "sar:resolution_range": 0.5,
                                 "processing:version": "x", "sat:orbit_state": "ascending"}])
    assert props == {"sar:instrument_mode": "SPOTLIGHT", "sar:looks_azimuth": 4,
                     "view:azimuth": 12.0, "sat:orbit_state": "ascending"}, props


def test_task_id_prefers_json_metadata() -> None:
    sicd = rec("a", "2024-01-01-00-00-00_UMBRA-04", "c1", ["gec", "sicd", "cphd"])
    sicd["meta"].update(source="sicd-xml", task_id="c1")
    stac = rec("b", "2024-01-01-00-00-01_UMBRA-04", "c1", ["gec"])
    stac["meta"].update(source="umbra-stac", task_id="t9")
    assert bi.collect_task_id([sicd, stac]) == "t9"
    assert bi.collect_task_id([sicd]) == "c1"


def test_unusable_metadata() -> None:
    assert not bi.usable({"geometry": SQUARE, "start": None, "datetime": None})
    assert not bi.usable({"geometry": None, "start": T0})
    assert bi.usable({"geometry": SQUARE, "start": T0})
    assert not bi.usable({"geometry": {"type": "Polygon"}, "start": T0})
    odd = {"geometry": SQUARE, "start": T0, "collect_id": ["x"], "task_id": " ",
           "props": {"sar:instrument_mode": ["SPOTLIGHT"]}}
    assert bi.usable(odd) and odd["collect_id"] is None and odd["task_id"] is None
    assert "sar:instrument_mode" not in odd["props"]
    assert bi.stem_time("2024-02-30-12-00-00_UMBRA-04") is None
    assert bi.stem_time("2024-02-03-12-00-00_UMBRA-04") == datetime(2024, 2, 3, 12, tzinfo=timezone.utc)


def test_task_site_strips_stem_and_repeated_uuids() -> None:
    u = "d670c04c-f684-438b-9141-41530d884c28"
    prefix = f"sar-data/tasks/ad hoc/Phoenix, AZ/Footprint Center (PHX Suns)/{u}/{u}/2023-01-01-00-00-00_UMBRA-04"
    assert bi.task_site([prefix]) == "ad hoc/Phoenix, AZ/Footprint Center (PHX Suns)"
    assert bi.task_site(["open-data/x"]) is None


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"OK: {len(tests)} build_index tests")


if __name__ == "__main__":
    main()
