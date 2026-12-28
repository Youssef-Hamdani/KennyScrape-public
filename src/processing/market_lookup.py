"""Market lookup helpers that turn a vehicle part into sold-comps research."""

from statistics import median

from clients.Ebay.sold_comps import SoldCompsClient, SoldCompsSearchResult
from db.repositories import (
    create_price_estimate,
    get_vehicle_part_market_context,
    link_price_estimate_comp,
    mark_vehicle_researched,
    upsert_market_comp,
)


# Query sold listings, store comps/estimate rows, and return a summary.
def run_sold_market_lookup(conn,vehicle_part_id: int | None = None,vehicle_vin: str | None = None,vehicle_url: str | None = None,*,client: SoldCompsClient | None = None,page: int = 1,count: int = 50,days_to_scrape: int = 90,ebay_site: str = "ebay.ca",) -> dict:
    context = get_vehicle_part_market_context(conn, vehicle_part_id, vehicle_vin, vehicle_url)
    query = build_market_lookup_query(context)
    sold_comps_client = client or SoldCompsClient()
    result = sold_comps_client.search_sold_listings(
        query,
        page=page,
        count=count,
        days_to_scrape=days_to_scrape,
        ebay_site=ebay_site,
    )

    market_comp_ids: list[int] = []
    sold_prices: list[float] = []
    shipping_prices: list[float] = []

    for item in result.items:
        market_comp_id = upsert_market_comp(
            conn,
            part_id=context["part_id"],
            vehicle_part_id=context["vehicle_part_id"],
            search_query=query,
            platform="ebay",
            source_method="sold_comps_api:v1",
            is_sold_comp=True,
            title=item.title,
            url=item.url,
            sold_price=item.sold_price,
            shipping_price=item.shipping_price,
            currency=item.currency,
            sold_date=item.sold_date,
            condition=item.condition,
            raw_payload=item.raw_payload,
        )
        market_comp_ids.append(market_comp_id)
        if item.sold_price is not None:
            sold_prices.append(item.sold_price)
        if item.shipping_price is not None:
            shipping_prices.append(item.shipping_price)

    price_estimate_id = None
    if sold_prices:
        estimated_resale_price = float(median(sold_prices))
        estimated_shipping_cost = float(median(shipping_prices)) if shipping_prices else 0.0
        price_estimate_id = create_price_estimate(
            conn,
            vehicle_part_id=context["vehicle_part_id"],
            part_id=context["part_id"],
            estimated_resale_price=estimated_resale_price,
            estimated_shipping_cost=estimated_shipping_cost,
            estimated_platform_fees=0.0,
            estimated_net_profit=None,
            confidence=_estimate_confidence(result),
            source_method="sold_comps_api:v1",
            sample_size=len(sold_prices),
            pricing_reason=(
                f"Median sold price from {len(sold_prices)} SoldComps eBay results for "
                f"'{query}'."
            ),
        )
        for market_comp_id in market_comp_ids:
            link_price_estimate_comp(conn, price_estimate_id, market_comp_id)

        mark_vehicle_researched(conn, context["vehicle_id"])

    return {
        "vehicle_part_id": context["vehicle_part_id"],
        "vehicle_id": context["vehicle_id"],
        "part_id": context["part_id"],
        "query": query,
        "price_estimate_id": price_estimate_id,
        "market_comp_ids": market_comp_ids,
        "sold_comp_count": len(sold_prices),
        "has_next_page": result.has_next_page,
    }


# Build a sold-comps query from vehicle identity and part name.
def build_market_lookup_query(context) -> str:
    parts = [
        _title_case(context["year"]),
        _title_case(context["make"]),
        _title_case(context["model"]),
        _title_case(context["trim"]),
        _title_case(context["part_name"]),
    ]
    return " ".join(part for part in parts if part)


# Estimate confidence from how many sold comps the API returned.
def _estimate_confidence(result: SoldCompsSearchResult) -> float:
    if not result.items:
        return 0.0
    if len(result.items) >= 10:
        return 0.85
    if len(result.items) >= 5:
        return 0.7
    return 0.5


# Normalize make/model/part text for marketplace search readability.
def _title_case(value) -> str | None:
    if value is None:
        return None
    normalized = str(value).replace("_", " ").strip()
    return normalized.title() if normalized else None
