"""Fetch RockAuto catalog intelligence for a part and STORE it in SQLite.

Catalog/prior data only - never market/resale proof. Network is opt-in (the
RockAutoCatalogSource is cache-first and rate-limited); the DB write happens on
the caller's connection so the whole operation is one transaction.
"""
from __future__ import annotations

from agent.catalog.intel import catalog_rows_to_payloads
from catalog_sources.rockauto import RockAutoCatalogSource
from db.repositories import upsert_catalog_part_intelligence


# Navigate RockAuto to a part's listings and upsert them into the DB.
#
# Returns a summary (stored count, part numbers, brands, grades, price range,
# image URLs, and how many live searches were used).
def lookup_and_store_part(
    conn,
    *,
    make,
    year=None,
    model=None,
    engine=None,
    category=None,
    part=None,
    vehicle_id=None,
    vehicle_fingerprint=None,
    source=None,
    allow_network: bool = False,
    make_groupindex: str = "",
    confidence: float = 0.5,
) -> dict:
    catalog = source or RockAutoCatalogSource(allow_network=allow_network)
    rows = catalog.navigate(
        make,
        year=year,
        model=model,
        engine=engine,
        category=category,
        part=part,
        make_groupindex=make_groupindex,
    )
    listings = [row for row in rows if row.get("node_type") == "listing"]

    payloads = catalog_rows_to_payloads(
        listings,
        source="rockauto",
        vehicle_id=vehicle_id,
        vehicle_fingerprint=vehicle_fingerprint,
        year=year,
        make=make,
        model=model,
        confidence=confidence,
    )
    stored = 0
    for payload in payloads:
        upsert_catalog_part_intelligence(conn, payload)
        stored += 1

    prices = [row["new_price"] for row in listings if row.get("new_price") is not None]
    return {
        "ok": True,
        "found": bool(listings),
        "stored": stored,
        "searches_used": catalog.live_request_count,
        "part_name": next((row.get("part_name") for row in listings if row.get("part_name")), part),
        "part_numbers": [row["aftermarket_part_number"] for row in listings if row.get("aftermarket_part_number")],
        "brands": sorted({row["brand"] for row in listings if row.get("brand")}),
        "grades": sorted({row["part_grade"] for row in listings if row.get("part_grade")}),
        "price_min": min(prices) if prices else None,
        "price_max": max(prices) if prices else None,
        "image_urls": [row["image_url"] for row in listings if row.get("image_url")],
        "message": catalog.last_message,
    }


# List the part names RockAuto actually catalogs for a vehicle + category.
#
# This is the free 'does this car even have part X (and which variant)?' check -
# e.g. list the 'Body & Lamp Assembly' parts to see headlight variants.
def list_catalog_parts(
    make,
    year=None,
    model=None,
    engine=None,
    category=None,
    *,
    source=None,
    allow_network: bool = False,
    make_groupindex: str = "",
) -> list[str]:
    catalog = source or RockAutoCatalogSource(allow_network=allow_network)
    rows = catalog.navigate(
        make, year=year, model=model, engine=engine, category=category, make_groupindex=make_groupindex
    )
    return sorted({row["part_name"] for row in rows if row.get("part_name")})
