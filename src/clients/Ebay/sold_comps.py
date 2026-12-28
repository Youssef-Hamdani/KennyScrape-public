"""Sold-comps API client for retrieving recently sold eBay-like listings."""

import os
from pathlib import Path
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    import requests
except ModuleNotFoundError:
    requests = None


SOLD_COMPS_API_BASE_URL = "https://api.sold-comps.com/v1"


@dataclass(frozen=True)
class SoldCompItem:
    """Normalized sold listing fields used by market scoring and persistence."""

    item_id: str | None
    title: str | None
    url: str | None
    condition: str | None
    sold_price: float | None
    shipping_price: float | None
    currency: str | None
    sold_date: str | None
    seller_username: str | None
    seller_feedback_score: int | None
    total_price: float | None
    raw_payload: dict


@dataclass(frozen=True)
class SoldCompsSearchResult:
    """Search response wrapper that carries comps plus API metadata."""

    keyword: str
    page: int
    total_items: int
    has_next_page: bool
    items: list[SoldCompItem]
    raw_payload: dict


class SoldCompsClient:
    """Query sold listings with either an injected session or a urllib adapter."""

    def __init__(
        self,
        api_key: str | None = None,
        session=None,
        timeout_seconds: float = 20.0,
    ) -> None:
        resolved_api_key = api_key or os.getenv("SOLD_COMPS_API_KEY") or _load_env_api_key()
        if not resolved_api_key:
            raise ValueError(
                "Missing SoldComps API key. Set SOLD_COMPS_API_KEY or pass api_key explicitly."
            )

        self.api_key = resolved_api_key
        self.session = session or _build_default_session()
        self.timeout_seconds = timeout_seconds

    # Search sold items and normalize API rows into SoldCompItem records.
    def search_sold_listings(
        self,
        keyword: str,
        *,
        page: int = 1,
        count: int = 50,
        days_to_scrape: int = 90,
        ebay_site: str = "ebay.ca",
        category_id: str = "0",
        sort_order: str = "endedRecently",
        item_condition: str = "used",
        min_price: float | None = None,
        max_price: float | None = None,
    ) -> SoldCompsSearchResult:
        params = {
            "keyword": keyword,
            "page": page,
            "count": count,
            "daysToScrape": days_to_scrape,
            "ebaySite": ebay_site,
            "categoryId": category_id,
            "sortOrder": sort_order,
            "itemCondition": item_condition,
        }
        if min_price is not None:
            params["minPrice"] = min_price
        if max_price is not None:
            params["maxPrice"] = max_price

        response = self.session.get(
            f"{SOLD_COMPS_API_BASE_URL}/scrape",
            params=params,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()

        items = [
            SoldCompItem(
                item_id=_clean_text(item.get("itemId")),
                title=_clean_text(item.get("title")),
                url=_clean_text(item.get("url")),
                condition=_clean_text(item.get("condition")),
                sold_price=_parse_decimal(item.get("soldPrice")),
                shipping_price=_parse_decimal(item.get("shippingPrice")),
                currency=_clean_text(item.get("soldCurrency")),
                sold_date=_clean_text(item.get("endedAt")),
                seller_username=_clean_text(item.get("sellerUsername")),
                seller_feedback_score=_parse_int(item.get("sellerFeedbackScore")),
                total_price=_parse_decimal(item.get("totalPrice")),
                raw_payload=item,
            )
            for item in payload.get("items", [])
        ]

        return SoldCompsSearchResult(
            keyword=_clean_text(payload.get("keyword")) or keyword,
            page=_parse_int(payload.get("page")) or page,
            total_items=_parse_int(payload.get("totalItems")) or len(items),
            has_next_page=bool(payload.get("hasNextPage")),
            items=items,
            raw_payload=payload,
        )


# Trim empty marketplace text values to None.
def _clean_text(value: object) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


# Parse sold-comps numeric fields while tolerating malformed values.
def _parse_decimal(value: object) -> float | None:
    normalized = _clean_text(value)
    if normalized is None:
        return None
    try:
        return float(Decimal(normalized))
    except (InvalidOperation, ValueError):
        return None


# Parse integer-like API fields without raising on bad data.
def _parse_int(value: object) -> int | None:
    normalized = _clean_text(value)
    if normalized is None:
        return None
    try:
        return int(float(normalized))
    except ValueError:
        return None


def _load_env_api_key() -> str | None:
    env_path = Path(__file__).resolve().parents[3] / ".env"
    if not env_path.exists():
        return None

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() != "SOLD_COMPS_API_KEY":
            continue
        normalized_value = value.strip().strip("'").strip('"')
        if normalized_value:
            os.environ.setdefault("SOLD_COMPS_API_KEY", normalized_value)
            return normalized_value
    return None


def _build_default_session():
    if requests is not None:
        return requests.Session()
    return _UrllibSession()


class _UrllibSession:
    def get(self, url: str, *, params: dict, headers: dict, timeout: float):
        query_string = urlencode(params)
        request_url = f"{url}?{query_string}" if query_string else url
        request = Request(request_url, headers=headers, method="GET")
        with urlopen(request, timeout=timeout) as response:
            response_payload = response.read().decode("utf-8")
            return _UrllibResponse(response.status, response_payload)


class _UrllibResponse:
    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        if 200 <= self.status_code < 300:
            return
        raise RuntimeError(f"SoldComps request failed with HTTP {self.status_code}.")

    def json(self) -> dict:
        import json

        return json.loads(self.text)
