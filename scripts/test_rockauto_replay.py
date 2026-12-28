"""Replay a captured RockAuto catalogapi navnode_fetch request (real format).

Reproduces the operator's captured request: expanding the BMW make node, which
returns its child nodes (the years for BMW). Cache-first and opt-in: without
--allow-network it only reads cache; with --allow-network it performs at most ONE
low-rate live request, caches the raw response, and prints keys + parsed nodes.

Usage:
  py scripts/test_rockauto_replay.py                 # cache-only
  py scripts/test_rockauto_replay.py --allow-network # one live request
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from catalog_sources.rockauto import CATALOG_API_URL, RockAutoCatalogSource  # noqa: E402


def Main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--allow-network", action="store_true", help="Perform live requests (opt-in, capped).")
    parser.add_argument("--make", default="BMW", help="Make to expand (default BMW, matching the capture).")
    parser.add_argument("--groupindex", default="35", help="Captured groupindex for the make node (default 35 = BMW).")
    parser.add_argument("--year", default=None, help="Drill into this year (one extra request).")
    parser.add_argument("--model", default=None, help="Drill into this model (one extra request).")
    parser.add_argument("--engine", default=None, help="Drill into this engine/carcode (e.g. '2.4L') -> categories.")
    parser.add_argument("--category", default=None, help="Drill into this category (e.g. 'Body & Lamp') -> parts.")
    parser.add_argument("--part", default=None, help="Drill into this part (e.g. 'Sun Visor') -> listings.")
    parser.add_argument("--max-group-index", type=int, default=455)
    args = parser.parse_args()

    # Up to 6 cached live requests (make->year->model->engine->category->part).
    source = RockAutoCatalogSource(allow_network=args.allow_network, max_requests_per_run=6)

    print(f"Navigate: {args.make} {args.year} {args.model} engine={args.engine} category={args.category} part={args.part}")
    print(f"Endpoint: {CATALOG_API_URL}")
    print(f"allow_network: {args.allow_network}")

    parsed = source.navigate(
        args.make,
        year=args.year,
        model=args.model,
        engine=args.engine,
        category=args.category,
        part=args.part,
        make_groupindex=args.groupindex,
        max_group_index=args.max_group_index,
    )

    print(f"\nMessage: {source.last_message}")
    print(f"Live requests used: {source.live_request_count}")
    print(f"\nParsed catalog rows: {len(parsed)}")
    for row in parsed[:30]:
        if row.get("aftermarket_part_number") or row.get("brand") or row.get("new_price") is not None:
            grade = f" [{row.get('part_grade')}]" if row.get("part_grade") else ""
            img = " [img]" if row.get("image_url") else ""
            print(f"  LISTING {row.get('part_name')} | {row.get('brand')} | #{row.get('aftermarket_part_number')} | {row.get('new_price')} {row.get('currency') or ''}{grade}{img}")
        elif row.get("node_type"):
            bits = [f"node[{row['node_type']}]", f"label={row.get('label')}"]
            if row.get("category"):
                bits.append(f"category={row['category']}")
            if row.get("part_name"):
                bits.append(f"part={row['part_name']}")
            if row.get("engine"):
                bits.append(f"engine={row['engine']}")
            print("  " + " ".join(bits))
        else:
            print(f"  {row}")

    if not parsed:
        print("\nNo data. With --allow-network this drills make->year->model (cached).")


if __name__ == "__main__":
    Main()
