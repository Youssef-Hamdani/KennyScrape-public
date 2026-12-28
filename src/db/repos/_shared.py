"""Shared SQLite repository imports, constants, and helpers."""

"""Repository functions that isolate SQLite reads and writes from app logic.

This module is intentionally broad: scraping, market research, operator workflow,
and feedback memory all persist into the same local SQLite database. Keeping the
SQL here gives the pipeline, agents, and web UI a shared source of truth.
"""

import json
import re
import sqlite3
from datetime import datetime
from urllib.parse import urlparse

from processing.part_catalog import (
    PART_CATEGORY_NAMES,
    RELEVANCE_UNKNOWN,
    infer_default_ignore_reason,
    infer_default_position_hint,
    infer_default_relevance,
    infer_part_category_name,
)
from clients.KennyScraper.Car import Car
from clients.KennyScraper.PartPrice import PartPrice
from clients.KennyScraper.branch import Branch

_PART_CATEGORY_ID_CACHE: dict[int, dict[str, int]] = {}
_ALLOWED_OPERATOR_STATUSES = {"open", "planned", "checked", "pulled", "skipped", "closed"}
_ALLOWED_TRIP_STATUSES = {"active", "completed", "cancelled"}
_ALLOWED_TRIP_ITEM_STATUSES = {"planned", "checked", "pulled", "skipped", "closed"}
_ALLOWED_MARKET_RESEARCH_QUEUE_STATUSES = {"queued", "researching", "completed", "failed"}
_ALLOWED_MARKET_RESEARCH_REQUEST_KINDS = {"discovery_opportunity", "vehicle_part"}
_EXCLUDED_DATA_ORIGINS = ("seed", "test", "smoke", "demo", "agent_simulated")
_MEMORY_RISK_RANK = {"high": 3, "medium": 2, "low": 1, "unknown": 0}
MANUAL_CHECK_MARKER = "operator_web_manual_check"
ALLOWED_MANUAL_CHECK_STATES = ("unknown", "found", "missing", "damaged", "pulled", "not_worth_pull")
_VEHICLE_CATALOGUE_SORTS = {
    "newest": "v.date_added IS NULL, v.date_added DESC, v.id DESC",
    "oldest": "v.date_added IS NULL, v.date_added ASC, v.id ASC",
    "opportunities": "opportunity_count DESC, researched_count DESC, v.id DESC",
    "commonness": "mm_commonness DESC, v.make ASC, v.model ASC, v.id DESC",
    "alphabetical": "v.make ASC, v.model ASC, v.year DESC, v.id DESC",
    "branch": "branch_name ASC, v.date_added DESC, v.id DESC",
    "researched_first": "researched_count DESC, opportunity_count DESC, v.id DESC",
    "researched_last": "researched_count ASC, v.id DESC",
}

def _get_part_category_id(conn: sqlite3.Connection, category_name: str | None) -> int | None:
    if category_name is None:
        return None

    cache = _PART_CATEGORY_ID_CACHE.setdefault(id(conn), {})
    cached_id = cache.get(category_name)
    if cached_id is not None:
        return cached_id

    for seeded_category_name in PART_CATEGORY_NAMES:
        conn.execute(
            """
            INSERT OR IGNORE INTO part_categories (name)
            VALUES (?)
            """,
            (seeded_category_name,),
        )

    placeholders = ",".join("?" for _ in PART_CATEGORY_NAMES)
    rows = conn.execute(
        f"""
        SELECT id, name
        FROM part_categories
        WHERE name IN ({placeholders})
        """,
        tuple(PART_CATEGORY_NAMES),
    ).fetchall()
    cache.update({row["name"]: row["id"] for row in rows})
    category_id = cache.get(category_name)
    if category_id is not None:
        return category_id

    row = conn.execute(
        """
        SELECT id
        FROM part_categories
        WHERE name = ?
        """,
        (category_name,),
    ).fetchone()
    if row is None:
        return None

    cache[category_name] = row["id"]
    return row["id"]

def _to_optional_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

def _opportunity_estimated_resale(row) -> float:
    scoring_trace = _json_loads(row["scoring_trace_json"], {})
    resale = scoring_trace.get("estimated_resale")
    if resale is None:
        market_summary = _json_loads(row["market_summary_json"], {})
        resale = market_summary.get("median_sold_price")
    try:
        return float(resale) if resale is not None else 0.0
    except (TypeError, ValueError):
        return 0.0

def _max_optional(current, candidate):
    if candidate is None:
        return current
    candidate = float(candidate)
    if current is None:
        return candidate
    return max(current, candidate)

def _riskier_memory_level(current: str | None, candidate: str | None) -> str | None:
    normalized_candidate = _normalize_text(candidate)
    if normalized_candidate is None:
        return current
    normalized_candidate = normalized_candidate.lower()
    if current is None:
        return normalized_candidate
    if _MEMORY_RISK_RANK.get(normalized_candidate, 0) > _MEMORY_RISK_RANK.get(current, 0):
        return normalized_candidate
    return current

def _date_or_none(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.date().isoformat()

def _extract_kenny_vehicle_key(vehicle_url: str | None) -> str | None:
    if vehicle_url is None:
        return None

    path = urlparse(vehicle_url).path
    match = re.search(r"_(\d+)/?$", path)
    if match is not None:
        return match.group(1)

    return vehicle_url

def _json_or_none(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=True, sort_keys=True)

def _normalize_feedback_memory_source(value) -> str:
    normalized_source = _normalize_text(value)
    if normalized_source is None:
        return "operator"
    normalized_source = normalized_source.lower()
    if normalized_source in {"operator", "seed", "test", "import", "agent_simulated"}:
        return normalized_source
    return "operator"

def _normalize_operator_status(value) -> str:
    normalized_status = _normalize_text(value)
    if normalized_status is None:
        raise ValueError("operator status must not be empty.")
    normalized_status = normalized_status.lower()
    if normalized_status not in _ALLOWED_OPERATOR_STATUSES:
        raise ValueError(
            f"Invalid operator status {value!r}. Allowed values: {sorted(_ALLOWED_OPERATOR_STATUSES)}"
        )
    return normalized_status

def _build_operator_status_filter(*, include_closed: bool) -> str:
    if include_closed:
        return "COALESCE(o.operator_status, 'open') IN ('open', 'planned', 'checked', 'pulled', 'skipped', 'closed')"
    return "COALESCE(o.operator_status, 'open') IN ('open', 'planned')"

def _build_data_origin_filter(*, include_test_data: bool) -> str:
    if include_test_data:
        return "1 = 1"
    excluded = ", ".join(f"'{origin}'" for origin in _EXCLUDED_DATA_ORIGINS)
    return f"COALESCE(o.data_origin, 'pipeline') NOT IN ({excluded})"

def _normalize_trip_status(value) -> str:
    normalized_status = _normalize_text(value)
    if normalized_status is None:
        raise ValueError("trip status must not be empty.")
    normalized_status = normalized_status.lower()
    if normalized_status not in _ALLOWED_TRIP_STATUSES:
        raise ValueError(
            f"Invalid trip status {value!r}. Allowed values: {sorted(_ALLOWED_TRIP_STATUSES)}"
        )
    return normalized_status

def _normalize_trip_status_or_none(value) -> str | None:
    normalized_status = _normalize_text(value)
    if normalized_status is None:
        return None
    return _normalize_trip_status(normalized_status)

def _normalize_trip_item_status(value) -> str:
    normalized_status = _normalize_text(value)
    if normalized_status is None:
        raise ValueError("trip item status must not be empty.")
    normalized_status = normalized_status.lower()
    if normalized_status not in _ALLOWED_TRIP_ITEM_STATUSES:
        raise ValueError(
            f"Invalid trip item status {value!r}. Allowed values: {sorted(_ALLOWED_TRIP_ITEM_STATUSES)}"
        )
    return normalized_status

def _normalize_market_research_queue_status(value) -> str:
    normalized_status = _normalize_text(value)
    if normalized_status is None:
        raise ValueError("market research queue status must not be empty.")
    normalized_status = normalized_status.lower()
    if normalized_status not in _ALLOWED_MARKET_RESEARCH_QUEUE_STATUSES:
        raise ValueError(
            "Invalid market research queue status "
            f"{value!r}. Allowed values: {sorted(_ALLOWED_MARKET_RESEARCH_QUEUE_STATUSES)}"
        )
    return normalized_status

def _normalize_market_research_request_kind(value) -> str:
    normalized_request_kind = _normalize_text(value)
    if normalized_request_kind is None:
        raise ValueError("market research request kind must not be empty.")
    normalized_request_kind = normalized_request_kind.lower()
    if normalized_request_kind not in _ALLOWED_MARKET_RESEARCH_REQUEST_KINDS:
        raise ValueError(
            "Invalid market research request kind "
            f"{value!r}. Allowed values: {sorted(_ALLOWED_MARKET_RESEARCH_REQUEST_KINDS)}"
        )
    return normalized_request_kind

def _derive_trip_item_status_from_operator_status(value) -> str:
    normalized_status = _normalize_text(value)
    if normalized_status is None:
        return "planned"
    normalized_status = normalized_status.lower()
    if normalized_status == "open":
        return "planned"
    if normalized_status in _ALLOWED_TRIP_ITEM_STATUSES:
        return normalized_status
    return "planned"

def _update_operator_trip_status(conn: sqlite3.Connection, trip_id: int, *, status: str, notes: str | None) -> None:
    normalized_status = _normalize_trip_status(status)
    normalized_notes = _normalize_text(notes)
    cur = conn.execute(
        """
        UPDATE operator_trips
        SET status = ?,
            ended_at = CASE
                WHEN ? IN ('completed', 'cancelled') THEN CURRENT_TIMESTAMP
                ELSE ended_at
            END,
            notes = COALESCE(?, notes)
        WHERE id = ?
        """,
        (normalized_status, normalized_status, normalized_notes, trip_id),
    )
    if cur.rowcount == 0:
        raise ValueError(f"Unknown trip_id: {trip_id}")

def _json_loads(value, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default

def _build_part_lookup_filters(
    *,
    part_fingerprint: str | None,
    vehicle_part_id: int | None,
    part_name: str | None,
    part_name_expression: str,
    part_fingerprint_expression: str = "part_fingerprint",
    vehicle_part_id_expression: str = "vehicle_part_id",
) -> tuple[str, list[object]]:
    predicates: list[str] = []
    parameters: list[object] = []

    normalized_part_fingerprint = _normalize_text(part_fingerprint)
    if normalized_part_fingerprint is not None:
        predicates.append(f"{part_fingerprint_expression} = ?")
        parameters.append(normalized_part_fingerprint)

    if vehicle_part_id is not None:
        predicates.append(f"{vehicle_part_id_expression} = ?")
        parameters.append(vehicle_part_id)

    normalized_part_name = _normalize_text(part_name)
    if normalized_part_name is not None:
        predicates.append(f"LOWER({part_name_expression}) = LOWER(?)")
        parameters.append(normalized_part_name)

    return " AND ".join(predicates), parameters

def _append_where_clause(existing_clause: str, extra_clause: str) -> str:
    if not existing_clause:
        return extra_clause
    return f"{existing_clause} AND {extra_clause}"

def _safe_limit(limit: int) -> int:
    return max(1, int(limit))

def _normalize_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None

def _normalize_key_fragment(value: str | None) -> str | None:
    normalized = _normalize_text(value)
    if normalized is None:
        return None

    lowered = normalized.lower()
    lowered = re.sub(r"[^a-z0-9]+", "_", lowered)
    lowered = lowered.strip("_")
    return lowered or None

def _compose_signature(*fragments: str | None) -> str | None:
    materialized = [fragment for fragment in fragments if fragment]
    if len(materialized) < 2:
        return None
    return "|".join(materialized)

def _serialize_car(car: Car) -> dict:
    return {
        "details": {
            "brand": car.details.brand,
            "model": car.details.model,
            "year": car.details.year,
            "branch_name": car.details.branch.name if car.details.branch is not None else None,
            "branch_external_id": (
                str(car.details.branch.id) if car.details.branch is not None else None
            ),
            "date_listed": _date_or_none(car.details.date_listed),
            "row": car.details.row,
            "image_alt": car.details.image_alt,
            "image_url": car.details.image_url,
            "is_new": car.details.is_new,
        },
        "more_details": {
            "url": car.more_details.url,
            "vin": car.more_details.vin,
            "prices_url": car.more_details.prices_url,
            "engine_size": car.more_details.engine_size,
            "driveline": car.more_details.driveline,
            "style": car.more_details.style,
            "color": car.more_details.color,
            "body_type": car.more_details.body_type,
            "stock_number": car.more_details.stock_number,
            "photos": car.more_details.photos or [],
            "trim": car.more_details.trim,
            "generation": car.more_details.generation,
            "platform": car.more_details.platform,
            "vin_decoder_source": car.more_details.vin_decoder_source,
        }
    }


__all__ = [name for name in globals() if not name.startswith("__")]
