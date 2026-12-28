"""Template presenter helpers for operator web routes."""

from __future__ import annotations

import json

from operator_web.utils import (
    _bool_query_param,
    _build_part_fingerprint,
    _json_loads,
    _listify_jsonish,
    _optional_int,
    _optional_text,
    _quick_status_actions,
    _quick_trip_item_actions,
    _to_float,
    _to_float_or_none,
)

def _is_high_chance_pull(opportunity: dict) -> bool:
    lane = (_optional_text(opportunity.get("opportunity_lane")) or "").lower()
    evidence = (_optional_text(opportunity.get("evidence_status")) or "").lower()
    return lane == "exploit" or evidence == "confirmed"


# Convert a vehicle row into the compact list-card shape for templates.
def _present_vehicle_card(row: dict) -> dict:
    return {
        **row,
        "estimated_total_net": _to_float(row.get("estimated_total_net")),
        "estimated_total_resale": _to_float(row.get("estimated_total_resale")),
        "best_final_score": _to_float_or_none(row.get("best_final_score")),
        "best_urgency": _to_float_or_none(row.get("best_urgency")),
        "best_confidence": _to_float_or_none(row.get("best_confidence")),
    }


# Aggregate vehicle-level opportunity totals for branch views.
def _build_vehicle_summary(first_row: dict, opportunities: list[dict], image_url) -> dict:
    estimated_total_net = sum(
        _to_float(opportunity.get("estimated_net_profit")) for opportunity in opportunities
    )
    best_score = _max_optional_value(
        opportunity.get("score") for opportunity in opportunities
    )
    best_urgency = _max_optional_value(
        opportunity.get("urgency_score") for opportunity in opportunities
    )
    has_contradiction = any(
        opportunity.get("contradiction_warning") for opportunity in opportunities
    )
    return {
        "vehicle_id": first_row.get("vehicle_id"),
        "year": first_row.get("year"),
        "make": first_row.get("make"),
        "model": first_row.get("model"),
        "trim": first_row.get("trim"),
        "branch_id": first_row.get("branch_id"),
        "branch_name": first_row.get("branch_name"),
        "vehicle_url": first_row.get("vehicle_url"),
        "image_url": image_url,
        "opportunity_count": len(opportunities),
        "estimated_total_net": estimated_total_net,
        "best_score": best_score,
        "best_urgency": best_urgency,
        "has_contradiction": has_contradiction,
    }


def _max_optional_value(values) -> float | None:
    best: float | None = None
    for value in values:
        if value is None:
            continue
        numeric = float(value)
        best = numeric if best is None else max(best, numeric)
    return best


def _present_catalogue_vehicle(row: dict) -> dict:
    return {
        **row,
        "opportunity_count": int(row.get("opportunity_count") or 0),
        "researched_count": int(row.get("researched_count") or 0),
        "discovery_count": int(row.get("discovery_count") or 0),
        "mm_commonness": int(row.get("mm_commonness") or 0),
        "days_on_yard": _days_on_yard(row.get("date_added") or row.get("first_seen_at")),
    }


def _present_vehicle_overview(header: dict, opportunities: list[dict]) -> dict:
    estimated_total_net = sum(_to_float(opp.get("estimated_net_profit")) for opp in opportunities)
    return {
        "vehicle_id": header.get("vehicle_id"),
        "year": header.get("year"),
        "make": header.get("make"),
        "model": header.get("model"),
        "trim": header.get("trim"),
        "branch_id": header.get("branch_id"),
        "branch_name": header.get("branch_name"),
        "vehicle_url": header.get("vehicle_url"),
        "image_url": header.get("image_url"),
        "opportunity_count": len(opportunities),
        "estimated_total_net": estimated_total_net,
        "best_score": _max_optional_value(opp.get("score") for opp in opportunities),
        "best_urgency": _max_optional_value(opp.get("urgency_score") for opp in opportunities),
        "has_contradiction": any(opp.get("contradiction_warning") for opp in opportunities),
        "days_on_yard": _days_on_yard(header.get("date_added") or header.get("first_seen_at")),
    }


def _present_candidate_idea(idea: dict) -> dict:
    return {
        **idea,
        "yard_price": _to_float_or_none(idea.get("yard_price")),
        "discovery_priority": _to_float_or_none(idea.get("discovery_priority")),
    }


def _present_market_research_queue_item(queue_item: dict) -> dict:
    request_kind = _optional_text(queue_item.get("request_kind")) or "vehicle_part"
    request_kind_label = (
        "Discovery target"
        if request_kind == "discovery_opportunity"
        else "Candidate idea"
    )
    return {
        **queue_item,
        "request_kind_label": request_kind_label,
    }


def _days_on_yard(date_text) -> int | None:
    normalized = _optional_text(date_text)
    if normalized is None:
        return None
    try:
        from datetime import date

        listed = date.fromisoformat(normalized[:10])
        return max(0, (date.today() - listed).days)
    except (ValueError, TypeError):
        return None


# Convert an opportunity row into the compact card shape for templates.
def _present_opportunity_card(row: dict) -> dict:
    scoring_trace = _json_loads(row.get("scoring_trace_json"), {})
    market_summary = _json_loads(row.get("market_summary_json"), {})
    memory_context = _json_loads(scoring_trace.get("memory_context_json"), {})
    contradiction = _json_loads(scoring_trace.get("market_memory_contradiction"), {})
    contradiction_notes = contradiction.get("notes") or []
    contradiction_warning = contradiction_notes[0] if contradiction.get("has_contradiction") else None

    is_discovery = bool(scoring_trace.get("is_discovery")) or row.get("opportunity_type") == "discovery"
    market_validated = bool(scoring_trace.get("market_validated")) or row.get("evidence_status") == "confirmed"
    market_researched = bool(scoring_trace.get("market_researched"))
    no_market_found = bool(scoring_trace.get("no_market_found"))
    research_recommended = bool(scoring_trace.get("research_recommended"))
    discovery_priority_value = _to_float_or_none(scoring_trace.get("discovery_priority")) or 0.0
    can_research_market = (
        is_discovery
        and discovery_priority_value >= 0.55
        and row.get("evidence_status") in {"no_data_but_plausible", "unknown", None}
        and not market_validated
        and (not market_researched or research_recommended)
    )

    return {
        **row,
        "part_name": row.get("part_name") or row.get("canonical_part_name"),
        "score": _to_float_or_none(row.get("score")),
        "confidence": _to_float_or_none(row.get("confidence")),
        "urgency_score": _to_float_or_none(row.get("urgency_score")),
        "estimated_net_profit": _to_float_or_none(row.get("estimated_net_profit")),
        "estimated_resale": _to_float_or_none(scoring_trace.get("estimated_resale"))
        or _to_float_or_none(market_summary.get("median_sold_price")),
        "memory_risk_level": memory_context.get("memory_risk_level"),
        "contradiction_warning": contradiction_warning,
        "why_pick": row.get("reason") or row.get("reasoning"),
        "what_to_verify_in_yard": _listify_jsonish(row.get("what_to_verify_in_yard")),
        "data_to_collect": _listify_jsonish(row.get("data_to_collect")),
        "is_discovery": is_discovery,
        "discovery_priority": _to_float_or_none(scoring_trace.get("discovery_priority")),
        "discovery_tier": scoring_trace.get("discovery_tier"),
        "discovery_tags": list(scoring_trace.get("discovery_tags") or []),
        "discovery_reason": scoring_trace.get("discovery_reason"),
        "market_validated": market_validated,
        "market_researched": market_researched,
        "no_market_found": no_market_found,
        "research_recommended": research_recommended,
        "can_research_market": can_research_market,
        "market_sold_count": int(scoring_trace.get("market_sold_count") or market_summary.get("sold_count") or 0),
        "median_sold_price": _to_float_or_none(market_summary.get("median_sold_price")),
        "quick_status_actions": _quick_status_actions(row.get("operator_status")),
    }


# Convert an opportunity row into a detailed template-friendly dictionary.
def _present_opportunity_detail(row: dict) -> dict:
    market_summary = _json_loads(row.get("market_summary_json"), {})
    triage_trace = _json_loads(row.get("triage_trace_json"), {})
    scoring_trace = _json_loads(row.get("scoring_trace_json"), {})
    memory_context = _json_loads(scoring_trace.get("memory_context_json"), {})
    contradiction = _json_loads(scoring_trace.get("market_memory_contradiction"), {})

    part_name = row.get("part_name") or row.get("canonical_part_name")
    triage_reason = (
        triage_trace.get("candidate_reason")
        or triage_trace.get("reason")
        or row.get("reason")
        or row.get("reasoning")
    )
    scoring_reason = row.get("reason") or row.get("reasoning")
    what_to_verify = _listify_jsonish(row.get("what_to_verify_in_yard"))
    data_to_collect = _listify_jsonish(row.get("data_to_collect"))

    return {
        **row,
        "part_name": part_name,
        "part_fingerprint": _build_part_fingerprint(
            year=row.get("year"),
            make=row.get("make"),
            model=row.get("model"),
            part_name=part_name,
            vehicle_part_id=row.get("vehicle_part_id"),
        ),
        "score": _to_float_or_none(row.get("score")),
        "confidence": _to_float_or_none(row.get("confidence")),
        "urgency_score": _to_float_or_none(row.get("urgency_score")),
        "estimated_net_profit": _to_float_or_none(row.get("estimated_net_profit")),
        "estimated_resale": _to_float_or_none(scoring_trace.get("estimated_resale"))
        or _to_float_or_none(market_summary.get("median_sold_price")),
        "market_summary": market_summary,
        "selected_market_comps": _extract_selected_market_comps(market_summary),
        "triage_reason": triage_reason,
        "scoring_reason": scoring_reason,
        "memory_notes": list(memory_context.get("memory_notes") or []),
        "memory_risk_level": memory_context.get("memory_risk_level"),
        "contradiction": contradiction,
        "contradiction_notes": list(contradiction.get("notes") or []),
        "what_to_verify_in_yard": what_to_verify,
        "data_to_collect": data_to_collect,
        "quick_status_actions": _quick_status_actions(row.get("operator_status")),
    }


# Extract the sold-comps evidence that should be shown to the operator.
def _extract_selected_market_comps(market_summary: dict) -> list[dict]:
    selected_market_comps = []
    raw_selected_market_comps = market_summary.get("selected_sold_comps") or market_summary.get("sold_items") or []
    for comp in raw_selected_market_comps:
        if not isinstance(comp, dict):
            continue
        title = _optional_text(comp.get("title"))
        url = _optional_text(comp.get("url"))
        if title is None and url is None:
            continue
        selected_market_comps.append(
            {
                "title": title or url,
                "url": url,
                "sold_price": _to_float_or_none(comp.get("sold_price")),
                "total_price": _to_float_or_none(comp.get("total_price")),
                "sold_date": _optional_text(comp.get("sold_date")),
                "condition": _optional_text(comp.get("condition")),
                "title_match_score": _to_float_or_none(comp.get("title_match_score")),
            }
        )

    if selected_market_comps:
        return selected_market_comps

    fallback_titles = market_summary.get("sample_titles") or []
    return [
        {
            "title": _optional_text(title),
            "url": None,
            "sold_price": None,
            "total_price": None,
            "sold_date": None,
            "condition": None,
            "title_match_score": None,
        }
        for title in fallback_titles
        if _optional_text(title) is not None
    ]


__all__ = [name for name in globals() if not name.startswith("__")]
