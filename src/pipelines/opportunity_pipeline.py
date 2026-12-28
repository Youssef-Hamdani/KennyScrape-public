"""Opportunity pipeline that connects triage, market research, and persistence."""

from agent.opportunities.discovery import discovery_data_to_collect, discovery_what_to_verify
from agent.workflows.market import MarketAgent
from agent.opportunities.memory_context import build_memory_context
from agent.opportunities.scoring import SCORING_WEIGHTS, build_opportunity_reason, score_market_opportunity
from agent.tools.tools import (
    DEFAULT_DB_PATH,
    DEFAULT_SCHEMA_PATH,
    get_known_part_history,
    get_vehicle_parts,
    save_opportunity,
)
from agent.workflows.triage import TriageAgent
from db.connection import get_connection, initialize_database


# Choose the newest vehicle with parts for quick local pipeline runs.
def pick_recent_vehicle() -> dict:
    conn = get_connection(DEFAULT_DB_PATH)
    try:
        initialize_database(conn, DEFAULT_SCHEMA_PATH)
        recent_vehicle_row = conn.execute(
            """
            SELECT
                v.id AS vehicle_id,
                v.year,
                v.make,
                v.model,
                v.trim,
                b.name AS branch
            FROM vehicles v
            JOIN vehicle_parts vp ON vp.vehicle_id = v.id
            LEFT JOIN branches b ON b.id = v.branch_id
            GROUP BY v.id
            ORDER BY (v.date_added IS NULL), v.date_added DESC, v.id DESC
            LIMIT 1
            """
        ).fetchone()
    finally:
        conn.close()

    if recent_vehicle_row is None:
        raise RuntimeError("No recent vehicle with parts is available in the local database.")

    return dict(recent_vehicle_row)


class OpportunityPipeline:
    """Run triage and market agents, then save useful opportunity rows."""

    def __init__(self, triage_agent: TriageAgent | None = None, market_agent: MarketAgent | None = None):
        self.triage_agent = triage_agent or TriageAgent()
        self.market_agent = market_agent or MarketAgent()

    # Evaluate a vehicle and return saved, blocked, and discovery outcomes.
    def Run(self, vehicle_id: int) -> dict:
        triage_output = self.triage_agent.Run(vehicle_id)
        vehicle_summary = get_vehicle_parts(vehicle_id)

        if triage_output["triage_decision"] != "research":
            # Cold-start: even when the vehicle is not worth a market run, still
            # surface discovery targets to inspect/collect data on. No sold-comps.
            discovery_results = self._save_discovery_opportunities(
                vehicle_summary, triage_output, already_saved_part_ids=set()
            )
            return {
                "vehicle": vehicle_summary,
                "triage_output": triage_output,
                "saved_results": [],
                "blocked_results": [],
                "top_exploit_opportunities": [],
                "top_explore_experiments": [],
                "top_results": [],
                "discovery_results": discovery_results,
                "top_discovery_targets": discovery_results[
                    : SCORING_WEIGHTS["thresholds"]["top_results_limit"]
                ],
            }

        market_output = self.market_agent.Run(triage_output)
        part_map = {
            part["vehicle_part_id"]: part
            for part in vehicle_summary["parts"]
        }

        saved_results: list[dict] = []
        blocked_results: list[dict] = []
        for market_candidate in market_output["market_candidates"]:
            if not _should_save_market_candidate(market_candidate["market_evidence_status"]):
                blocked_results.append(
                    {
                        "vehicle_part_id": market_candidate["vehicle_part_id"],
                        "part_name": market_candidate["part_name"],
                        "opportunity_lane": market_candidate.get("opportunity_lane", "exploit"),
                        "market_evidence_status": market_candidate["market_evidence_status"],
                        "market_summary": market_candidate["market_summary"],
                        "reason": market_candidate["block_reason"]
                        or "Opportunity was not saved because market evidence clearly contradicted the idea or the lookup failed.",
                    }
                )
                continue

            part = part_map[market_candidate["vehicle_part_id"]]
            memory_context = market_candidate.get("memory_context") or build_memory_context(
                vehicle_id=vehicle_summary["vehicle_id"],
                vehicle_part_id=part["vehicle_part_id"],
                part_name=part["part_name"],
            )
            history = get_known_part_history(
                part_name=part["part_name"],
                make=vehicle_summary["make"],
                model=vehicle_summary["model"],
            )
            opportunity_result = score_market_opportunity(
                part=part,
                history=history,
                market_summary=market_candidate["market_summary"],
                triage_score=market_candidate["candidate_score"],
                memory_context=memory_context,
            )
            reason = build_opportunity_reason(
                market_candidate["candidate_reason"],
                market_candidate["market_summary"],
                opportunity_result,
                memory_context=memory_context,
            )
            triage_trace_json = market_candidate.get("triage_trace_json") or {
                "candidate_strategy": market_candidate.get("candidate_strategy", "exploit"),
                "opportunity_lane": market_candidate.get("opportunity_lane", "exploit"),
                "candidate_score": market_candidate["candidate_score"],
                "candidate_source": market_candidate["candidate_source"],
                "candidate_reason": market_candidate["candidate_reason"],
                "memory_context_json": memory_context,
            }
            market_trace_json = {
                "evidence_status": market_candidate["market_evidence_status"],
                "block_reason": market_candidate["block_reason"],
                "sample_title_match_score": market_candidate["market_summary"].get("sample_title_match_score"),
                "accepted_title_match_score": market_candidate["market_summary"].get("accepted_title_match_score"),
                "incompatible_title_count": market_candidate["market_summary"].get("incompatible_title_count"),
                "incompatible_title_ratio": market_candidate["market_summary"].get("incompatible_title_ratio"),
                "generic_query_risk": market_candidate["market_summary"].get("generic_query_risk"),
                "confidence_penalty": market_candidate["market_summary"].get("confidence_penalty"),
                "sold_timestamps": market_candidate["market_summary"].get("sold_timestamps", []),
                "average_gap_days": market_candidate["market_summary"].get("average_gap_days"),
                "median_gap_days": market_candidate["market_summary"].get("median_gap_days"),
                "gap_variance": market_candidate["market_summary"].get("gap_variance"),
                "sales_last_30d": market_candidate["market_summary"].get("sales_last_30d"),
                "sales_last_90d": market_candidate["market_summary"].get("sales_last_90d"),
                "sales_last_180d": market_candidate["market_summary"].get("sales_last_180d"),
                "recency_weighted_sales": market_candidate["market_summary"].get("recency_weighted_sales"),
                "market_liquidity_signal": market_candidate["market_summary"].get("market_liquidity_signal"),
                "liquidity_notes": market_candidate["market_summary"].get("liquidity_notes", []),
                "ambiguity_flags": market_candidate["market_summary"].get("ambiguity_flags", []),
                "accepted_titles_sample": market_candidate["market_summary"].get("accepted_titles_sample", []),
                "rejected_titles_sample": market_candidate["market_summary"].get("rejected_titles_sample", []),
                "selected_sold_comps": market_candidate["market_summary"].get("selected_sold_comps", []),
            }
            scoring_trace_json = {
                "opportunity_score_components": opportunity_result.get("components", {}),
                "final_score": opportunity_result["score"],
                "confidence": opportunity_result["confidence"],
                "urgency_score": opportunity_result["urgency_score"],
                "estimated_resale": opportunity_result["estimated_resale"],
                "estimated_net_profit": opportunity_result["estimated_net_profit"],
                "memory_context_json": memory_context,
                "market_memory_contradiction": opportunity_result.get("market_memory_contradiction", {}),
                # Normal triage candidates (BOTH exploit and explore lanes) are
                # market-researched. Only discovery targets bypass sold-comps.
                "is_discovery": False,
                "originated_as_discovery": False,
                "market_researched": True,
                "market_research_reason": "triage_candidate",
                "candidate_source": market_candidate.get("candidate_source"),
                "opportunity_lane": market_candidate.get("opportunity_lane", "exploit"),
            }
            saved_opportunity = save_opportunity(
                {
                    "vehicle_id": vehicle_summary["vehicle_id"],
                    "vehicle_part_id": part["vehicle_part_id"],
                    "part_name": part["part_name"],
                    "score": opportunity_result["score"],
                    "reason": reason,
                    "triage_trace_json": triage_trace_json,
                    "market_trace_json": market_trace_json,
                    "scoring_trace_json": scoring_trace_json,
                    "opportunity_lane": market_candidate.get("opportunity_lane", "exploit"),
                    "opportunity_type": _build_opportunity_type(market_candidate["market_evidence_status"]),
                    "evidence_status": market_candidate["market_evidence_status"],
                    "what_to_verify_in_yard": market_candidate["market_summary"].get("what_to_verify_in_yard", []),
                    "data_to_collect": market_candidate["market_summary"].get("data_to_collect", []),
                    "market_summary_json": market_candidate["market_summary"],
                    "estimated_net_profit": opportunity_result["estimated_net_profit"],
                    "confidence": opportunity_result["confidence"],
                    "urgency_score": opportunity_result["urgency_score"],
                    "source": "ai",
                    "status": "candidate",
                }
            )
            saved_results.append(
                {
                    "saved_opportunity": saved_opportunity,
                    "market_summary": market_candidate["market_summary"],
                    "opportunity_lane": market_candidate.get("opportunity_lane", "exploit"),
                    "market_evidence_status": market_candidate["market_evidence_status"],
                    "opportunity_type": _build_opportunity_type(market_candidate["market_evidence_status"]),
                    "triage_source": market_candidate["candidate_source"],
                    "triage_score": market_candidate["candidate_score"],
                    "memory_context": memory_context,
                    "triage_trace_json": triage_trace_json,
                    "market_trace_json": market_trace_json,
                    "scoring_trace_json": scoring_trace_json,
                    "estimated_net_profit": opportunity_result["estimated_net_profit"],
                    "confidence": opportunity_result["confidence"],
                    "urgency_score": opportunity_result["urgency_score"],
                }
            )

        saved_results.sort(
            key=lambda result: (
                result["saved_opportunity"]["score"] or 0.0,
                result["estimated_net_profit"],
            ),
            reverse=True,
        )
        top_results_limit = SCORING_WEIGHTS["thresholds"]["top_results_limit"]
        top_exploit_opportunities = [
            result
            for result in saved_results
            if result["opportunity_lane"] == "exploit"
        ][:top_results_limit]
        top_explore_experiments = [
            result
            for result in saved_results
            if result["opportunity_lane"] == "explore"
        ][:top_results_limit]

        already_saved_part_ids = {
            result["saved_opportunity"]["vehicle_part_id"] for result in saved_results
        }
        discovery_results = self._save_discovery_opportunities(
            vehicle_summary, triage_output, already_saved_part_ids
        )

        return {
            "vehicle": vehicle_summary,
            "triage_output": triage_output,
            "saved_results": saved_results,
            "blocked_results": blocked_results,
            "top_exploit_opportunities": top_exploit_opportunities,
            "top_explore_experiments": top_explore_experiments,
            "top_results": saved_results[:top_results_limit],
            "discovery_results": discovery_results,
            "top_discovery_targets": discovery_results[:top_results_limit],
        }

    # Save discovery candidates as no-market explore/data-collection opportunities.
    #
    # Issues zero sold-comps searches. Discovery raises inspect-urgency, not buy
    # score: buy score and confidence stay low until market/field data confirms it.
    def _save_discovery_opportunities(
        self,
        vehicle_summary: dict,
        triage_output: dict,
        already_saved_part_ids: set,
    ) -> list[dict]:
        discovery_candidate_parts = triage_output.get("discovery_candidate_parts", []) or []
        discovery_results: list[dict] = []
        for candidate in discovery_candidate_parts:
            vehicle_part_id = candidate.get("vehicle_part_id")
            if vehicle_part_id is None or vehicle_part_id in already_saved_part_ids:
                continue

            memory_context = build_memory_context(
                vehicle_id=vehicle_summary["vehicle_id"],
                vehicle_part_id=vehicle_part_id,
                part_name=candidate["part_name"],
            )
            discovery_priority = float(candidate.get("discovery_priority", 0.0) or 0.0)
            # Buy score stays low and capped; urgency is the inspect signal.
            buy_score = round(min(0.30, discovery_priority * 0.30), 4)
            urgency_score = round(min(1.0, discovery_priority), 4)
            confidence = round(0.15 * discovery_priority, 4)

            discovery_reason = candidate.get("discovery_reason", "")
            reason = (
                f"DISCOVERY TARGET - inspect, don't buy yet. {discovery_reason}; "
                f"discovery_priority={discovery_priority:.2f}; "
                f"market unknown (no sold-comp lookup performed); "
                f"field data will improve future scoring."
            )

            market_summary = _empty_discovery_market_summary()
            scoring_trace_json = {
                "is_discovery": True,
                "originated_as_discovery": True,
                # Discovery targets bypass automatic sold-comps; they are only
                # researched via the explicit "Research market" button.
                "market_researched": False,
                "market_research_reason": "skipped_discovery_target",
                "candidate_source": "discovery",
                "opportunity_lane": "explore",
                "discovery_priority": discovery_priority,
                "discovery_tier": candidate.get("discovery_tier"),
                "discovery_reason": discovery_reason,
                "discovery_tags": candidate.get("discovery_tags", []),
                "discovery_primary_category": candidate.get("primary_category"),
                "final_score": buy_score,
                "confidence": confidence,
                "urgency_score": urgency_score,
                "estimated_resale": None,
                "estimated_net_profit": None,
                "memory_context_json": memory_context,
                "market_memory_contradiction": {},
            }
            triage_trace_json = {
                "candidate_strategy": "explore",
                "opportunity_lane": "explore",
                "candidate_score": discovery_priority,
                "candidate_source": "discovery",
                "candidate_reason": reason,
                "is_discovery": True,
                "originated_as_discovery": True,
                "discovery_priority": discovery_priority,
                "discovery_tier": candidate.get("discovery_tier"),
                "discovery_tags": candidate.get("discovery_tags", []),
                "memory_context_json": memory_context,
            }

            saved_opportunity = save_opportunity(
                {
                    "vehicle_id": vehicle_summary["vehicle_id"],
                    "vehicle_part_id": vehicle_part_id,
                    "part_name": candidate["part_name"],
                    "score": buy_score,
                    "reason": reason,
                    "triage_trace_json": triage_trace_json,
                    "market_trace_json": {"evidence_status": "no_data_but_plausible", "source": "discovery"},
                    "scoring_trace_json": scoring_trace_json,
                    "opportunity_lane": "explore",
                    "opportunity_type": "discovery",
                    "evidence_status": "no_data_but_plausible",
                    "what_to_verify_in_yard": discovery_what_to_verify(),
                    "data_to_collect": discovery_data_to_collect(),
                    "market_summary_json": market_summary,
                    "estimated_net_profit": None,
                    "confidence": confidence,
                    "urgency_score": urgency_score,
                    "source": "inferred",
                    "data_origin": "pipeline",
                    "status": "candidate",
                }
            )
            discovery_results.append(
                {
                    "saved_opportunity": saved_opportunity,
                    "discovery_priority": discovery_priority,
                    "discovery_tier": candidate.get("discovery_tier"),
                    "discovery_tags": candidate.get("discovery_tags", []),
                    "opportunity_lane": "explore",
                    "opportunity_type": "discovery",
                    "memory_context": memory_context,
                }
            )

        discovery_results.sort(key=lambda result: result["discovery_priority"], reverse=True)
        return discovery_results


# A zero-data market summary for discovery targets (no sold-comp lookup).
def _empty_discovery_market_summary() -> dict:
    return {
        "source": "discovery",
        "query": None,
        "sold_count": 0,
        "median_sold_price": 0.0,
        "average_sold_price": 0.0,
        "min_sold_price": 0.0,
        "max_sold_price": 0.0,
        "market_liquidity_signal": 0.0,
        "confidence_penalty": 0.0,
        "evidence_status": "no_data_but_plausible",
        "liquidity_notes": [],
        "sample_titles": [],
        "selected_sold_comps": [],
        "what_to_verify_in_yard": discovery_what_to_verify(),
        "data_to_collect": discovery_data_to_collect(),
    }


# Return whether a candidate has enough market support to persist.
def _should_save_market_candidate(market_evidence_status: str) -> bool:
    return market_evidence_status in {
        "confirmed",
        "promising_experiment",
        "weak_experiment",
        "no_data_but_plausible",
    }


# Label the saved row as a confirmed or experimental opportunity.
def _build_opportunity_type(market_evidence_status: str) -> str:
    if market_evidence_status == "confirmed":
        return "validated"
    return "experiment"
