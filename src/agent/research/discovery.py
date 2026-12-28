"""Optional, operator-triggered market validation for discovery targets.

Discovery targets never spend sold-comps automatically. When an operator decides
a target looks promising, this runs ONE sold-comps search for that single
opportunity, rescores it with the existing market/scoring logic, and either:
  * promotes it to a market-validated *explore* opportunity (never auto-exploit), or
  * keeps it as a discovery target ("inspect, don't buy yet") if no market is found.

The search function is injectable so tests never hit the real API.
"""
from __future__ import annotations

import json
import re

from agent.workflows.market import _is_prepared_only_error, _normalize_market_summary
from agent.opportunities.scoring import build_opportunity_reason, score_market_opportunity
from db.repositories import (
    get_feedback_notes_for_opportunity,
    get_opportunity_research_context,
    update_opportunity_market_research,
)


# Evidence levels that count as a real, market-validated finding.
VALIDATED_EVIDENCE = {"confirmed", "promising_experiment"}
ELIGIBLE_EVIDENCE = {"no_data_but_plausible", "unknown", None}


# Run a single capped market-research pass on one discovery opportunity.
#
# Returns a result dict describing the outcome. Never loops; at most
# `max_searches` sold-comps searches are issued (default 1).
def research_discovery_opportunity(conn, opportunity_id: int, max_searches: int = 1, search_fn=None) -> dict:
    context = get_opportunity_research_context(conn, opportunity_id)
    if context is None:
        return {"ok": False, "reason": "unknown_opportunity", "searches_used": 0}

    scoring_trace = _load_json(context.get("scoring_trace_json"), {})
    is_discovery = bool(scoring_trace.get("is_discovery")) or context.get("opportunity_type") == "discovery"
    evidence_status = context.get("evidence_status")
    already_validated = evidence_status == "confirmed" or bool(scoring_trace.get("market_validated"))

    if already_validated or not (is_discovery or evidence_status in ELIGIBLE_EVIDENCE):
        return {
            "ok": False,
            "reason": "not_eligible",
            "searches_used": 0,
            "message": "Only unproven discovery targets can be market-researched.",
        }

    if max_searches < 1:
        return {"ok": False, "reason": "budget_exhausted", "searches_used": 0}

    if search_fn is None:
        from agent.tools.tools import search_market as search_fn  # late import (optional dep)

    candidate_part = {
        "vehicle_part_id": context["vehicle_part_id"],
        "part_name": context["part_name"] or context.get("canonical_part_name"),
        "yard_price": context.get("kenny_price") or 0.0,
        "core_price": context.get("core_price") or 0.0,
        "candidate_score": float(scoring_trace.get("discovery_priority") or context.get("score") or 0.0),
        "candidate_strategy": "explore",
    }
    vehicle_summary = {
        "make": context.get("make") or "",
        "model": context.get("model") or "",
        "year": context.get("year") or "",
        "trim": context.get("trim"),
    }

    feedback_notes = get_feedback_notes_for_opportunity(
        conn, opportunity_id, vehicle_part_id=context["vehicle_part_id"]
    )
    oem_number = _extract_oem_number(feedback_notes)
    query = _build_research_query(context, candidate_part["part_name"], oem_number)

    # ---- the single, budget-capped search ----
    searches_used = 0
    raw_market_summary = None
    try:
        raw_market_summary = search_fn(query)
        searches_used = 1
    except Exception as error:  # noqa: BLE001 - network/dep errors are expected here
        if not _is_prepared_only_error(error):
            searches_used = 1  # the request likely reached the API and failed afterward

    if raw_market_summary is not None:
        market_summary, new_evidence, _block_reason = _normalize_market_summary(
            vehicle_summary=vehicle_summary,
            candidate_part=candidate_part,
            raw_market_summary=raw_market_summary,
        )
    else:
        market_summary = _empty_market_summary(query)
        new_evidence = "no_data_but_plausible"
    market_summary["evidence_status"] = new_evidence

    memory_context = scoring_trace.get("memory_context_json")
    opportunity_result = score_market_opportunity(
        part=candidate_part,
        history=_safe_history(candidate_part["part_name"], vehicle_summary),
        market_summary=market_summary,
        triage_score=candidate_part["candidate_score"],
        memory_context=memory_context,
    )

    sold_count = int(market_summary.get("sold_count", 0) or 0)
    median_sold_price = float(market_summary.get("median_sold_price", 0.0) or 0.0)
    validated = new_evidence in VALIDATED_EVIDENCE and sold_count >= 1

    candidate_reason = scoring_trace.get("discovery_reason") or context.get("reason") or ""
    new_scoring_trace = dict(scoring_trace)
    new_scoring_trace.update(
        {
            "originated_as_discovery": True,
            "market_researched": True,
            "market_research_reason": "manual_discovery_research",
            "candidate_source": "discovery",
            "research_query": query,
            "research_used_oem": bool(oem_number),
            "market_memory_contradiction": opportunity_result.get("market_memory_contradiction", {}),
        }
    )

    if validated:
        new_score = opportunity_result["score"]
        new_confidence = opportunity_result["confidence"]
        new_urgency = opportunity_result["urgency_score"]
        new_net = opportunity_result["estimated_net_profit"]
        new_type = "validated" if new_evidence == "confirmed" else "experiment"
        new_lane = "explore"  # never auto-promote to exploit
        new_scoring_trace.update(
            {
                "is_discovery": False,
                "originated_as_discovery": True,
                "market_validated": True,
                "no_market_found": False,
                "final_score": new_score,
                "confidence": new_confidence,
                "urgency_score": new_urgency,
                "estimated_resale": opportunity_result["estimated_resale"],
                "estimated_net_profit": new_net,
                "opportunity_score_components": opportunity_result.get("components", {}),
            }
        )
        reason = "Market-validated from discovery target. " + build_opportunity_reason(
            candidate_reason, market_summary, opportunity_result, memory_context=memory_context
        )
    else:
        # Keep it a discovery target: low buy score, inspect-urgency preserved.
        new_score = _as_float(context.get("score"), scoring_trace.get("final_score"))
        new_confidence = _as_float(context.get("confidence"), 0.0)
        new_urgency = _as_float(
            context.get("urgency_score"), scoring_trace.get("discovery_priority") or 0.0
        )
        new_net = None
        new_evidence = "no_data_but_plausible"
        new_type = "discovery"
        new_lane = "explore"
        new_scoring_trace.update(
            {
                "is_discovery": True,
                "market_validated": False,
                "no_market_found": True,
                "market_sold_count": sold_count,
            }
        )
        reason = (
            "Researched market: no market evidence found yet - keep inspecting and collecting "
            f"field data. {candidate_reason}"
        )

    market_trace = {
        "evidence_status": new_evidence,
        "researched": True,
        "research_query": query,
        "used_oem": bool(oem_number),
        "sold_count": sold_count,
        "median_sold_price": median_sold_price,
        "searches_used": searches_used,
        "source": market_summary.get("source"),
    }

    update_opportunity_market_research(
        conn,
        opportunity_id,
        score=new_score,
        confidence=new_confidence,
        urgency_score=new_urgency,
        estimated_net_profit=new_net,
        evidence_status=new_evidence,
        opportunity_type=new_type,
        opportunity_lane=new_lane,
        market_summary_json=market_summary,
        market_trace_json=market_trace,
        scoring_trace_json=new_scoring_trace,
        reason=reason,
    )

    return {
        "ok": True,
        "searches_used": searches_used,
        "validated": validated,
        "evidence_status": new_evidence,
        "sold_count": sold_count,
        "median_sold_price": median_sold_price,
        "estimated_net_profit": new_net,
        "used_oem": bool(oem_number),
        "query": query,
        "message": (
            f"Market validated: {sold_count} sold, median ${median_sold_price:,.2f}."
            if validated
            else "No market evidence found yet. Kept as a discovery target."
        ),
    }


def _build_research_query(context: dict, part_name: str, oem_number: str | None) -> str:
    make = _title(context.get("make"))
    model = _title(context.get("model"))
    if oem_number:
        fragments = [make, model, part_name, oem_number]
    else:
        fragments = [
            str(context["year"]) if context.get("year") else None,
            make,
            model,
            _title(context.get("trim")),
            part_name,
        ]
    return " ".join(fragment for fragment in fragments if fragment)


def _extract_oem_number(feedback_notes: list[dict]) -> str | None:
    for note in feedback_notes:
        texts = [note.get("operator_notes"), note.get("condition_notes")]
        human_feedback = _load_json(note.get("human_feedback_json"), {})
        if isinstance(human_feedback, dict):
            for key in ("oem", "oem_number", "part_number"):
                if human_feedback.get(key):
                    texts.append(str(human_feedback[key]))
        for text in texts:
            oem = _scan_oem(text)
            if oem:
                return oem
    return None


def _scan_oem(text) -> str | None:
    if not text:
        return None
    explicit = re.search(r"oem[#:\s-]*([A-Za-z0-9][A-Za-z0-9-]{4,})", str(text), re.IGNORECASE)
    if explicit:
        return explicit.group(1)
    for token in re.findall(r"\b[A-Za-z0-9-]{6,}\b", str(text)):
        if any(ch.isdigit() for ch in token) and any(ch.isalpha() for ch in token):
            return token
    return None


def _safe_history(part_name: str, vehicle_summary: dict) -> dict:
    try:
        from agent.tools.tools import get_known_part_history

        return get_known_part_history(
            part_name=part_name,
            make=vehicle_summary.get("make") or None,
            model=vehicle_summary.get("model") or None,
        )
    except Exception:  # noqa: BLE001 - history is best-effort for discovery parts
        return {"times_seen": 0, "times_pulled": 0, "times_sold": 0, "average_profit": 0}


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
    }


def _load_json(value, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _as_float(value, fallback) -> float:
    for candidate in (value, fallback):
        if candidate is not None:
            try:
                return float(candidate)
            except (TypeError, ValueError):
                continue
    return 0.0


def _title(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text.title() if text else None
