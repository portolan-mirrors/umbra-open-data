#!/usr/bin/env python3
"""Check the generated subtree against the collection it belongs to.

Every year and month subcatalog carries the collection's `updated`, the
generated styles' legends match the platforms and years present, and the
generated Markdown holds no code fence except the ones assemble.py writes
(so upstream text can never inject a query). Runs on the full tree, locally
and in CI after `assemble.py --from-published`.

Run: python3 tests/test_generated.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

COLL = Path(__file__).resolve().parent.parent / "catalog" / "umbra-sar"


def main() -> int:
    updated = json.loads((COLL / "collection.json").read_text()).get("updated")
    errors = []
    if not updated:
        errors.append("collection.json has no updated")
    cats = sorted(COLL.glob("[0-9][0-9][0-9][0-9]/catalog.json")) + sorted(
        COLL.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9][0-9][0-9]-[0-9][0-9]/catalog.json"))
    if not cats:
        errors.append("no generated subcatalogs; run tools/assemble.py")
    for path in cats:
        if json.loads(path.read_text()).get("updated") != updated:
            errors.append(f"{path.relative_to(COLL)}: updated is not the collection's {updated}")
        for doc in ("README.md", "AGENTS.md"):
            fences = [line for line in (path.parent / doc).read_text().splitlines()
                      if line.lstrip().startswith("```")]
            expected = 0 if doc == "README.md" else 2
            if len(fences) != expected:
                errors.append(f"{path.parent.relative_to(COLL)}/{doc}: {len(fences)} fence lines, expected {expected}")
    # every legend entry of the generated styles holds collects, and every
    # value present has an entry
    coll = json.loads((COLL / "collection.json").read_text())
    for name, field, want in (
        ("by-platform.json", "platform", set(coll["summaries"]["platform"])),
        ("by-year.json", "year", {int(c["href"].split("/")[1]) for c in coll["links"]
                                  if c["rel"] == "child"}),
    ):
        style = json.loads((COLL / "styles" / name).read_text())
        for layer in style["layers"]:
            color = next((k for k in layer.get("paint", {}) if k.endswith("-color")), None)
            value = layer["paint"].get(color) if color else None
            if not (isinstance(value, list) and value[:2] == ["match", ["get", field]]):
                errors.append(f"styles/{name} {layer['id']}: {color} is not a match on {field}")
                continue
            got = set(value[2:-1:2])
            if got != want:
                errors.append(f"styles/{name} {layer['id']}: legend {sorted(got)} != data {sorted(want)}")
    for e in errors[:20]:
        print(f"error  {e}")
    if errors:
        return 1
    print(f"OK: {len(cats)} generated subcatalogs carry updated {updated}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
