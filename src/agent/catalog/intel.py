"""Catalog intelligence enrichment for market queries (RockAuto, etc.).

Catalog data is treated as a PRIOR only - a way to build a cleaner / more specific
SoldComps query. It is never used as resale/market proof.
"""
from __future__ import annotations

from db.repositories import get_best_catalog_part_number


# Build the best SoldComps query string.
#
# Preference order:
#   1. operator-provided OEM/part number (strongest)
#   2. catalog (RockAuto) aftermarket part number
#   3. year/make/model/trim + part name (+ side/color)
def build_market_query(
    *,
    year=None,
    make=None,
    model=None,
    trim=None,
    part_name: str,
    oem: str | None = None,
    catalog_part_number: str | None = None,
    side: str | None = None,
    color: str | None = None,
) -> str:
    make_t = _title(make)
    model_t = _title(model)
    oem = _clean(oem)
    catalog_part_number = _clean(catalog_part_number)

    if oem:
        return _join([make_t, model_t, part_name, oem])
    if catalog_part_number:
        return _join([make_t, model_t, part_name, catalog_part_number])
    return _join(
        [
            str(year) if year else None,
            make_t,
            model_t,
            _title(trim),
            _title(side),
            _title(color),
            part_name,
        ]
    )


# Best-effort lookup of a catalog aftermarket part number for a vehicle+part.
def get_catalog_part_number(conn, vehicle_id=None, vehicle_fingerprint=None, part_name=None) -> str | None:
    try:
        return get_best_catalog_part_number(
            conn,
            vehicle_id=vehicle_id,
            vehicle_fingerprint=vehicle_fingerprint,
            part_name=part_name,
        )
    except Exception:  # noqa: BLE001 - enrichment is optional, never blocks research
        return None


# Convert parsed catalog listing rows into upsert_catalog_part_intelligence payloads.
def catalog_rows_to_payloads(
    rows,
    *,
    source: str = "rockauto",
    vehicle_id=None,
    vehicle_fingerprint=None,
    year=None,
    make=None,
    model=None,
    confidence: float = 0.5,
) -> list[dict]:
    payloads = []
    for row in rows:
        if not (row.get("aftermarket_part_number") or row.get("brand")):
            continue
        payloads.append(
            {
                "source": source,
                "vehicle_id": vehicle_id,
                "vehicle_fingerprint": vehicle_fingerprint,
                "year": year,
                "make": make,
                "model": model,
                "part_name": row.get("part_name"),
                "category": row.get("category"),
                "aftermarket_part_number": row.get("aftermarket_part_number"),
                "brand": row.get("brand"),
                "new_price": row.get("new_price"),
                "currency": row.get("currency"),
                "part_grade": row.get("part_grade"),
                "fitment_notes": row.get("fitment_notes"),
                "image_url": row.get("image_url"),
                "source_url": row.get("source_url"),
                "confidence": confidence,
                "raw_json": row.get("raw_json"),
            }
        )
    return payloads


def _join(fragments) -> str:
    return " ".join(fragment for fragment in fragments if fragment)


def _title(value):
    if value is None:
        return None
    text = str(value).strip()
    return text.title() if text else None


def _clean(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None
