"""Free candidate ideas for a vehicle - no sold-comps, no LLM, no DB writes.

These are cheap heuristic suggestions (relevance map + triage buckets + discovery)
shown so the operator can decide which single part is worth spending one search on.
"""
from __future__ import annotations

from agent.opportunities.discovery import build_discovery_candidates
from agent.opportunities.scoring import (
    classify_triage_filter_bucket,
    score_triage_explore_prefilter,
    score_triage_prefilter,
)
from processing.part_catalog import (
    RELEVANCE_HIGH,
    RELEVANCE_JACKPOT,
    RELEVANCE_MEDIUM,
    infer_default_relevance,
)


# Return exploit/explore/discovery candidate ideas (free, heuristic).
def build_candidate_ideas(
    vehicle_summary: dict,
    *,
    exclude_vehicle_part_ids: set | None = None,
    max_per_type: int = 8,
) -> list[dict]:
    exclude = exclude_vehicle_part_ids or set()
    parts = vehicle_summary.get("parts", [])

    discovery_candidates = build_discovery_candidates(vehicle_summary)
    discovery_ids = {c["vehicle_part_id"] for c in discovery_candidates}

    exploit: list[dict] = []
    explore: list[dict] = []
    for part in parts:
        vehicle_part_id = part.get("vehicle_part_id")
        if vehicle_part_id in exclude or vehicle_part_id in discovery_ids:
            continue
        bucket = classify_triage_filter_bucket(part, vehicle_summary)["bucket"]
        if bucket not in {"exploit", "explore"}:
            continue
        relevance = infer_default_relevance(part.get("part_name"))
        idea = {
            "vehicle_part_id": vehicle_part_id,
            "part_name": part.get("part_name"),
            "candidate_type": bucket,
            "yard_price": part.get("yard_price"),
            "default_relevance": relevance,
            "discovery_priority": None,
            "discovery_tier": None,
            "discovery_tags": [],
        }
        if bucket == "exploit":
            idea["_sort"] = score_triage_prefilter(part)
            idea["why_inspect"] = (
                f"Known/high-value catalog part (relevance={relevance}). "
                "Worth one market search to confirm resale."
            )
            exploit.append(idea)
        else:
            idea["_sort"] = score_triage_explore_prefilter(part, vehicle_summary)
            idea["why_inspect"] = (
                f"Uncertain/novel candidate (relevance={relevance}). "
                "Compact or option-specific - check the market with one search."
            )
            explore.append(idea)

    exploit.sort(key=lambda idea: idea["_sort"], reverse=True)
    explore.sort(key=lambda idea: idea["_sort"], reverse=True)

    discovery_ideas: list[dict] = []
    for candidate in discovery_candidates:
        if candidate["vehicle_part_id"] in exclude:
            continue
        discovery_ideas.append(
            {
                "vehicle_part_id": candidate["vehicle_part_id"],
                "part_name": candidate["part_name"],
                "candidate_type": "discovery",
                "yard_price": candidate.get("yard_price"),
                "default_relevance": candidate.get("base_relevance"),
                "discovery_priority": candidate.get("discovery_priority"),
                "discovery_tier": candidate.get("discovery_tier"),
                "discovery_tags": candidate.get("discovery_tags", []),
                "why_inspect": candidate.get("discovery_reason"),
            }
        )

    ideas = exploit[:max_per_type] + explore[:max_per_type] + discovery_ideas[:max_per_type]
    for idea in ideas:
        idea.pop("_sort", None)
    return ideas


def is_high_relevance(relevance: str | None) -> bool:
    return relevance in {RELEVANCE_JACKPOT, RELEVANCE_HIGH, RELEVANCE_MEDIUM}
