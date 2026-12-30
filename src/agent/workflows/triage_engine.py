"""Deterministic triage scoring helpers."""

import json

from agent.opportunities.discovery import build_discovery_candidates
from agent.opportunities.memory_context import build_memory_context_for_candidate
from agent.opportunities.scoring import (
    SCORING_WEIGHTS,
    build_lane_candidate_score,
    build_triage_candidate_reason,
    build_vehicle_priority_reasons,
    classify_triage_filter_bucket,
    score_triage_candidate,
    score_triage_exploration,
    score_triage_explore_prefilter,
    score_triage_prefilter,
    score_vehicle_priority,
)
from agent.tools.tools import (
    DEFAULT_DB_PATH,
    DEFAULT_SCHEMA_PATH,
    get_known_part_history,
    get_vehicle_parts,
)
from db.connection import get_connection, initialize_database

def _build_deterministic_state(vehicle_id: int) -> dict:
    vehicle_summary = get_vehicle_parts(vehicle_id)
    cached_scores = _load_cached_part_scores(vehicle_id)
    platform_inheritance_scores = _load_platform_inheritance_scores(vehicle_summary)

    filtered_parts = _build_filtered_part_buckets(vehicle_summary["parts"], vehicle_summary)
    exploit_prefiltered_parts = sorted(
        filtered_parts["exploit_pool"],
        key=score_triage_prefilter,
        reverse=True,
    )[: SCORING_WEIGHTS["thresholds"]["prefilter_part_limit"]]
    explore_prefiltered_parts = sorted(
        filtered_parts["explore_pool"],
        key=lambda part: score_triage_explore_prefilter(part, vehicle_summary),
        reverse=True,
    )[: SCORING_WEIGHTS["thresholds"]["exploration_prefilter_limit"]]
    prefiltered_parts = _dedupe_prefilter_parts(exploit_prefiltered_parts + explore_prefiltered_parts)

    part_analyses: list[dict] = []
    exploit_candidates: list[dict] = []
    explore_candidates: list[dict] = []
    for part in prefiltered_parts:
        memory_context = build_memory_context_for_candidate(
            vehicle_summary,
            vehicle_part_id=part["vehicle_part_id"],
            part_name=part["part_name"],
        )
        history = get_known_part_history(
            part_name=part["part_name"],
            make=vehicle_summary["make"],
            model=vehicle_summary["model"],
        )
        normalized_part_name = part["part_name"].strip().lower()
        triage_result = score_triage_candidate(
            part=part,
            history=history,
            source_signals={
                "cache_signal": _normalize_saved_score(cached_scores.get(normalized_part_name, 0.0)),
                "platform_inheritance_signal": _normalize_saved_score(
                    platform_inheritance_scores.get(normalized_part_name, 0.0)
                ),
            },
        )
        exploration_result = score_triage_exploration(
            part=part,
            history=history,
            vehicle_summary=vehicle_summary,
        )
        suggested_candidate_strategy = _suggest_candidate_strategy(
            triage_result["score"],
            exploration_result["score"],
        )
        part_analysis = {
            "vehicle_part_id": part["vehicle_part_id"],
            "part_name": part["part_name"],
            "yard_price": part["yard_price"],
            "core_price": part["core_price"],
            "history": history,
            "triage_score": triage_result["score"],
            "triage_source": triage_result["source"],
            "triage_components": triage_result["components"],
            "exploration_score": exploration_result["score"],
            "exploration_components": exploration_result["components"],
            "suggested_candidate_strategy": suggested_candidate_strategy,
            "memory_context": memory_context,
        }
        part_analysis["triage_reason"] = _append_memory_note_to_reason(
            build_triage_candidate_reason(
                part=part,
                history=history,
                triage_result=triage_result,
                exploration_result=exploration_result,
                candidate_strategy=suggested_candidate_strategy,
                candidate_score=build_lane_candidate_score(
                    triage_score=triage_result["score"],
                    exploration_score=exploration_result["score"],
                    candidate_strategy=suggested_candidate_strategy,
                ),
            ),
            memory_context,
        )
        part_analyses.append(part_analysis)

        if triage_result["score"] >= SCORING_WEIGHTS["thresholds"]["min_candidate_score"]:
            exploit_candidates.append(
                _build_candidate_part(
                    part=part,
                    history=history,
                    triage_result=triage_result,
                    exploration_result=exploration_result,
                    candidate_strategy="exploit",
                    memory_context=memory_context,
                )
            )

        if exploration_result["score"] >= SCORING_WEIGHTS["thresholds"]["min_explore_candidate_score"]:
            explore_candidates.append(
                _build_candidate_part(
                    part=part,
                    history=history,
                    triage_result=triage_result,
                    exploration_result=exploration_result,
                    candidate_strategy="explore",
                    memory_context=memory_context,
                )
            )

    exploit_candidates = _dedupe_candidate_parts(exploit_candidates)
    exploit_candidates.sort(key=lambda candidate: candidate["candidate_score"], reverse=True)
    explore_candidates = _dedupe_candidate_parts(explore_candidates)
    explore_candidates.sort(key=lambda candidate: candidate["candidate_score"], reverse=True)

    candidate_parts = _select_mixed_candidate_parts(exploit_candidates, explore_candidates)
    exploit_selected, explore_selected = _group_candidate_parts_by_strategy(candidate_parts)
    # Discovery candidates are a separate, capped list of under-rated hidden/interior/
    # option parts to inspect. They are NOT added to candidate_parts, so they never
    # trigger market (sold-comps) searches; the pipeline saves them as no-market
    # explore/data-collection opportunities.
    discovery_candidate_parts = build_discovery_candidates(vehicle_summary)
    priority_result = score_vehicle_priority(candidate_parts)
    triage_decision = (
        "research"
        if candidate_parts and priority_result["priority_score"] >= SCORING_WEIGHTS["thresholds"]["vehicle_research_threshold"]
        else "discard"
    )
    reasons = build_vehicle_priority_reasons(
        vehicle_summary=vehicle_summary,
        candidate_parts=candidate_parts,
        priority_result=priority_result,
    )
    reasons.append(
        f"Kenny filter kept exploit_pool={filtered_parts['exploit_pool_count']} and explore_pool={filtered_parts['explore_pool_count']} "
        f"after excluding {filtered_parts['excluded_count']} hard-excluded and {filtered_parts['low_priority_count']} low-priority parts."
    )

    output = {
        "vehicle_id": vehicle_summary["vehicle_id"],
        "triage_decision": triage_decision,
        "priority_score": priority_result["priority_score"],
        "reasons": reasons,
        "excluded_count": filtered_parts["excluded_count"],
        "low_priority_count": filtered_parts["low_priority_count"],
        "exploit_pool_count": filtered_parts["exploit_pool_count"],
        "explore_pool_count": filtered_parts["explore_pool_count"],
        "candidate_parts": candidate_parts if triage_decision == "research" else [],
        "exploit_candidate_parts": exploit_selected if triage_decision == "research" else [],
        "explore_candidate_parts": explore_selected if triage_decision == "research" else [],
        "selected_exploit_candidates": exploit_selected if triage_decision == "research" else [],
        "selected_explore_candidates": explore_selected if triage_decision == "research" else [],
        # Discovery is independent of the buy/research decision (cold-start inspection).
        "discovery_candidate_parts": discovery_candidate_parts,
    }
    return {
        "vehicle_summary": vehicle_summary,
        "filtered_parts": filtered_parts,
        "part_analyses": part_analyses,
        "candidate_parts": candidate_parts,
        "priority_result": priority_result,
        "output": output,
    }


# Ask the LLM for triage adjustments, returning None on unusable output.

def _load_cached_part_scores(vehicle_id: int) -> dict[str, float]:
    conn = get_connection(DEFAULT_DB_PATH)
    try:
        initialize_database(conn, DEFAULT_SCHEMA_PATH)
        rows = conn.execute(
            """
            SELECT LOWER(part_name) AS normalized_part_name, MAX(COALESCE(score, 0)) AS best_score
            FROM opportunities
            WHERE vehicle_id = ?
            GROUP BY LOWER(part_name)
            """,
            (vehicle_id,),
        ).fetchall()
    finally:
        conn.close()

    return {
        row["normalized_part_name"]: float(row["best_score"] or 0.0)
        for row in rows
        if row["normalized_part_name"] is not None
    }


def _load_platform_inheritance_scores(vehicle_summary: dict) -> dict[str, float]:
    conn = get_connection(DEFAULT_DB_PATH)
    try:
        initialize_database(conn, DEFAULT_SCHEMA_PATH)
        rows = conn.execute(
            """
            SELECT LOWER(o.part_name) AS normalized_part_name, MAX(COALESCE(o.score, 0)) AS best_score
            FROM opportunities o
            JOIN vehicles v ON v.id = o.vehicle_id
            WHERE LOWER(v.make) = LOWER(?)
              AND LOWER(v.model) = LOWER(?)
              AND o.vehicle_id != ?
            GROUP BY LOWER(o.part_name)
            """,
            (
                vehicle_summary["make"],
                vehicle_summary["model"],
                vehicle_summary["vehicle_id"],
            ),
        ).fetchall()
    finally:
        conn.close()

    return {
        row["normalized_part_name"]: float(row["best_score"] or 0.0)
        for row in rows
        if row["normalized_part_name"] is not None
    }


def _normalize_saved_score(saved_score: float) -> float:
    threshold = SCORING_WEIGHTS["thresholds"]["vehicle_research_threshold"]
    if threshold <= 0:
        return 0.0
    return min(float(saved_score) / threshold, 1.0)


# Group parts by triage bucket so skipped items remain explainable.
def _build_filtered_part_buckets(parts: list[dict], vehicle_summary: dict) -> dict:
    hard_excluded_parts: list[dict] = []
    low_priority_parts: list[dict] = []
    exploit_pool: list[dict] = []
    explore_pool: list[dict] = []

    for part in parts:
        filter_result = classify_triage_filter_bucket(part, vehicle_summary)
        bucket = filter_result["bucket"]
        if bucket == "hard_excluded":
            hard_excluded_parts.append(part)
            continue
        if bucket == "low_priority":
            low_priority_parts.append(part)
            continue
        if bucket == "exploit":
            exploit_pool.append(part)
            continue
        if bucket == "explore":
            explore_pool.append(part)
            continue

    return {
        "hard_excluded_parts": hard_excluded_parts,
        "low_priority_parts": low_priority_parts,
        "exploit_pool": exploit_pool,
        "explore_pool": explore_pool,
        "excluded_count": len(hard_excluded_parts),
        "low_priority_count": len(low_priority_parts),
        "exploit_pool_count": len(exploit_pool),
        "explore_pool_count": len(explore_pool),
    }


# Pick the highest-signal deterministic analyses for the LLM context.
def _selected_part_analyses_for_llm(deterministic_state: dict) -> list[dict]:
    selected_vehicle_part_ids = {
        candidate_part["vehicle_part_id"]
        for candidate_part in deterministic_state["output"]["selected_exploit_candidates"]
    }
    selected_vehicle_part_ids.update(
        candidate_part["vehicle_part_id"]
        for candidate_part in deterministic_state["output"]["selected_explore_candidates"]
    )
    selected_part_analyses = [
        part_analysis
        for part_analysis in deterministic_state["part_analyses"]
        if part_analysis["vehicle_part_id"] in selected_vehicle_part_ids
    ]
    selected_part_analyses.sort(
        key=lambda part_analysis: max(part_analysis["triage_score"], part_analysis["exploration_score"]),
        reverse=True,
    )
    return selected_part_analyses


def _dedupe_candidate_parts(candidate_parts: list[dict]) -> list[dict]:
    best_candidates_by_part_name: dict[str, dict] = {}

    for candidate_part in candidate_parts:
        normalized_part_name = candidate_part["part_name"].strip().lower()
        existing_candidate = best_candidates_by_part_name.get(normalized_part_name)
        if (
            existing_candidate is None
            or candidate_part["candidate_score"] > existing_candidate["candidate_score"]
        ):
            best_candidates_by_part_name[normalized_part_name] = candidate_part

    return list(best_candidates_by_part_name.values())


def _dedupe_prefilter_parts(parts: list[dict]) -> list[dict]:
    unique_parts: dict[int, dict] = {}
    for part in parts:
        unique_parts[part["vehicle_part_id"]] = part
    return list(unique_parts.values())


# Create the candidate payload consumed by market research.
def _build_candidate_part(
    part: dict,
    history: dict,
    triage_result: dict,
    exploration_result: dict,
    candidate_strategy: str,
    memory_context: dict,
) -> dict:
    candidate_score = build_lane_candidate_score(
        triage_score=triage_result["score"],
        exploration_score=exploration_result["score"],
        candidate_strategy=candidate_strategy,
    )
    candidate_reason = _append_memory_note_to_reason(
        build_triage_candidate_reason(
            part=part,
            history=history,
            triage_result=triage_result,
            exploration_result=exploration_result,
            candidate_strategy=candidate_strategy,
            candidate_score=candidate_score,
        ),
        memory_context,
    )
    return {
        "vehicle_part_id": part["vehicle_part_id"],
        "part_name": part["part_name"],
        # The market step subtracts these. Without them every part looks free.
        "yard_price": part["yard_price"],
        "core_price": part["core_price"],
        "candidate_score": candidate_score,
        "reason": candidate_reason,
        "source": triage_result["source"],
        "candidate_strategy": candidate_strategy,
        "opportunity_lane": candidate_strategy,
        "memory_context": memory_context,
        "triage_trace_json": {
            "candidate_strategy": candidate_strategy,
            "opportunity_lane": candidate_strategy,
            "candidate_score": candidate_score,
            "candidate_source": triage_result["source"],
            "candidate_reason": candidate_reason,
            "triage_components": triage_result["components"],
            "exploration_components": exploration_result["components"],
            "memory_context_json": memory_context,
        },
    }


def _append_memory_note_to_reason(reason: str, memory_context: dict | None) -> str:
    if not memory_context:
        return reason
    memory_notes = memory_context.get("memory_notes", [])
    if not memory_notes:
        return reason
    return f"{reason}; memory_note={memory_notes[0]}"


def _select_mixed_candidate_parts(exploit_candidates: list[dict], explore_candidates: list[dict]) -> list[dict]:
    selected_candidates: list[dict] = []
    selected_vehicle_part_ids: set[int] = set()
    candidate_limit = SCORING_WEIGHTS["thresholds"]["market_research_part_limit"]
    exploit_limit = SCORING_WEIGHTS["thresholds"]["exploit_candidate_limit"]
    explore_limit = SCORING_WEIGHTS["thresholds"]["explore_candidate_limit"]

    exploit_count = 0
    for candidate in exploit_candidates:
        if exploit_count >= exploit_limit:
            break
        if candidate["vehicle_part_id"] in selected_vehicle_part_ids:
            continue
        selected_candidates.append(candidate)
        selected_vehicle_part_ids.add(candidate["vehicle_part_id"])
        exploit_count += 1

    explore_count = 0
    for candidate in explore_candidates:
        if explore_count >= explore_limit:
            break
        if candidate["vehicle_part_id"] in selected_vehicle_part_ids:
            continue
        selected_candidates.append(candidate)
        selected_vehicle_part_ids.add(candidate["vehicle_part_id"])
        explore_count += 1

    fallback_candidates = sorted(
        [
            candidate
            for candidate in [*exploit_candidates, *explore_candidates]
            if candidate["vehicle_part_id"] not in selected_vehicle_part_ids
        ],
        key=lambda candidate: candidate["candidate_score"],
        reverse=True,
    )
    for candidate in fallback_candidates:
        if len(selected_candidates) >= candidate_limit:
            break
        selected_candidates.append(candidate)
        selected_vehicle_part_ids.add(candidate["vehicle_part_id"])

    selected_candidates.sort(key=lambda candidate: candidate["candidate_score"], reverse=True)
    return selected_candidates[:candidate_limit]


def _group_candidate_parts_by_strategy(candidate_parts: list[dict]) -> tuple[list[dict], list[dict]]:
    exploit_candidates = [
        candidate_part
        for candidate_part in candidate_parts
        if candidate_part.get("candidate_strategy") == "exploit"
    ]
    explore_candidates = [
        candidate_part
        for candidate_part in candidate_parts
        if candidate_part.get("candidate_strategy") == "explore"
    ]
    exploit_candidates.sort(key=lambda candidate: candidate["candidate_score"], reverse=True)
    explore_candidates.sort(key=lambda candidate: candidate["candidate_score"], reverse=True)
    return exploit_candidates, explore_candidates


def _suggest_candidate_strategy(triage_score: float, exploration_score: float) -> str:
    if exploration_score > triage_score:
        return "explore"
    return "exploit"
