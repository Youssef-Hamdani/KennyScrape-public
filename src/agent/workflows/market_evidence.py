"""Deterministic market-evidence normalization helpers."""

from datetime import datetime, timezone
from statistics import mean, median

from agent.opportunities.scoring import SCORING_WEIGHTS
from agent.tools.tools import search_market_for_vehicle_part
from agent.workflows.title_match import (
    part_match_ratio,
    title_names_make,
    title_names_model,
    title_names_part,
)

COMMON_GENERIC_PART_TOKENS = {
    "cover",
    "switch",
    "motor",
    "module",
    "trim",
    "panel",
    "lamp",
    "light",
    "sensor",
    "assembly",
}

def _build_deterministic_market_candidates(vehicle_summary: dict, triage_output: dict) -> list[dict]:
    market_candidates: list[dict] = []

    for candidate_part in triage_output["candidate_parts"]:
        try:
            raw_market_summary = search_market_for_vehicle_part(candidate_part["vehicle_part_id"])
            market_summary, market_evidence_status, block_reason = _normalize_market_summary(
                vehicle_summary=vehicle_summary,
                candidate_part=candidate_part,
                raw_market_summary=raw_market_summary,
            )
        except Exception as error:
            if _is_prepared_only_error(error):
                market_summary = _build_prepared_market_summary(candidate_part, error)
                if _should_treat_prepared_only_as_plausible(candidate_part, error):
                    market_evidence_status = "no_data_but_plausible"
                    block_reason = None
                    market_summary["evidence_status"] = market_evidence_status
                    market_summary["confidence_penalty"] = 0.55
                    market_summary["what_to_verify_in_yard"] = [
                        "Confirm the exact part identity and whether the part matches the planned market query.",
                        "Check visible condition, completeness, connectors, tabs, and any OEM markings.",
                        "Capture enough local detail to justify this as an offline-market experiment.",
                    ]
                    market_summary["data_to_collect"] = [
                        "OEM / stamped numbers if visible.",
                        "Condition notes with photos.",
                        "A tighter future market query for when live sold comps are available.",
                    ]
                else:
                    market_evidence_status = "prepared_only"
                    block_reason = "Market lookup was only prepared, not executed with real evidence."
            else:
                market_summary = _build_failed_market_summary(candidate_part, error)
                market_evidence_status = "failed"
                block_reason = f"Market lookup failed: {error}"

        market_candidates.append(
            {
                "vehicle_part_id": candidate_part["vehicle_part_id"],
                "part_name": candidate_part["part_name"],
                "candidate_score": candidate_part["candidate_score"],
                "candidate_reason": candidate_part["reason"],
                "candidate_source": candidate_part["source"],
                "candidate_strategy": candidate_part.get("candidate_strategy", "exploit"),
                "opportunity_lane": candidate_part.get("opportunity_lane", candidate_part.get("candidate_strategy", "exploit")),
                "memory_context": candidate_part.get("memory_context"),
                "triage_trace_json": candidate_part.get("triage_trace_json"),
                "market_evidence_status": market_evidence_status,
                "block_reason": block_reason,
                "market_summary": market_summary,
            }
        )

    return market_candidates


# Ask the LLM to review one market candidate, returning None on failure.

def _is_prepared_only_error(error: Exception) -> bool:
    error_message = str(error)
    return (
        "Missing SoldComps API key" in error_message
        or "optional 'requests' dependency" in error_message
    )


def _is_missing_api_key_error(error: Exception) -> bool:
    return "Missing SoldComps API key" in str(error)


def _should_treat_prepared_only_as_plausible(candidate_part: dict, error: Exception) -> bool:
    if not _is_missing_api_key_error(error):
        return False
    return float(candidate_part.get("candidate_score", 0.0) or 0.0) >= SCORING_WEIGHTS["thresholds"]["min_candidate_score"]


def _build_prepared_market_summary(candidate_part: dict, error: Exception) -> dict:
    return {
        "query": candidate_part["part_name"],
        "sold_count": 0,
        "raw_sold_count": 0,
        "filtered_sold_count": 0,
        "median_sold_price": 0.0,
        "average_sold_price": 0.0,
        "min_sold_price": 0.0,
        "max_sold_price": 0.0,
        "price_spread_ratio": 0.0,
        "accepted_title_count": 0,
        "rejected_title_count": 0,
        "sample_title_match_score": 0.0,
        "accepted_title_match_score": 0.0,
        "incompatible_title_count": 0,
        "incompatible_title_ratio": 0.0,
        "sold_timestamps": [],
        "average_gap_days": 0.0,
        "median_gap_days": 0.0,
        "gap_variance": 0.0,
        "sales_last_30d": 0,
        "sales_last_90d": 0,
        "sales_last_180d": 0,
        "recency_weighted_sales": 0.0,
        "market_liquidity_signal": 0.0,
        "liquidity_notes": ["Market lookup was prepared only, so liquidity could not be measured."],
        "generic_query_risk": 1.0,
        "confidence_penalty": 1.0,
        "estimated_net_after_friction": 0.0,
        "ambiguity_flags": ["prepared_only"],
        "sample_titles": [],
        "accepted_titles_sample": [],
        "rejected_titles_sample": [],
        "selected_sold_comps": [],
        "source": f"prepared_only:{error}",
    }


def _build_failed_market_summary(candidate_part: dict, error: Exception) -> dict:
    return {
        "query": candidate_part["part_name"],
        "sold_count": 0,
        "raw_sold_count": 0,
        "filtered_sold_count": 0,
        "median_sold_price": 0.0,
        "average_sold_price": 0.0,
        "min_sold_price": 0.0,
        "max_sold_price": 0.0,
        "price_spread_ratio": 0.0,
        "accepted_title_count": 0,
        "rejected_title_count": 0,
        "sample_title_match_score": 0.0,
        "accepted_title_match_score": 0.0,
        "incompatible_title_count": 0,
        "incompatible_title_ratio": 0.0,
        "sold_timestamps": [],
        "average_gap_days": 0.0,
        "median_gap_days": 0.0,
        "gap_variance": 0.0,
        "sales_last_30d": 0,
        "sales_last_90d": 0,
        "sales_last_180d": 0,
        "recency_weighted_sales": 0.0,
        "market_liquidity_signal": 0.0,
        "liquidity_notes": ["Market lookup failed, so liquidity could not be measured."],
        "generic_query_risk": 1.0,
        "confidence_penalty": 1.0,
        "estimated_net_after_friction": 0.0,
        "ambiguity_flags": ["failed"],
        "sample_titles": [],
        "accepted_titles_sample": [],
        "rejected_titles_sample": [],
        "selected_sold_comps": [],
        "source": f"failed:{error}",
    }


def _normalize_market_summary(
    vehicle_summary: dict,
    candidate_part: dict,
    raw_market_summary: dict,
) -> tuple[dict, str, str | None]:
    part_total_cost = float(candidate_part.get("yard_price", 0.0) or 0.0) + float(
        candidate_part.get("core_price", 0.0) or 0.0
    )
    market_friction = SCORING_WEIGHTS["thresholds"]["estimated_market_friction"]
    sold_items = raw_market_summary.get("sold_items", [])
    title_analysis = [
        _analyze_title_match(
            vehicle_summary=vehicle_summary,
            candidate_part=candidate_part,
            title=sold_item.get("title"),
        )
        for sold_item in sold_items
    ]
    accepted_items = [
        sold_item
        for sold_item, analysis in zip(sold_items, title_analysis)
        if analysis["accepted"]
    ]
    rejected_items = [
        sold_item
        for sold_item, analysis in zip(sold_items, title_analysis)
        if not analysis["accepted"]
    ]
    accepted_prices = [
        float(sold_item["sold_price"])
        for sold_item in accepted_items
        if sold_item.get("sold_price") is not None
    ]
    raw_median_sold_price = _safe_statistic(median, accepted_prices)
    raw_max_sold_price = max(accepted_prices) if accepted_prices else 0.0
    price_spread_ratio = (
        raw_max_sold_price / raw_median_sold_price
        if raw_median_sold_price > 0
        else 0.0
    )

    filtered_items = accepted_items
    outlier_filter_applied = False
    if accepted_prices and price_spread_ratio >= 4.0 and raw_median_sold_price > 0:
        minimum_allowed_price = raw_median_sold_price * 0.35
        maximum_allowed_price = raw_median_sold_price * 2.5
        filtered_items = [
            sold_item
            for sold_item in accepted_items
            if minimum_allowed_price <= float(sold_item["sold_price"]) <= maximum_allowed_price
        ]
        outlier_filter_applied = len(filtered_items) != len(accepted_items)

    filtered_prices = [
        float(sold_item["sold_price"])
        for sold_item in filtered_items
        if sold_item.get("sold_price") is not None
    ]
    liquidity_summary = _compute_liquidity_summary(filtered_items)
    filtered_median_sold_price = _safe_statistic(median, filtered_prices)
    filtered_average_sold_price = _safe_statistic(mean, filtered_prices)
    filtered_min_sold_price = min(filtered_prices) if filtered_prices else 0.0
    filtered_max_sold_price = max(filtered_prices) if filtered_prices else 0.0

    sample_title_match_score = _safe_statistic(
        mean,
        [analysis["score"] for analysis in title_analysis],
    )
    accepted_title_match_score = _safe_statistic(
        mean,
        [analysis["score"] for analysis in title_analysis if analysis["accepted"]],
    )
    incompatible_title_count = sum(
        1
        for analysis in title_analysis
        if analysis["incompatible"]
    )
    accepted_title_count = len(accepted_items)
    rejected_title_count = len(rejected_items)
    incompatible_title_ratio = (
        incompatible_title_count / len(sold_items)
        if sold_items
        else 0.0
    )
    generic_query_risk = _compute_generic_query_risk(candidate_part["part_name"], title_analysis)

    ambiguity_flags: list[str] = []
    if len(filtered_items) < 3:
        ambiguity_flags.append("low_sample_size")
    if sample_title_match_score < 0.45:
        ambiguity_flags.append("poor_title_match")
    if incompatible_title_count >= max(3, int(len(sold_items) * 0.5)):
        ambiguity_flags.append("too_many_incompatible_titles")
    if generic_query_risk >= 0.65:
        ambiguity_flags.append("generic_query_risk")
    if outlier_filter_applied:
        ambiguity_flags.append("outlier_filter_applied")
    if price_spread_ratio >= 8.0:
        ambiguity_flags.append("extreme_price_spread")
    if (
        liquidity_summary["market_liquidity_signal"] >= 0.70
        and (
            generic_query_risk >= 0.50
            or sample_title_match_score < 0.55
            or accepted_title_match_score < 0.60
        )
    ):
        ambiguity_flags.append("liquidity_from_generic_query")

    confidence_penalty = min(
        1.0,
        (0.12 if "low_sample_size" in ambiguity_flags else 0.0)
        + (0.35 if "poor_title_match" in ambiguity_flags else 0.0)
        + (0.35 if "too_many_incompatible_titles" in ambiguity_flags else 0.0)
        + (0.15 if "generic_query_risk" in ambiguity_flags else 0.0)
        + (0.10 if "outlier_filter_applied" in ambiguity_flags else 0.0)
        + (0.15 if "extreme_price_spread" in ambiguity_flags else 0.0)
        + (0.20 if "liquidity_from_generic_query" in ambiguity_flags else 0.0)
    )
    selected_sold_comps = _build_selected_sold_comps(
        vehicle_summary=vehicle_summary,
        candidate_part=candidate_part,
        filtered_items=filtered_items,
    )
    estimated_net_after_friction = filtered_median_sold_price - part_total_cost - market_friction

    market_summary = {
        "query": raw_market_summary["query"],
        "sold_count": len(filtered_items),
        "raw_sold_count": len(sold_items),
        "filtered_sold_count": len(filtered_items),
        "accepted_title_count": accepted_title_count,
        "rejected_title_count": rejected_title_count,
        "median_sold_price": filtered_median_sold_price,
        "average_sold_price": filtered_average_sold_price,
        "min_sold_price": filtered_min_sold_price,
        "max_sold_price": filtered_max_sold_price,
        "price_spread_ratio": round(price_spread_ratio, 4),
        "sample_title_match_score": round(sample_title_match_score, 4),
        "accepted_title_match_score": round(accepted_title_match_score, 4),
        "incompatible_title_count": incompatible_title_count,
        "incompatible_title_ratio": round(incompatible_title_ratio, 4),
        "sold_timestamps": liquidity_summary["sold_timestamps"],
        "average_gap_days": liquidity_summary["average_gap_days"],
        "median_gap_days": liquidity_summary["median_gap_days"],
        "gap_variance": liquidity_summary["gap_variance"],
        "sales_last_30d": liquidity_summary["sales_last_30d"],
        "sales_last_90d": liquidity_summary["sales_last_90d"],
        "sales_last_180d": liquidity_summary["sales_last_180d"],
        "recency_weighted_sales": liquidity_summary["recency_weighted_sales"],
        "market_liquidity_signal": liquidity_summary["market_liquidity_signal"],
        "liquidity_notes": liquidity_summary["liquidity_notes"],
        "generic_query_risk": round(generic_query_risk, 4),
        "confidence_penalty": round(confidence_penalty, 4),
        "estimated_net_after_friction": round(estimated_net_after_friction, 2),
        "ambiguity_flags": ambiguity_flags,
        "sample_titles": [sold_item.get("title") for sold_item in filtered_items[:5] if sold_item.get("title")],
        "accepted_titles_sample": [
            sold_item.get("title")
            for sold_item in filtered_items[:5]
            if sold_item.get("title")
        ],
        "rejected_titles_sample": [
            sold_item.get("title")
            for sold_item in rejected_items[:5]
            if sold_item.get("title")
        ],
        "selected_sold_comps": selected_sold_comps,
        "source": raw_market_summary["source"],
    }
    evidence_status, block_reason, what_to_verify_in_yard, data_to_collect = _classify_market_evidence(
        market_summary=market_summary,
        candidate_part=candidate_part,
        part_total_cost=part_total_cost,
    )
    market_summary["evidence_status"] = evidence_status
    market_summary["what_to_verify_in_yard"] = what_to_verify_in_yard
    market_summary["data_to_collect"] = data_to_collect

    return market_summary, evidence_status, block_reason


def _build_selected_sold_comps(vehicle_summary: dict, candidate_part: dict, filtered_items: list[dict]) -> list[dict]:
    selected_limit = SCORING_WEIGHTS["thresholds"]["selected_market_comp_limit"]
    selected_sold_comps: list[dict] = []
    for sold_item in filtered_items[:selected_limit]:
        title = sold_item.get("title")
        analysis = _analyze_title_match(
            vehicle_summary=vehicle_summary,
            candidate_part=candidate_part,
            title=title,
        )
        selected_sold_comps.append(
            {
                "title": title,
                "url": sold_item.get("url"),
                "sold_price": sold_item.get("sold_price"),
                "total_price": sold_item.get("total_price"),
                "sold_date": sold_item.get("sold_date"),
                "condition": sold_item.get("condition"),
                "title_match_score": round(float(analysis.get("score", 0.0) or 0.0), 4),
            }
        )
    return selected_sold_comps


def _compute_liquidity_summary(filtered_items: list[dict]) -> dict:
    parsed_datetimes = []
    for sold_item in filtered_items:
        sold_datetime = _parse_market_datetime(sold_item.get("sold_date"))
        if sold_datetime is not None:
            parsed_datetimes.append(sold_datetime)

    parsed_datetimes.sort()
    sold_timestamps = [sold_datetime.isoformat() for sold_datetime in parsed_datetimes]
    gap_days = [
        (current_datetime - previous_datetime).total_seconds() / 86400.0
        for previous_datetime, current_datetime in zip(parsed_datetimes, parsed_datetimes[1:])
    ]
    average_gap_days = round(_safe_statistic(mean, gap_days), 4)
    median_gap_days = round(_safe_statistic(median, gap_days), 4)
    gap_variance = round(_variance(gap_days), 4)

    now_utc = datetime.now(timezone.utc)
    sales_last_30d = sum(1 for sold_datetime in parsed_datetimes if (now_utc - sold_datetime).days <= 30)
    sales_last_90d = sum(1 for sold_datetime in parsed_datetimes if (now_utc - sold_datetime).days <= 90)
    sales_last_180d = sum(1 for sold_datetime in parsed_datetimes if (now_utc - sold_datetime).days <= 180)
    recency_weighted_sales = round(
        sum(_recency_sale_weight(now_utc, sold_datetime) for sold_datetime in parsed_datetimes),
        4,
    )

    freshness_signal = min(recency_weighted_sales / 4.0, 1.0)
    cadence_signal = 1.0
    if average_gap_days > 0:
        cadence_signal = max(0.0, 1.0 - min(average_gap_days, 120.0) / 120.0)
    variance_signal = 1.0
    if gap_variance > 0:
        variance_signal = max(0.0, 1.0 - min(gap_variance, 2500.0) / 2500.0)
    recent_sales_signal = min(sales_last_90d / 6.0, 1.0)

    if not parsed_datetimes:
        market_liquidity_signal = 0.0
    elif len(parsed_datetimes) == 1:
        market_liquidity_signal = round(min(recency_weighted_sales / 2.0, 0.45), 4)
    else:
        market_liquidity_signal = round(
            min(
                1.0,
                (freshness_signal * 0.35)
                + (recent_sales_signal * 0.30)
                + (cadence_signal * 0.20)
                + (variance_signal * 0.15),
            ),
            4,
        )

    liquidity_notes: list[str] = []
    if not parsed_datetimes:
        liquidity_notes.append("No sold timestamps were available for liquidity analysis.")
    else:
        if sales_last_30d >= 3 or recency_weighted_sales >= 2.5:
            liquidity_notes.append("Recent sales cadence looks active.")
        elif sales_last_90d >= 2:
            liquidity_notes.append("Demand appears recent but not highly frequent.")
        else:
            liquidity_notes.append("Sales appear sporadic or older.")

        if average_gap_days >= 45:
            liquidity_notes.append("Large average gaps suggest intermittent demand.")
        elif average_gap_days > 0 and average_gap_days <= 14:
            liquidity_notes.append("Short average gaps suggest consistent sell-through.")

        if gap_variance >= 900:
            liquidity_notes.append("Gap timing is volatile, so demand consistency is weaker.")
        elif len(gap_days) >= 2 and gap_variance <= 100:
            liquidity_notes.append("Sales timing is fairly consistent.")

    return {
        "sold_timestamps": sold_timestamps,
        "average_gap_days": average_gap_days,
        "median_gap_days": median_gap_days,
        "gap_variance": gap_variance,
        "sales_last_30d": sales_last_30d,
        "sales_last_90d": sales_last_90d,
        "sales_last_180d": sales_last_180d,
        "recency_weighted_sales": recency_weighted_sales,
        "market_liquidity_signal": market_liquidity_signal,
        "liquidity_notes": liquidity_notes,
    }


def _analyze_title_match(vehicle_summary: dict, candidate_part: dict, title: str | None) -> dict:
    normalized_title = (title or "").lower()
    normalized_year = str(vehicle_summary["year"])
    part_name = candidate_part["part_name"]

    make_match = title_names_make(vehicle_summary["make"], title)
    model_match = title_names_model(vehicle_summary["make"], vehicle_summary["model"], title)
    year_match = normalized_year in normalized_title
    part_match_score = part_match_ratio(part_name, title)
    score = (
        (0.30 if make_match else 0.0)
        + (0.30 if model_match else 0.0)
        + (0.15 if year_match else 0.0)
        + (0.25 * part_match_score)
    )
    incompatible = not make_match and not model_match
    # Make and year add confidence, but only the right part on the right model is proof.
    accepted = model_match and title_names_part(part_name, title)

    return {
        "score": round(score, 4),
        "accepted": accepted,
        "incompatible": incompatible,
    }


def _extract_part_tokens(part_name: str) -> list[str]:
    tokens = []
    for raw_token in part_name.lower().replace("/", " ").replace("-", " ").split():
        token = raw_token.strip()
        if len(token) < 4:
            continue
        if token in {"with", "without", "front", "rear", "left", "right"}:
            continue
        tokens.append(token)
    return tokens[:4]


def _compute_generic_query_risk(part_name: str, title_analysis: list[dict]) -> float:
    part_tokens = _extract_part_tokens(part_name)
    generic_token_count = sum(
        1
        for token in part_tokens
        if token in COMMON_GENERIC_PART_TOKENS
    )
    generic_part_ratio = generic_token_count / max(len(part_tokens), 1)
    title_acceptance_ratio = _safe_statistic(
        mean,
        [1.0 if analysis["accepted"] else 0.0 for analysis in title_analysis],
    )
    return min(1.0, (generic_part_ratio * 0.6) + ((1.0 - title_acceptance_ratio) * 0.4))


def _parse_market_datetime(value) -> datetime | None:
    normalized = _normalize_text(value)
    if normalized is None:
        return None
    try:
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        parsed_datetime = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed_datetime.tzinfo is None:
        return parsed_datetime.replace(tzinfo=timezone.utc)
    return parsed_datetime.astimezone(timezone.utc)


def _variance(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    average_value = _safe_statistic(mean, values)
    return _safe_statistic(mean, [(value - average_value) ** 2 for value in values])


def _recency_sale_weight(now_utc: datetime, sold_datetime: datetime) -> float:
    age_days = max((now_utc - sold_datetime).total_seconds() / 86400.0, 0.0)
    if age_days <= 30:
        return 1.0
    if age_days <= 90:
        return 0.7
    if age_days <= 180:
        return 0.4
    return 0.15


def _build_block_reason(market_summary: dict) -> str:
    flags = ", ".join(market_summary["ambiguity_flags"]) or "unknown_market_issue"
    return (
        f"Blocked by market quality controls: flags={flags}; "
        f"raw_sold_count={market_summary['raw_sold_count']}; "
        f"filtered_sold_count={market_summary['filtered_sold_count']}; "
        f"title_match={market_summary['sample_title_match_score']:.2f}; "
        f"incompatible_titles={market_summary['incompatible_title_count']}; "
        f"price_spread_ratio={market_summary['price_spread_ratio']:.2f}"
    )


def _safe_statistic(function_pointer, values: list[float]) -> float:
    if not values:
        return 0.0
    return float(function_pointer(values))


def _normalize_text(value) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _normalize_string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _tool_search_market_for_vehicle_part(vehicle_part_id: int) -> dict:
    return {
        "execution_success": True,
        "result": search_market_for_vehicle_part(vehicle_part_id),
        "metadata": {},
    }


def _tool_get_vehicle_parts(vehicle_id: int) -> dict:
    return {
        "execution_success": True,
        "result": get_vehicle_parts(vehicle_id),
        "metadata": {},
    }


def _tool_get_previous_experiences(
    part_fingerprint: str = None,
    vehicle_part_id: int = None,
    part_name: str = None,
    make: str = None,
    model: str = None,
    limit: int = 8,
) -> dict:
    return {
        "execution_success": True,
        "result": get_previous_experiences(
            part_fingerprint=part_fingerprint,
            vehicle_part_id=vehicle_part_id,
            part_name=part_name,
            make=make,
            model=model,
            limit=limit,
        ),
        "metadata": {},
    }


def _tool_get_failure_memory(
    part_fingerprint: str = None,
    vehicle_part_id: int = None,
    part_name: str = None,
    limit: int = 8,
) -> dict:
    return {
        "execution_success": True,
        "result": get_failure_memory(
            part_fingerprint=part_fingerprint,
            vehicle_part_id=vehicle_part_id,
            part_name=part_name,
            limit=limit,
        ),
        "metadata": {},
    }


def _tool_get_depletion_signals(
    part_fingerprint: str = None,
    part_name: str = None,
    vehicle_id: int = None,
    limit: int = 8,
) -> dict:
    return {
        "execution_success": True,
        "result": get_depletion_signals(
            part_fingerprint=part_fingerprint,
            part_name=part_name,
            vehicle_id=vehicle_id,
            limit=limit,
        ),
        "metadata": {},
    }


def _classify_market_evidence(
    market_summary: dict,
    candidate_part: dict,
    part_total_cost: float,
) -> tuple[str, str | None, list[str], list[str]]:
    evidence_status = "promising_experiment"
    block_reason = None
    what_to_verify_in_yard = [
        "Confirm the exact part identity and whether the part matches the sold-comp wording.",
        "Check visible condition, cracks, missing tabs, connector damage, and completeness.",
    ]
    data_to_collect = [
        "OEM / stamped numbers if visible.",
        "Condition notes with photos.",
        "Whether trim/year compatibility looks broader or narrower than the sold titles imply.",
    ]
    clear_title_mismatch = (
        market_summary["raw_sold_count"] >= 3
        and market_summary["accepted_title_count"] == 0
        and market_summary["incompatible_title_ratio"] >= 0.6
    )
    contradiction_from_titles = (
        "too_many_incompatible_titles" in market_summary["ambiguity_flags"]
        and market_summary["incompatible_title_ratio"] >= 0.75
        and market_summary["accepted_title_count"] <= 1
    )

    if clear_title_mismatch or contradiction_from_titles:
        evidence_status = "blocked_mismatch"
        block_reason = _build_block_reason(market_summary)
    elif (
        market_summary["filtered_sold_count"] >= 3
        and market_summary["estimated_net_after_friction"] <= SCORING_WEIGHTS["thresholds"]["clear_negative_profit_threshold"]
        and market_summary["accepted_title_count"] >= 2
    ):
        evidence_status = "blocked_mismatch"
        block_reason = (
            f"Blocked because sold comps imply clear negative economics: "
            f"estimated_net_after_friction={market_summary['estimated_net_after_friction']:.2f}."
        )
    elif market_summary["raw_sold_count"] == 0:
        evidence_status = "no_data_but_plausible"
        what_to_verify_in_yard.append("Check whether this part appears unusually complete, desirable, or easy to ship.")
        data_to_collect.append("Local uniqueness clues that justify a first-pass gamble despite no sold comps.")
    elif market_summary["filtered_sold_count"] < 3:
        evidence_status = "weak_experiment"
        what_to_verify_in_yard.append("Check whether this exact variant looks more desirable than the thin sold sample suggests.")
        data_to_collect.append("Extra photos and identifiers to improve future query precision.")
    elif (
        market_summary["filtered_sold_count"] >= 8
        and market_summary["estimated_net_after_friction"] >= SCORING_WEIGHTS["thresholds"]["clear_profit_buffer"]
        and market_summary["sample_title_match_score"] >= 0.60
        and market_summary["generic_query_risk"] < 0.40
    ):
        evidence_status = "confirmed"
        what_to_verify_in_yard.append("Verify the high-value condition assumptions before treating this as validated.")
        data_to_collect.append("Anything that confirms why the confirmed comps sold well: trim, completeness, OEM tags.")
    elif market_summary["estimated_net_after_friction"] > 0:
        evidence_status = "promising_experiment"
        what_to_verify_in_yard.append("Check whether the part condition and completeness are good enough to convert plausible comps into a repeatable pattern.")
        data_to_collect.append("Notes that explain why this experiment may outperform or underperform the sold sample.")
    else:
        evidence_status = "weak_experiment"
        what_to_verify_in_yard.append("Confirm whether the part condition is strong enough to overcome weak economics.")
        data_to_collect.append("Record what would make this part a repeatable future pattern or a one-off miss.")

    if "poor_title_match" in market_summary["ambiguity_flags"] and evidence_status != "blocked_mismatch":
        what_to_verify_in_yard.append("Double-check make/model/trim compatibility because the sold titles are noisy rather than clearly contradictory.")
        data_to_collect.append("Any label, casting, or OEM number that can tighten future market matching.")

    if "generic_query_risk" in market_summary["ambiguity_flags"] and evidence_status != "blocked_mismatch":
        what_to_verify_in_yard.append("Verify that the part is specific enough to avoid generic-comp contamination.")
        data_to_collect.append("Identifiers that can narrow future market searches for this part family.")

    if "liquidity_from_generic_query" in market_summary["ambiguity_flags"] and evidence_status != "blocked_mismatch":
        what_to_verify_in_yard.append("Treat fast sell-through carefully because the apparent liquidity may be coming from a broader generic part family.")
        data_to_collect.append("Specific identifiers that prove these fast-moving sold comps are the same exact part and not adjacent variants.")
        market_summary["liquidity_notes"] = list(market_summary.get("liquidity_notes", [])) + [
            "High liquidity was discounted because the sold titles may represent a broader generic query."
        ]

    return evidence_status, block_reason, what_to_verify_in_yard, data_to_collect
