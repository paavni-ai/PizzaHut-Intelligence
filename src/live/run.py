"""Daily live collection job: python -m src.live.run [--only brand_or_platform ...]

Every collector runs independently; one blocked or broken platform never stops
the others. Each outcome (including blocks and failures) is stored in
live_runs so the dashboard shows exactly what was and wasn't refreshed.
Exit code is 0 when at least one source refreshed successfully.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import traceback
import uuid
from typing import Callable, Iterable

from src.live.store import CollectionResult, ensure_live_schema, prune_raw_snapshots, save_result

# Customer delivery areas each source is checked from. Prices and fees on the
# delivery platforms depend on the serving branch, so the same areas are used
# for every brand to keep the comparison like-for-like.
AREAS = [
    {"name": "Dubai Marina", "emirate": "DXB", "lat": 25.0805, "lng": 55.1403},
    {"name": "Downtown Dubai", "emirate": "DXB", "lat": 25.1972, "lng": 55.2744},
]


def _collectors() -> list[tuple[str, Callable[[list[dict]], Iterable[CollectionResult]]]]:
    from src.live.collectors import registry
    return registry()


# Hard time budget per collector. Network reads can stall indefinitely (per-read
# timeouts don't bound a slow trickle), so a stalled collector is abandoned and
# recorded as failed rather than blocking every other source.
BUDGET_S = {"talabat": 45 * 60, "talabat:market": 25 * 60}
DEFAULT_BUDGET_S = 6 * 60


def _identity(name: str) -> tuple[str, str]:
    """(brand_code, platform_code) used to record a collector-level failure."""
    if name.startswith("talabat"):
        return ("market" if name.endswith(":market") else "all_brands"), "talabat"
    brand, _, platform = name.partition(":")
    return (brand, platform) if platform else ("all_brands", brand)


def _run_with_budget(name: str, collect, areas) -> Iterable[CollectionResult]:
    out: "queue.Queue" = queue.Queue()
    done = object()

    def worker():
        try:
            for r in collect(areas):
                out.put(r)
        except Exception as exc:  # collector crashed before finishing
            traceback.print_exc(file=sys.stderr)
            out.put(exc)
        finally:
            out.put(done)

    threading.Thread(target=worker, daemon=True).start()
    budget = BUDGET_S.get(name, DEFAULT_BUDGET_S)
    import time
    deadline = time.monotonic() + budget
    while True:
        try:
            item = out.get(timeout=max(0.1, deadline - time.monotonic()))
        except queue.Empty:
            yield CollectionResult(brand_code=_identity(name)[0], platform_code=_identity(name)[1],
                                   area_name="remaining areas", status="failed",
                                   error=f"Collector exceeded its {budget // 60}-minute time budget (network stall).")
            return
        if item is done:
            return
        if isinstance(item, Exception):
            yield CollectionResult(brand_code=_identity(name)[0], platform_code=_identity(name)[1],
                                   area_name="all", status="failed", error=f"{type(item).__name__}: {item}"[:500])
            return
        yield item


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", help="collector names to run (default: all)")
    args = parser.parse_args(argv)

    ensure_live_schema()
    run_group = str(uuid.uuid4())
    summary = []
    for name, collect in _collectors():
        if args.only and name not in args.only:
            continue
        for result in _run_with_budget(name, collect, AREAS):
            try:
                save_result(result, run_group)
            except Exception as exc:
                print(f"[{name}] could not save result ({type(exc).__name__})", file=sys.stderr)
                continue
            summary.append({
                "source": result.source_key, "status": result.status, "items": len(result.items),
                "promotions": len(result.promotions), "fees": bool(result.fees and result.fees.has_any()),
                "error": result.error,
            })
            print(json.dumps(summary[-1], ensure_ascii=False), flush=True)
    prune_raw_snapshots()
    ok = sum(1 for s in summary if s["status"] == "ok")
    print(json.dumps({"run_group": run_group, "sources": len(summary), "ok": ok}), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # don't wait on an abandoned, stalled collector thread
