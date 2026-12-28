"""Market comp and price-estimate repository functions."""

from ._shared import *

def upsert_market_comp(
    conn: sqlite3.Connection,
    *,
    part_id: int,
    vehicle_part_id: int | None,
    search_query: str,
    platform: str,
    source_method: str | None,
    is_sold_comp: bool,
    title: str | None,
    url: str | None,
    sold_price: float | None,
    asking_price: float | None = None,
    shipping_price: float | None = None,
    currency: str | None = None,
    sold_date: str | None = None,
    condition: str | None = None,
    raw_payload=None,
) -> int:
    normalized_url = _normalize_text(url)
    existing_row = None
    if normalized_url is not None:
        existing_row = conn.execute(
            """
            SELECT id
            FROM market_comps
            WHERE url = ?
            """,
            (normalized_url,),
        ).fetchone()

    values = (
        part_id,
        vehicle_part_id,
        _normalize_text(search_query),
        _normalize_text(platform),
        _normalize_text(source_method),
        1 if is_sold_comp else 0,
        _normalize_text(title),
        normalized_url,
        sold_price,
        asking_price,
        shipping_price if shipping_price is not None else 0.0,
        _normalize_text(currency),
        _normalize_text(sold_date),
        _normalize_text(condition),
        _json_or_none(raw_payload),
    )

    if existing_row is not None:
        conn.execute(
            """
            UPDATE market_comps
            SET part_id = ?,
                vehicle_part_id = COALESCE(?, vehicle_part_id),
                search_query = ?,
                platform = ?,
                source_method = ?,
                is_sold_comp = ?,
                title = COALESCE(?, title),
                sold_price = COALESCE(?, sold_price),
                asking_price = COALESCE(?, asking_price),
                shipping_price = COALESCE(?, shipping_price),
                currency = COALESCE(?, currency),
                sold_date = COALESCE(?, sold_date),
                condition = COALESCE(?, condition),
                raw_payload = COALESCE(?, raw_payload),
                scraped_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*values, existing_row["id"]),
        )
        return existing_row["id"]

    cur = conn.execute(
        """
        INSERT INTO market_comps (
            part_id,
            vehicle_part_id,
            search_query,
            platform,
            source_method,
            is_sold_comp,
            title,
            url,
            sold_price,
            asking_price,
            shipping_price,
            currency,
            sold_date,
            condition,
            raw_payload
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        values,
    )
    market_comp_id = cur.lastrowid
    assert market_comp_id is not None
    return market_comp_id

def create_price_estimate(
    conn: sqlite3.Connection,
    *,
    vehicle_part_id: int,
    part_id: int,
    estimated_resale_price: float | None,
    estimated_shipping_cost: float | None,
    estimated_platform_fees: float | None,
    estimated_net_profit: float | None,
    confidence: float | None,
    source_method: str | None,
    sample_size: int,
    pricing_reason: str | None,
    oem_part_number: str | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO price_estimates (
            vehicle_part_id,
            part_id,
            oem_part_number,
            estimated_resale_price,
            estimated_shipping_cost,
            estimated_platform_fees,
            estimated_net_profit,
            confidence,
            source_method,
            sample_size,
            pricing_reason
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            vehicle_part_id,
            part_id,
            _normalize_text(oem_part_number),
            estimated_resale_price,
            estimated_shipping_cost if estimated_shipping_cost is not None else 0.0,
            estimated_platform_fees if estimated_platform_fees is not None else 0.0,
            estimated_net_profit,
            confidence,
            _normalize_text(source_method),
            sample_size,
            _normalize_text(pricing_reason),
        ),
    )
    price_estimate_id = cur.lastrowid
    assert price_estimate_id is not None
    return price_estimate_id

def link_price_estimate_comp(
    conn: sqlite3.Connection,
    price_estimate_id: int,
    market_comp_id: int,
    *,
    weight: float = 1.0,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO price_estimate_comps (
            price_estimate_id,
            market_comp_id,
            weight
        )
        VALUES (?, ?, ?)
        """,
        (price_estimate_id, market_comp_id, weight),
    )

__all__ = [
    'upsert_market_comp',
    'create_price_estimate',
    'link_price_estimate_comp'
]
