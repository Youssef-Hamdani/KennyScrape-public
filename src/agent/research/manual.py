"""Manual, operator-triggered market research for ANY vehicle part.

One capped SoldComps search -> LLM title filtering -> scoring -> save/update one
opportunity. Used by the "Research market (1 search)" buttons for candidate ideas
and custom catalog parts. Never auto-runs; never loops.
"""
from __future__ import annotations

import json
from statistics import mean, median

from agent.catalog.intel import build_market_query, get_catalog_part_number
from agent.research.comp_filter import filter_sold_comp_titles_with_llm
from agent.workflows.market import _is_prepared_only_error, _normalize_market_summary
from agent.opportunities.scoring import build_opportunity_reason, score_market_opportunity
from db.repositories import (
    create_opportunity_row,
    get_opportunity_id_for_vehicle_part,
    get_opportunity_research_context,
    get_vehicle_part_context,
    link_feedback_to_opportunity,
    update_opportunity_market_research,
)

VALIDATED_EVIDENCE = {"confirmed", "promising_experiment"}
MIN_ACCEPTED_FOR_CONFIRMED = 3


def research_vehicle_part(
    conn,
    vehicle_id: int,
    vehicle_part_id: int,
    *,
    observed_notes: str | None = None,
    oem: str | None = None,
    side: str | None = None,
    color: str | None = None,
    trim: str | None = None,
    max_searches: int = 1,
    search_fn=None,
    llm=None,
    llm_filter=None,
) -> dict:
    if max_searches < 1:
        return {"ok": False, "reason": "budget_exhausted", "searches_used": 0}

    part_ctx = get_vehicle_part_context(conn, vehicle_part_id)
    if part_ctx is None or part_ctx["vehicle_id"] != vehicle_id:
        return {"ok": False, "reason": "unknown_vehicle_part", "searches_used": 0}

    opportunity_id = get_opportunity_id_for_vehicle_part(conn, vehicle_id, vehicle_part_id)
    existing_trace = {}
    if opportunity_id is not None:
        existing_ctx = get_opportunity_research_context(conn, opportunity_id)
        existing_trace = _load_json(existing_ctx.get("scoring_trace_json"), {}) if existing_ctx else {}
        if existing_ctx and existing_ctx.get("evidence_status") == "confirmed":
            return {
                "ok": False,
                "reason": "already_confirmed",
                "searches_used": 0,
                "message": "This part already has confirmed market evidence.",
            }

    part_name = part_ctx["part_name"]
    vehicle_summary = {
        "make": part_ctx.get("make") or "",
        "model": part_ctx.get("model") or "",
        "year": part_ctx.get("year") or "",
        "trim": part_ctx.get("trim"),
    }
    candidate_part = {
        "vehicle_part_id": vehicle_part_id,
        "part_name": part_name,
        "yard_price": part_ctx.get("yard_price") or 0.0,
        "core_price": part_ctx.get("core_price") or 0.0,
        "candidate_score": float(existing_trace.get("discovery_priority") or 0.4),
        "candidate_strategy": "explore",
    }

    if search_fn is None:
        from agent.tools.tools import search_market as search_fn  # late import (optional dep)

    def run_filter(query, titles):
        if llm_filter is not None:
            return llm_filter(query, part_name, vehicle_summary, titles)
        return filter_sold_comp_titles_with_llm(query, part_name, vehicle_summary, titles, llm=llm)

    # Catalog (RockAuto) part number, used only to build a cleaner query (not as proof).
    catalog_part_number = get_catalog_part_number(conn, vehicle_id=vehicle_id, part_name=part_name)
    query = _build_query(
        part_ctx,
        oem=oem,
        catalog_part_number=catalog_part_number,
        side=side,
        color=color,
        trim=trim,
        notes=observed_notes,
    )

    # ---- one capped search ----
    searches_used = 0
    raw = None
    try:
        raw = search_fn(query)
        searches_used = 1
    except Exception as error:  # noqa: BLE001
        if not _is_prepared_only_error(error):
            searches_used = 1

    raw_titles = (
        [item.get("title") for item in raw.get("sold_items", []) if item.get("title")]
        if raw
        else []
    )
    filter_result = run_filter(query, raw_titles) if raw_titles else _empty_filter()
    accepted_titles = set(filter_result["accepted_titles"])

    if raw is not None:
        accepted_items = [item for item in raw.get("sold_items", []) if item.get("title") in accepted_titles]
        raw_filtered = _rebuild_raw(raw, query, accepted_items)
        market_summary, evidence_status, _block = _normalize_market_summary(
            vehicle_summary=vehicle_summary,
            candidate_part=candidate_part,
            raw_market_summary=raw_filtered,
        )
    else:
        market_summary = _empty_market_summary(query)
        evidence_status = "no_data_but_plausible"

    accepted_count = filter_result["accepted_count"]
    rejected_count = filter_result["rejected_count"]
    total_titles = accepted_count + rejected_count
    rejection_ratio = (rejected_count / total_titles) if total_titles else 0.0

    # LLM filtering gates the evidence: too few accepted -> cannot be confirmed.
    if accepted_count == 0:
        evidence_status = "no_data_but_plausible"
    elif accepted_count < MIN_ACCEPTED_FOR_CONFIRMED and evidence_status == "confirmed":
        evidence_status = "promising_experiment"
    market_summary["evidence_status"] = evidence_status
    market_summary["confidence_penalty"] = min(
        1.0, float(market_summary.get("confidence_penalty", 0.0) or 0.0) + min(0.6, rejection_ratio * 0.6)
    )
    market_summary["llm_filter"] = {
        "accepted_count": accepted_count,
        "rejected_count": rejected_count,
        "confidence": filter_result["confidence"],
        "notes": filter_result["filter_notes"],
    }

    history = _safe_history(part_name, vehicle_summary)
    memory_context = existing_trace.get("memory_context_json")
    opportunity_result = score_market_opportunity(
        part=candidate_part,
        history=history,
        market_summary=market_summary,
        triage_score=candidate_part["candidate_score"],
        memory_context=memory_context,
    )

    sold_count = int(market_summary.get("sold_count", 0) or 0)
    median_sold_price = float(market_summary.get("median_sold_price", 0.0) or 0.0)
    useful = (
        evidence_status in VALIDATED_EVIDENCE
        and accepted_count >= 1
        and opportunity_result["estimated_net_profit"] > 0
    )
    originated_as_discovery = bool(existing_trace.get("originated_as_discovery") or existing_trace.get("is_discovery"))

    market_trace = {
        "evidence_status": evidence_status,
        "researched": True,
        "market_research_reason": "manual_part_research",
        "research_query": query,
        "used_oem": bool(oem),
        "sold_count": sold_count,
        "median_sold_price": median_sold_price,
        "searches_used": searches_used,
        "source": market_summary.get("source"),
        "llm_accepted_count": accepted_count,
        "llm_rejected_count": rejected_count,
        "llm_filter_confidence": filter_result["confidence"],
        "accepted_titles_sample": list(accepted_titles)[:5],
        "rejected_titles": filter_result["rejected_titles"][:8],
        "selected_sold_comps": market_summary.get("selected_sold_comps", []),
    }
    scoring_trace = dict(existing_trace)
    scoring_trace.update(
        {
            "market_researched": True,
            "market_research_reason": "manual_part_research",
            "originated_as_discovery": originated_as_discovery,
            "research_query": query,
            "research_used_oem": bool(oem),
            "llm_filter": market_summary["llm_filter"],
            "market_memory_contradiction": opportunity_result.get("market_memory_contradiction", {}),
        }
    )

    if useful:
        opportunity_type = "validated" if evidence_status == "confirmed" else "experiment"
        scoring_trace.update(
            {
                "is_discovery": False,
                "market_validated": True,
                "no_market_found": False,
                "final_score": opportunity_result["score"],
                "confidence": opportunity_result["confidence"],
                "urgency_score": opportunity_result["urgency_score"],
                "estimated_resale": opportunity_result["estimated_resale"],
                "estimated_net_profit": opportunity_result["estimated_net_profit"],
                "opportunity_score_components": opportunity_result.get("components", {}),
            }
        )
        score = opportunity_result["score"]
        confidence = opportunity_result["confidence"]
        urgency = opportunity_result["urgency_score"]
        net = opportunity_result["estimated_net_profit"]
        reason = "Market-validated (LLM-filtered comps). " + build_opportunity_reason(
            scoring_trace.get("discovery_reason") or part_name, market_summary, opportunity_result, memory_context=memory_context
        )
    else:
        opportunity_type = "researched_no_market"
        scoring_trace.update(
            {
                "market_validated": False,
                "no_market_found": accepted_count == 0,
                "rejected_market_result": accepted_count > 0,
                "market_sold_count": sold_count,
                "final_score": round(min(0.30, candidate_part["candidate_score"] * 0.30), 4),
            }
        )
        score = scoring_trace["final_score"]
        confidence = round(0.15 * candidate_part["candidate_score"], 4)
        urgency = float(existing_trace.get("urgency_score") or candidate_part["candidate_score"])
        net = None
        if accepted_count == 0:
            reason = f"Researched market: no usable comps after LLM filtering ({rejected_count} rejected). Keep collecting field data."
        else:
            reason = f"Researched market: {accepted_count} comp(s) but evidence too weak to recommend buying yet."

    opportunity_lane = "explore"  # never auto-promote to exploit

    if opportunity_id is not None:
        update_opportunity_market_research(
            conn,
            opportunity_id,
            score=score,
            confidence=confidence,
            urgency_score=urgency,
            estimated_net_profit=net,
            evidence_status=evidence_status,
            opportunity_type=opportunity_type,
            opportunity_lane=opportunity_lane,
            market_summary_json=market_summary,
            market_trace_json=market_trace,
            scoring_trace_json=scoring_trace,
            reason=reason,
        )
    else:
        # Insert on the PASSED connection so the whole request uses one connection.
        opportunity_id = create_opportunity_row(
            conn,
            {
                "vehicle_id": vehicle_id,
                "vehicle_part_id": vehicle_part_id,
                "part_name": part_name,
                "score": score,
                "reason": reason,
                "triage_trace_json": {
                    "candidate_strategy": "explore",
                    "opportunity_lane": "explore",
                    "candidate_source": "manual_research",
                    "candidate_reason": reason,
                },
                "market_trace_json": market_trace,
                "scoring_trace_json": scoring_trace,
                "opportunity_lane": opportunity_lane,
                "opportunity_type": opportunity_type,
                "evidence_status": evidence_status,
                "what_to_verify_in_yard": market_summary.get("what_to_verify_in_yard", []),
                "data_to_collect": market_summary.get("data_to_collect", []),
                "market_summary_json": market_summary,
                "estimated_net_profit": net,
                "confidence": confidence,
                "urgency_score": urgency,
                "source": "inferred",
                "data_origin": "pipeline",
                "status": "candidate",
            },
        )

    return {
        "ok": True,
        "opportunity_id": opportunity_id,
        "searches_used": searches_used,
        "validated": useful,
        "evidence_status": evidence_status,
        "sold_count": sold_count,
        "median_sold_price": median_sold_price,
        "estimated_net_profit": net,
        "accepted_count": accepted_count,
        "rejected_count": rejected_count,
        "used_oem": bool(oem),
        "query": query,
        "message": (
            f"Market validated: {accepted_count} comps kept (LLM filtered {rejected_count} noisy), "
            f"median ${median_sold_price:,.2f}."
            if useful
            else (
                f"Researched: no usable comps after filtering {rejected_count} noisy titles."
                if accepted_count == 0
                else f"Researched: {accepted_count} comps but not strong enough to buy yet."
            )
        ),
    }


# Research a manually-checked part (one search) and link the feedback row.
def research_manual_vehicle_part_check(
    conn,
    vehicle_id: int,
    vehicle_part_id: int,
    *,
    feedback_id: int | None = None,
    observed_notes: str | None = None,
    oem: str | None = None,
    side: str | None = None,
    color: str | None = None,
    trim: str | None = None,
    max_searches: int = 1,
    search_fn=None,
    llm=None,
    llm_filter=None,
) -> dict:
    result = research_vehicle_part(
        conn,
        vehicle_id,
        vehicle_part_id,
        observed_notes=observed_notes,
        oem=oem,
        side=side,
        color=color,
        trim=trim,
        max_searches=max_searches,
        search_fn=search_fn,
        llm=llm,
        llm_filter=llm_filter,
    )
    if result.get("ok") and feedback_id is not None and result.get("opportunity_id") is not None:
        link_feedback_to_opportunity(conn, feedback_id, result["opportunity_id"])
    return result


def _build_query(part_ctx, *, oem, catalog_part_number=None, side, color, trim, notes) -> str:
    return build_market_query(
        year=part_ctx.get("year"),
        make=part_ctx.get("make"),
        model=part_ctx.get("model"),
        trim=trim or part_ctx.get("trim"),
        part_name=part_ctx.get("part_name") or "",
        oem=oem,
        catalog_part_number=catalog_part_number,
        side=side,
        color=color,
    )


def _rebuild_raw(raw: dict, query: str, accepted_items: list[dict]) -> dict:
    prices = [float(item["sold_price"]) for item in accepted_items if item.get("sold_price") is not None]
    return {
        "query": query,
        "sold_count": len(accepted_items),
        "median_sold_price": _stat(median, prices),
        "average_sold_price": _stat(mean, prices),
        "min_sold_price": min(prices) if prices else 0.0,
        "max_sold_price": max(prices) if prices else 0.0,
        "sample_titles": [item.get("title") for item in accepted_items[:5] if item.get("title")],
        "sold_items": accepted_items,
        "source": raw.get("source", "sold_comps_api:v1"),
    }


def _empty_market_summary(query: str) -> dict:
    return {
        "source": "sold_comps_research",
        "query": query,
        "sold_count": 0,
        "median_sold_price": 0.0,
        "average_sold_price": 0.0,
        "min_sold_price": 0.0,
        "max_sold_price": 0.0,
        "market_liquidity_signal": 0.0,
        "confidence_penalty": 0.55,
        "evidence_status": "no_data_but_plausible",
        "liquidity_notes": [],
        "sample_titles": [],
        "selected_sold_comps": [],
    }


def _empty_filter() -> dict:
    return {
        "accepted_titles": [],
        "rejected_titles": [],
        "accepted_count": 0,
        "rejected_count": 0,
        "filter_notes": "No titles to filter.",
        "confidence": 1.0,
    }


def _safe_history(part_name, vehicle_summary) -> dict:
    try:
        from agent.tools.tools import get_known_part_history

        return get_known_part_history(
            part_name=part_name,
            make=vehicle_summary.get("make") or None,
            model=vehicle_summary.get("model") or None,
        )
    except Exception:  # noqa: BLE001
        return {"times_seen": 0, "times_pulled": 0, "times_sold": 0, "average_profit": 0}


def _stat(fn, values):
    return float(fn(values)) if values else 0.0


def _load_json(value, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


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
