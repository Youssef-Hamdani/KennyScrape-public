"""Fetch RockAuto catalog intelligence for a part and store it in base.db.

Cache-first and opt-in. Without --allow-network it only uses already-cached
responses; with --allow-network it performs the (rate-limited, capped) catalog
traversal. Results are upserted into catalog_part_intelligence.

Examples:
  py scripts/rockauto_lookup.py --make CHRYSLER --year 2007 --model Sebring \\
      --engine 2.4L --category Interior --part "Sun Visor"          # cache-only store
  py scripts/rockauto_lookup.py --make CHRYSLER --year 2007 --model Sebring \\
      --engine 2.4L --category Drivetrain --part "Differential Carrier Bearing / Race" \\
      --allow-network --vehicle-id 152
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.rockauto_lookup import lookup_and_store_part  # noqa: E402
from catalog_sources.rockauto import RockAutoCatalogSource  # noqa: E402
from db.connection import get_connection, initialize_database  # noqa: E402


def Main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--make", required=True)
    parser.add_argument("--year", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--engine", default=None)
    parser.add_argument("--category", default=None)
    parser.add_argument("--part", default=None)
    parser.add_argument("--groupindex", default="", help="Captured make groupindex (usually empty works).")
    parser.add_argument("--vehicle-id", type=int, default=None, help="Link the catalog rows to this vehicle.")
    parser.add_argument("--allow-network", action="store_true")
    parser.add_argument("--db", default=str(SOURCE_ROOT / "db" / "base.db"))
    args = parser.parse_args()

    conn = get_connection(args.db)
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")

        vehicle_fingerprint = None
        if args.vehicle_id is not None:
            row = conn.execute(
                "SELECT research_fingerprint FROM vehicles WHERE id = ?", (args.vehicle_id,)
            ).fetchone()
            if row is not None:
                vehicle_fingerprint = row["research_fingerprint"]

        source = RockAutoCatalogSource(allow_network=args.allow_network, max_requests_per_run=6)
        result = lookup_and_store_part(
            conn,
            make=args.make,
            year=args.year,
            model=args.model,
            engine=args.engine,
            category=args.category,
            part=args.part,
            vehicle_id=args.vehicle_id,
            vehicle_fingerprint=vehicle_fingerprint,
            source=source,
            make_groupindex=args.groupindex,
        )
        conn.commit()
    finally:
        conn.close()

    print(f"part: {result['part_name']}")
    print(f"found listings: {result['found']} | stored rows: {result['stored']} | live searches: {result['searches_used']}")
    print(f"brands: {result['brands']}")
    print(f"grades: {result['grades']}")
    print(f"part numbers ({len(result['part_numbers'])}): {result['part_numbers'][:12]}")
    if result["price_min"] is not None:
        print(f"price range: ${result['price_min']} - ${result['price_max']}")
    print(f"images: {len(result['image_urls'])}")
    if not result["found"]:
        print(f"message: {result['message']}")
        print("No listings cached/found. Add --allow-network to fetch (make->year->model->engine->category->part).")


if __name__ == "__main__":
    Main()
