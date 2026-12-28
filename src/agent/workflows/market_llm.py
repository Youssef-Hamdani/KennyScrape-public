"""Optional LLM review helpers for market evidence."""

from agent.core.runner import AgentRunner
from agent.core.executor import ToolCallContext, ToolExecutor
from agent.opportunities.scoring import SCORING_WEIGHTS
from agent.tools.tools import (
    get_depletion_signals,
    get_failure_memory,
    get_previous_experiences,
    get_vehicle_parts,
    search_market_for_vehicle_part,
)
from agent.workflows.market_evidence import _normalize_string_list, _normalize_text

def CreateMarketLlmRunner(llm, *, name: str = "market_reasoning_agent", max_steps: int = 4):
    tool_executor = ToolExecutor(f"{name}_tools")
    tool_executor.RegisterTool(
        ToolCallContext(
            name="search_market_for_vehicle_part",
            function_pointer=_tool_search_market_for_vehicle_part,
            expected_arguments={"vehicle_part_id": int},
            description="Run the local sold-comps market lookup for one candidate vehicle_part_id.",
            example_usage={"vehicle_part_id": 262793},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_vehicle_parts",
            function_pointer=_tool_get_vehicle_parts,
            expected_arguments={"vehicle_id": int},
            description="Return the local vehicle metadata and available parts for one vehicle_id.",
            example_usage={"vehicle_id": 448},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_previous_experiences",
            function_pointer=_tool_get_previous_experiences,
            expected_arguments={
                "part_fingerprint": str,
                "vehicle_part_id": int,
                "part_name": str,
                "make": str,
                "model": str,
                "limit": int,
            },
            description="Return compact field-feedback memory for a candidate part.",
            example_usage={"part_name": "Alternator", "make": "Nissan", "model": "Sentra", "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_failure_memory",
            function_pointer=_tool_get_failure_memory,
            expected_arguments={"part_fingerprint": str, "vehicle_part_id": int, "part_name": str, "limit": int},
            description="Return compact failure-memory summaries for similar parts.",
            example_usage={"part_name": "Module", "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_depletion_signals",
            function_pointer=_tool_get_depletion_signals,
            expected_arguments={"part_fingerprint": str, "part_name": str, "vehicle_id": int, "limit": int},
            description="Return compact depletion signals from prior field checks.",
            example_usage={"part_name": "Headlight", "vehicle_id": 448, "limit": 5},
            expected_return_type=dict,
        )
    )
    return AgentRunner(
        name=name,
        llm=llm,
        tool_executor=tool_executor,
        max_steps=max_steps,
        prompt_context=(
            "You are the Market Agent in a scrapyard intelligence pipeline. "
            "You receive candidate parts from the upstream Triage Agent. "
            "Your job is to validate and normalize sold-market evidence before the downstream OpportunityPipeline "
            "scores and saves opportunities. The MVP goal is learning and data growth, not only safe approvals. "
            "Preserve whether each candidate came from the exploit lane or the explore lane. "
            "Each candidate includes a compact real-world memory summary showing field feedback, failure memory, "
            "and depletion risk. Use that default memory summary first, and call memory tools only when you need deeper history. "
            "Block only when evidence clearly contradicts the opportunity. "
            "If evidence is weak but plausible, keep it as an experiment. "
            "Classify evidence into confirmed, promising_experiment, weak_experiment, blocked_mismatch, "
            "or no_data_but_plausible. You may re-run market lookup for clarification if needed. "
            "Do not save opportunities and do not change triage scope."
        ),
    )


# Run sold-comps lookup and classify evidence for every triage candidate.

def _run_llm_market_reasoning(llm_runner, vehicle_summary: dict, triage_output: dict, market_candidate: dict) -> dict | None:
    llm_context = _build_market_llm_context(vehicle_summary, triage_output, market_candidate)
    try:
        llm_result = llm_runner.Run(llm_context)
    except Exception:
        return None
    return _validate_llm_market_result(llm_result)


# Prepare compact vehicle, triage, and market fields for LLM review.
def _build_market_llm_context(vehicle_summary: dict, triage_output: dict, market_candidate: dict) -> dict:
    market_summary = market_candidate["market_summary"]
    title_limit = SCORING_WEIGHTS["thresholds"]["llm_market_context_title_limit"]
    return {
        "task": (
            "Review the deterministic market evidence for one triaged part. "
            "You may use tools for clarification, but your job is classification for learning, not early rejection. "
            "Return ONLY a final JSON object with keys: market_evidence_status_override, "
            "confidence_penalty_adjustment, block_reason, accepted_titles_notes, rejected_titles_notes, uncertainty_notes. "
            "Use blocked_mismatch only when evidence clearly contradicts the opportunity. "
            "If evidence is weak but plausible, prefer promising_experiment, weak_experiment, or no_data_but_plausible. "
            "Do not save opportunities and do not modify triage."
        ),
        "vehicle": {
            "vehicle_id": vehicle_summary["vehicle_id"],
            "year": vehicle_summary["year"],
            "make": vehicle_summary["make"],
            "model": vehicle_summary["model"],
            "trim": vehicle_summary["trim"],
            "branch": vehicle_summary["branch"],
            "date_listed": vehicle_summary["date_listed"],
        },
        "triage_handoff": {
            "triage_decision": triage_output.get("triage_decision"),
            "candidate_part": {
                "vehicle_part_id": market_candidate["vehicle_part_id"],
                "part_name": market_candidate["part_name"],
                "candidate_score": market_candidate["candidate_score"],
                "candidate_reason": market_candidate["candidate_reason"],
                "candidate_source": market_candidate["candidate_source"],
                "candidate_strategy": market_candidate.get("candidate_strategy", "exploit"),
                "opportunity_lane": market_candidate.get("opportunity_lane", market_candidate.get("candidate_strategy", "exploit")),
                "memory_context": market_candidate.get("memory_context"),
                "triage_trace_json": market_candidate.get("triage_trace_json"),
            },
        },
        "deterministic_market_result": {
            "market_evidence_status": market_candidate["market_evidence_status"],
            "block_reason": market_candidate["block_reason"],
            "market_summary": {
                "query": market_summary["query"],
                "raw_sold_count": market_summary["raw_sold_count"],
                "filtered_sold_count": market_summary["filtered_sold_count"],
                "median_sold_price": market_summary["median_sold_price"],
                "average_sold_price": market_summary["average_sold_price"],
                "price_spread_ratio": market_summary["price_spread_ratio"],
                "sample_title_match_score": market_summary["sample_title_match_score"],
                "incompatible_title_count": market_summary["incompatible_title_count"],
                "average_gap_days": market_summary["average_gap_days"],
                "median_gap_days": market_summary["median_gap_days"],
                "gap_variance": market_summary["gap_variance"],
                "sales_last_30d": market_summary["sales_last_30d"],
                "sales_last_90d": market_summary["sales_last_90d"],
                "sales_last_180d": market_summary["sales_last_180d"],
                "recency_weighted_sales": market_summary["recency_weighted_sales"],
                "market_liquidity_signal": market_summary["market_liquidity_signal"],
                "liquidity_notes": market_summary["liquidity_notes"],
                "generic_query_risk": market_summary["generic_query_risk"],
                "confidence_penalty": market_summary["confidence_penalty"],
                "ambiguity_flags": market_summary["ambiguity_flags"],
                "accepted_titles_sample": market_summary["accepted_titles_sample"][:title_limit],
                "rejected_titles_sample": market_summary["rejected_titles_sample"][:title_limit],
            },
        },
        "rules": {
            "allowed_tools": ["search_market_for_vehicle_part", "get_vehicle_parts"],
            "optional_memory_tools": [
                "get_previous_experiences",
                "get_failure_memory",
                "get_depletion_signals",
            ],
            "forbidden_actions": ["save opportunity", "change triage scope"],
            "downstream_consumer": "OpportunityPipeline",
            "market_agent_task": "Confirm or reject the triage assumption using structured triage trace plus sold-comp evidence.",
        },
    }


# Coerce LLM market output into the expected bounded schema.
def _validate_llm_market_result(llm_result) -> dict | None:
    if not isinstance(llm_result, dict):
        return None
    status_override = llm_result.get("market_evidence_status_override")
    if status_override not in {
        "confirmed",
        "promising_experiment",
        "weak_experiment",
        "blocked_mismatch",
        "no_data_but_plausible",
        "prepared_only",
        "failed",
        None,
    }:
        return None
    penalty_adjustment = llm_result.get("confidence_penalty_adjustment", 0.0)
    try:
        penalty_adjustment = float(penalty_adjustment)
    except (TypeError, ValueError):
        return None
    return {
        "market_evidence_status_override": status_override,
        "confidence_penalty_adjustment": penalty_adjustment,
        "block_reason": _normalize_text(llm_result.get("block_reason")),
        "accepted_titles_notes": _normalize_string_list(llm_result.get("accepted_titles_notes")),
        "rejected_titles_notes": _normalize_string_list(llm_result.get("rejected_titles_notes")),
        "uncertainty_notes": _normalize_string_list(llm_result.get("uncertainty_notes")),
    }


# Overlay validated LLM market fields while preserving raw deterministic data.
def _merge_llm_market_result(market_candidate: dict, llm_market_result: dict) -> dict:
    merged_candidate = {
        **market_candidate,
        "market_summary": dict(market_candidate["market_summary"]),
    }
    summary = merged_candidate["market_summary"]
    current_status = market_candidate["market_evidence_status"]
    override_status = llm_market_result["market_evidence_status_override"]
    if override_status is not None and current_status not in {"prepared_only", "failed"}:
        merged_candidate["market_evidence_status"] = override_status
        summary["evidence_status"] = override_status
        if override_status == "blocked_mismatch" and llm_market_result["block_reason"]:
            merged_candidate["block_reason"] = llm_market_result["block_reason"]
        elif override_status == "blocked_mismatch" and merged_candidate["block_reason"] is None:
            merged_candidate["block_reason"] = (
                "LLM reclassified the evidence as a clear mismatch."
            )
        elif override_status != "blocked_mismatch":
            merged_candidate["block_reason"] = None

    penalty_limit = SCORING_WEIGHTS["thresholds"]["llm_market_confidence_penalty_adjustment_limit"]
    penalty_adjustment = max(
        min(llm_market_result["confidence_penalty_adjustment"], penalty_limit),
        -penalty_limit,
    )
    summary["confidence_penalty"] = round(
        min(1.0, max(0.0, float(summary.get("confidence_penalty", 0.0)) + penalty_adjustment)),
        4,
    )
    summary["llm_accepted_titles_notes"] = llm_market_result["accepted_titles_notes"]
    summary["llm_rejected_titles_notes"] = llm_market_result["rejected_titles_notes"]
    summary["llm_uncertainty_notes"] = llm_market_result["uncertainty_notes"]

    if llm_market_result["uncertainty_notes"]:
        uncertainty_flag = "llm_uncertainty"
        if uncertainty_flag not in summary["ambiguity_flags"]:
            summary["ambiguity_flags"] = list(summary["ambiguity_flags"]) + [uncertainty_flag]

    return merged_candidate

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
