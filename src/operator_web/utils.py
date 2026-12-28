"""Small parsing and presentation utilities for operator web modules."""

from __future__ import annotations

import json

from operator_web.constants import ALLOWED_OPERATOR_STATUSES

def _json_loads(value, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _listify_jsonish(value) -> list[str]:
    parsed = _json_loads(value, value)
    if parsed is None:
        return []
    if isinstance(parsed, list):
        return [str(item) for item in parsed if str(item).strip()]
    if isinstance(parsed, str):
        normalized = parsed.strip()
        return [normalized] if normalized else []
    return [str(parsed)]


def _build_status_counts(rows: list[dict]) -> dict[str, int]:
    counts = {status: 0 for status in ALLOWED_OPERATOR_STATUSES}
    for row in rows:
        status = _optional_text(row.get("operator_status")) or "open"
        if status in counts:
            counts[status] += 1
    return counts


def _quick_status_actions(current_status: str | None) -> list[str]:
    normalized_status = (_optional_text(current_status) or "open").lower()
    transitions = {
        "open": ["planned"],
        "planned": ["checked"],
        "checked": ["pulled", "skipped", "closed"],
    }
    return transitions.get(normalized_status, [])


def _quick_trip_item_actions(current_status: str | None) -> list[str]:
    normalized_status = (_optional_text(current_status) or "planned").lower()
    transitions = {
        "planned": ["checked", "pulled", "skipped", "closed"],
        "checked": ["pulled", "skipped", "closed"],
    }
    return transitions.get(normalized_status, [])


def _derive_operator_status_from_feedback(*, outcome: str, current_status: str | None) -> str | None:
    normalized_current = (_optional_text(current_status) or "open").lower()
    if outcome == "pulled":
        return "pulled"
    if outcome in {"skipped", "not_worth_pull"}:
        return "skipped"
    if outcome in {"missing", "damaged", "sold_already", "found"}:
        return "checked"
    if outcome == "unknown" and normalized_current == "open":
        return "checked"
    return None


def _derive_trip_item_status_from_feedback(*, outcome: str) -> str | None:
    if outcome == "pulled":
        return "pulled"
    if outcome in {"skipped", "not_worth_pull"}:
        return "skipped"
    if outcome in {"missing", "damaged", "sold_already", "found"}:
        return "checked"
    return None


def _bool_query_param(value) -> bool:
    normalized = _optional_text(value)
    if normalized is None:
        return False
    return normalized.lower() in {"1", "true", "yes", "on"}


def _build_part_fingerprint(*, year, make, model, part_name, vehicle_part_id) -> str | None:
    normalized_part_name = _optional_text(part_name)
    normalized_make = _optional_text(make)
    normalized_model = _optional_text(model)
    normalized_year = _optional_text(year)

    candidates = [
        _join_identifier_parts(normalized_year, normalized_make, normalized_model, normalized_part_name),
        _join_identifier_parts(normalized_make, normalized_model, normalized_part_name),
        normalized_part_name,
        f"vp:{vehicle_part_id}" if vehicle_part_id is not None else None,
        f"part:{normalized_part_name}" if normalized_part_name else None,
    ]
    for candidate in candidates:
        normalized_candidate = _optional_text(candidate)
        if normalized_candidate is not None:
            return normalized_candidate.lower()
    return None


def _join_identifier_parts(*values) -> str | None:
    compact_values = [_optional_text(value) for value in values]
    compact_values = [value for value in compact_values if value is not None]
    if not compact_values:
        return None
    return "|".join(compact_values)


def _to_float(value) -> float:
    if value is None:
        return 0.0
    return float(value)


def _to_float_or_none(value) -> float | None:
    if value is None:
        return None
    return float(value)


def _required_text(value) -> str:
    normalized = _optional_text(value)
    if normalized is None:
        raise ValueError("Required text field was empty.")
    return normalized


def _optional_text(value) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _optional_int(value) -> int | None:
    normalized = _optional_text(value)
    if normalized is None:
        return None
    return int(normalized)


def _optional_float(value) -> float | None:
    normalized = _optional_text(value)
    if normalized is None:
        return None
    return float(normalized)


__all__ = [name for name in globals() if not name.startswith("__")]
