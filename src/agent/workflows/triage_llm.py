"""Optional LLM review helpers for triage."""

import json

from agent.core.runner import AgentRunner
from agent.core.executor import ToolCallContext, ToolExecutor
from agent.opportunities.scoring import SCORING_WEIGHTS, build_lane_candidate_score
from agent.tools.tools import (
    get_depletion_signals,
    get_failure_memory,
    get_known_part_history,
    get_previous_experiences,
    get_vehicle_parts,
)
from agent.workflows.triage_engine import (
    _append_memory_note_to_reason,
    _build_candidate_part,
    _group_candidate_parts_by_strategy,
    _selected_part_analyses_for_llm,
    _select_mixed_candidate_parts,
)

def CreateTriageLlmRunner(llm, *, name: str = "triage_reasoning_agent", max_steps: int = 4):
    tool_executor = ToolExecutor(f"{name}_tools")
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_known_part_history",
            function_pointer=_tool_get_known_part_history,
            expected_arguments={"part_name": str, "make": str, "model": str},
            description="Return historical part performance for a given part and vehicle family.",
            example_usage={"part_name": "Alternator", "make": "Nissan", "model": "Sentra"},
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
            description="Return compact field-feedback summaries for a candidate part and vehicle family.",
            example_usage={"part_name": "Alternator", "make": "Nissan", "model": "Sentra", "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_failure_memory",
            function_pointer=_tool_get_failure_memory,
            expected_arguments={"part_fingerprint": str, "vehicle_part_id": int, "part_name": str, "limit": int},
            description="Return compact failure-memory summaries for similar past part opportunities.",
            example_usage={"part_name": "Instrument Cluster", "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_depletion_signals",
            function_pointer=_tool_get_depletion_signals,
            expected_arguments={"part_fingerprint": str, "part_name": str, "vehicle_id": int, "limit": int},
            description="Return compact depletion signals for similar parts on recent yard checks.",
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
            "You are the Triage Agent in a scrapyard intelligence pipeline. "
            "You receive many vehicles and their available parts from inventory snapshots. "
            "Your job is to decide whether a vehicle is worth further research and which parts should be handed "
            "to the downstream Market Agent. You are upstream of Market Agent and OpportunityPipeline. "
            "This MVP is both an exploitation engine and a discovery engine, so preserve a mix of obvious winners "
            "and weird but plausible exploration candidates. A deterministic Kenny part-definition filter runs first, "
            "so you will receive only a compact shortlist plus filtering summary counts, not all raw yard parts. "
            "Each candidate includes a compact real-world memory summary showing field feedback, failure memory, "
            "and depletion risk. Use that default memory summary first, and call tools only when you need deeper history. "
            "Do not run market research. Do not save opportunities. "
            "When uncertain, explain what should be researched next rather than pretending certainty."
        ),
    )


# Score parts locally and keep traces needed for optional LLM review.

def _run_llm_triage_reasoning(llm_runner, deterministic_state: dict) -> dict | None:
    llm_context = _build_llm_context(deterministic_state)
    try:
        llm_result = llm_runner.Run(llm_context)
    except Exception:
        return None
    return _validate_llm_triage_result(llm_result)


# Shrink deterministic state to the fields useful for LLM review.
def _build_llm_context(deterministic_state: dict) -> dict:
    vehicle_summary = deterministic_state["vehicle_summary"]
    selected_candidates = [
        {
            "vehicle_part_id": part_analysis["vehicle_part_id"],
            "part_name": part_analysis["part_name"],
            "yard_price": part_analysis["yard_price"],
            "core_price": part_analysis["core_price"],
            "deterministic_candidate_score": part_analysis["triage_score"],
            "deterministic_exploration_score": part_analysis["exploration_score"],
            "deterministic_source": part_analysis["triage_source"],
            "suggested_candidate_strategy": part_analysis["suggested_candidate_strategy"],
            "history": part_analysis["history"],
            "signals": part_analysis["triage_components"],
            "exploration_signals": part_analysis["exploration_components"],
            "deterministic_reason": part_analysis["triage_reason"],
            "memory_context": part_analysis["memory_context"],
        }
        for part_analysis in _selected_part_analyses_for_llm(deterministic_state)
    ]
    filtering_summary = {
        "excluded_count": deterministic_state["output"]["excluded_count"],
        "low_priority_count": deterministic_state["output"]["low_priority_count"],
        "exploit_pool_count": deterministic_state["output"]["exploit_pool_count"],
        "explore_pool_count": deterministic_state["output"]["explore_pool_count"],
    }

    return {
        "task": (
            "Review the deterministic triage result and optionally refine which parts should be researched. "
            "You may use only the provided tools. Do not call market lookup. Do not save opportunities. "
            "Return ONLY a final JSON object with keys: triage_decision, priority_score_adjustment, "
            "candidate_parts, extra_parts_to_consider, uncertainty_notes. "
            "Preserve a mix of exploit and explore candidates when possible. "
            "candidate_parts should use vehicle_part_id when possible and include a short reason."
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
        "filtering_summary": filtering_summary,
        "deterministic_output": deterministic_state["output"],
        "selected_exploit_candidates": deterministic_state["output"]["selected_exploit_candidates"],
        "selected_explore_candidates": deterministic_state["output"]["selected_explore_candidates"],
        "prefiltered_parts": selected_candidates,
        "rules": {
            "candidate_part_limit": SCORING_WEIGHTS["thresholds"]["candidate_part_limit"],
            "market_research_part_limit": SCORING_WEIGHTS["thresholds"]["market_research_part_limit"],
            "exploit_candidate_limit": SCORING_WEIGHTS["thresholds"]["exploit_candidate_limit"],
            "explore_candidate_limit": SCORING_WEIGHTS["thresholds"]["explore_candidate_limit"],
            "allowed_tools": [
                "get_known_part_history",
                "get_vehicle_parts",
                "get_previous_experiences",
                "get_failure_memory",
                "get_depletion_signals",
            ],
            "forbidden_tools": ["market lookup", "save opportunity"],
        },
    }


# Coerce LLM triage output into the expected bounded schema.
def _validate_llm_triage_result(llm_result) -> dict | None:
    if not isinstance(llm_result, dict):
        return None
    triage_decision = llm_result.get("triage_decision")
    if triage_decision not in {"discard", "research", None}:
        return None
    priority_score_adjustment = llm_result.get("priority_score_adjustment", 0.0)
    try:
        priority_score_adjustment = float(priority_score_adjustment)
    except (TypeError, ValueError):
        return None
    candidate_parts = llm_result.get("candidate_parts", [])
    extra_parts_to_consider = llm_result.get("extra_parts_to_consider", [])
    uncertainty_notes = llm_result.get("uncertainty_notes", [])
    if not isinstance(candidate_parts, list) or not isinstance(extra_parts_to_consider, list):
        return None
    if not isinstance(uncertainty_notes, list):
        return None
    return {
        "triage_decision": triage_decision,
        "priority_score_adjustment": priority_score_adjustment,
        "candidate_parts": candidate_parts,
        "extra_parts_to_consider": extra_parts_to_consider,
        "uncertainty_notes": [str(note) for note in uncertainty_notes if str(note).strip()],
    }


# Merge validated LLM suggestions without discarding deterministic traces.
def _merge_llm_triage_output(deterministic_state: dict, llm_triage_result: dict) -> dict:
    deterministic_output = deterministic_state["output"]
    part_analysis_by_id = {
        part_analysis["vehicle_part_id"]: part_analysis
        for part_analysis in deterministic_state["part_analyses"]
    }
    part_analysis_by_name = {
        part_analysis["part_name"].strip().lower(): part_analysis
        for part_analysis in deterministic_state["part_analyses"]
    }

    merged_candidate_parts = {
        candidate_part["vehicle_part_id"]: dict(candidate_part)
        for candidate_part in deterministic_output["candidate_parts"]
    }
    llm_candidate_bonus = SCORING_WEIGHTS["thresholds"]["llm_candidate_boost"]
    llm_extra_candidate_bonus = SCORING_WEIGHTS["thresholds"]["llm_extra_candidate_boost"]

    for llm_candidate in llm_triage_result["candidate_parts"]:
        resolved_part_analysis = _resolve_llm_part_candidate(llm_candidate, part_analysis_by_id, part_analysis_by_name)
        if resolved_part_analysis is None:
            continue
        merged_candidate_parts[resolved_part_analysis["vehicle_part_id"]] = _merge_candidate_part(
            existing_candidate=merged_candidate_parts.get(resolved_part_analysis["vehicle_part_id"]),
            part_analysis=resolved_part_analysis,
            llm_reason=_extract_llm_reason(llm_candidate),
            score_bonus=llm_candidate_bonus,
        )

    for extra_part in llm_triage_result["extra_parts_to_consider"]:
        resolved_part_analysis = _resolve_llm_part_candidate(extra_part, part_analysis_by_id, part_analysis_by_name)
        if resolved_part_analysis is None:
            continue
        merged_candidate_parts[resolved_part_analysis["vehicle_part_id"]] = _merge_candidate_part(
            existing_candidate=merged_candidate_parts.get(resolved_part_analysis["vehicle_part_id"]),
            part_analysis=resolved_part_analysis,
            llm_reason=_extract_llm_reason(extra_part) or "LLM flagged this part as worth a second look.",
            score_bonus=llm_extra_candidate_bonus,
        )

    merged_candidate_list = list(merged_candidate_parts.values())
    exploit_candidates, explore_candidates = _group_candidate_parts_by_strategy(merged_candidate_list)
    merged_candidate_list = _select_mixed_candidate_parts(exploit_candidates, explore_candidates)
    exploit_selected, explore_selected = _group_candidate_parts_by_strategy(merged_candidate_list)

    priority_adjustment_limit = SCORING_WEIGHTS["thresholds"]["llm_priority_adjustment_limit"]
    adjusted_priority_score = max(
        0.0,
        min(
            1.0,
            deterministic_output["priority_score"]
            + max(
                min(llm_triage_result["priority_score_adjustment"], priority_adjustment_limit),
                -priority_adjustment_limit,
            ),
        ),
    )

    final_triage_decision = deterministic_output["triage_decision"]
    if llm_triage_result["triage_decision"] in {"discard", "research"}:
        final_triage_decision = llm_triage_result["triage_decision"]

    if not merged_candidate_list:
        final_triage_decision = "discard"

    reasons = list(deterministic_output["reasons"])
    reasons.append("LLM reasoning pass applied on top of deterministic triage.")
    if llm_triage_result["uncertainty_notes"]:
        reasons.extend(
            [f"LLM uncertainty: {uncertainty_note}" for uncertainty_note in llm_triage_result["uncertainty_notes"]]
        )

    return {
        "vehicle_id": deterministic_output["vehicle_id"],
        "triage_decision": final_triage_decision,
        "priority_score": round(adjusted_priority_score, 4),
        "reasons": reasons,
        "excluded_count": deterministic_output["excluded_count"],
        "low_priority_count": deterministic_output["low_priority_count"],
        "exploit_pool_count": deterministic_output["exploit_pool_count"],
        "explore_pool_count": deterministic_output["explore_pool_count"],
        "candidate_parts": merged_candidate_list if final_triage_decision == "research" else [],
        "exploit_candidate_parts": exploit_selected if final_triage_decision == "research" else [],
        "explore_candidate_parts": explore_selected if final_triage_decision == "research" else [],
        "selected_exploit_candidates": exploit_selected if final_triage_decision == "research" else [],
        "selected_explore_candidates": explore_selected if final_triage_decision == "research" else [],
        "discovery_candidate_parts": deterministic_output.get("discovery_candidate_parts", []),
    }


def _resolve_llm_part_candidate(llm_candidate, part_analysis_by_id: dict, part_analysis_by_name: dict) -> dict | None:
    if isinstance(llm_candidate, dict):
        vehicle_part_id = llm_candidate.get("vehicle_part_id")
        if isinstance(vehicle_part_id, int):
            return part_analysis_by_id.get(vehicle_part_id)
        part_name = llm_candidate.get("part_name")
        if part_name is not None:
            return part_analysis_by_name.get(str(part_name).strip().lower())
        return None
    if isinstance(llm_candidate, str):
        return part_analysis_by_name.get(llm_candidate.strip().lower())
    return None


def _extract_llm_reason(llm_candidate) -> str | None:
    if isinstance(llm_candidate, dict):
        reason = llm_candidate.get("reason")
        if reason is not None and str(reason).strip():
            return str(reason).strip()
    return None


# Apply one LLM candidate override to a deterministic candidate part.
def _merge_candidate_part(
    existing_candidate: dict | None,
    part_analysis: dict,
    llm_reason: str | None,
    score_bonus: float,
) -> dict:
    base_reason = part_analysis["triage_reason"]
    merged_reason = base_reason
    if llm_reason:
        merged_reason = f"{base_reason}; llm_reason={llm_reason}"

    candidate_strategy = part_analysis["suggested_candidate_strategy"]
    candidate_score = min(
        1.0,
        build_lane_candidate_score(
            triage_score=part_analysis["triage_score"],
            exploration_score=part_analysis["exploration_score"],
            candidate_strategy=candidate_strategy,
        ) + score_bonus,
    )
    if existing_candidate is not None:
        candidate_score = max(candidate_score, existing_candidate["candidate_score"])
        if llm_reason and "llm_reason=" not in existing_candidate["reason"]:
            merged_reason = f"{existing_candidate['reason']}; llm_reason={llm_reason}"
        else:
            merged_reason = existing_candidate["reason"]
        candidate_strategy = existing_candidate.get("candidate_strategy", candidate_strategy)

    triage_trace_json = {
        "candidate_strategy": candidate_strategy,
        "opportunity_lane": candidate_strategy,
        "candidate_score": round(candidate_score, 4),
        "candidate_source": part_analysis["triage_source"],
        "candidate_reason": merged_reason,
        "triage_components": part_analysis.get("triage_components", {}),
        "exploration_components": part_analysis.get("exploration_components", {}),
        "memory_context_json": part_analysis.get("memory_context"),
    }

    return {
        "vehicle_part_id": part_analysis["vehicle_part_id"],
        "part_name": part_analysis["part_name"],
        "yard_price": part_analysis["yard_price"],
        "core_price": part_analysis["core_price"],
        "candidate_score": round(candidate_score, 4),
        "reason": merged_reason,
        "source": part_analysis["triage_source"],
        "candidate_strategy": candidate_strategy,
        "opportunity_lane": candidate_strategy,
        "memory_context": part_analysis.get("memory_context"),
        "triage_trace_json": triage_trace_json,
    }


def _tool_get_known_part_history(part_name: str, make: str, model: str) -> dict:
    return {
        "execution_success": True,
        "result": get_known_part_history(part_name=part_name, make=make, model=model),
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
