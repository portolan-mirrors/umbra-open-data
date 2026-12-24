#!/usr/bin/env python3
"""Offline tests of the change detection in tools/sync.py.

Small listing fixtures and a stubbed rebuild, no network. Needs pyarrow and
boto3 (the tools' requirements). Run: .venv/bin/python tests/test_sync.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

import sync  # noqa: E402

BASE = [("a.json", 10, "e1"), ("b.tif", 20, "e2")]


def write_listing(path: Path, rows) -> None:
    pq.write_table(pa.Table.from_pylist(
        [{"key": k, "size": s, "etag": e} for k, s, e in rows]), path)


def run_main(tmp: Path, old, new, argv=(), fail_step=None):
    """Run sync.main with stubbed listing, state and rebuild; return (rc, steps, output)."""
    listing, previous = tmp / "objects.parquet", tmp / "previous.parquet"
    out = tmp / "gh-output"
    out.write_text("")
    steps = []

    def fake_run(script, *args):
        steps.append(script)
        if script == "list_bucket.py":
            write_listing(listing, new)
        if script == fail_step:
            raise RuntimeError(f"{script} failed")

    def fake_previous():
        if old is None:
            return False
        write_listing(previous, old)
        return True

    sync.run, sync.fetch_previous = fake_run, fake_previous
    sync.LISTING, sync.PREVIOUS, sync.DIFF = listing, previous, tmp / "diff.json"
    os.environ["GITHUB_OUTPUT"] = str(out)
    sys.argv = ["sync.py", *argv]
    try:
        rc = sync.main()
    except RuntimeError:
        rc = "raised"
    return rc, steps, out.read_text()


def check(cond, msg):
    if not cond:
        raise SystemExit(f"error  {msg}")


def main() -> None:
    d = sync.diff(dict.fromkeys(["x"], (1, "a")), {"x": (1, "b"), "y": (2, "c")})
    check((d["added"], d["removed"], d["changed"]) == (1, 0, 1), f"diff counts, got {d}")
    d = sync.diff({"x": (1, "a"), "z": (1, "a")}, {"x": (1, "a")})
    check((d["added"], d["removed"], d["changed"]) == (0, 1, 0), "a removal is a change")

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        rc, steps, out = run_main(tmp, BASE, BASE)
        check(rc == 0 and steps == ["list_bucket.py"], f"unchanged rebuilds nothing, got {steps}")
        check("changed=false" in out, "unchanged writes changed=false")

        same_size = [("a.json", 10, "e9"), BASE[1]]
        rc, steps, out = run_main(tmp, BASE, same_size)
        check("build_index.py" in steps and "changed=true" in out,
              "a same-size ETag replacement rebuilds")

        rc, steps, out = run_main(tmp, BASE, BASE[:1])
        check("footprints.py" in steps and "changed=true" in out, "a removal rebuilds")

        rc, steps, out = run_main(tmp, None, BASE)
        check("assemble.py" in steps and "changed=true" in out, "no state rebuilds")

        rc, steps, out = run_main(tmp, BASE, BASE, argv=["--force"])
        check("build_index.py" in steps and "changed=true" in out, "--force rebuilds")

        rc, steps, out = run_main(tmp, BASE, same_size, fail_step="build_index.py")
        check(rc == "raised" and "changed=" not in out,
              "a failed rebuild raises and reports no change decision")
    print("OK: sync change detection")


if __name__ == "__main__":
    main()
