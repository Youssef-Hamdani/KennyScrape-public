"""Smoke tests for agent tool wrappers against the local SQLite database."""

from pathlib import Path
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.opportunities.mvp_slice import pick_recent_vehicle, save_ranked_opportunities  # noqa: E402
from agent.tools.tools import save_opportunity  # noqa: E402


def Main() -> None:
    recent_vehicle = pick_recent_vehicle()
    saved_result = save_ranked_opportunities(recent_vehicle["vehicle_id"])
    vehicle_summary = saved_result["vehicle"]

    print(
        f"Vehicle {vehicle_summary['vehicle_id']}: "
        f"{vehicle_summary['year']} {vehicle_summary['make']} {vehicle_summary['model']} "
        f"at {vehicle_summary['branch']}"
    )
    print(
        f"Triage decision={saved_result['triage_output']['triage_decision']} | "
        f"priority_score={saved_result['triage_output']['priority_score']:.4f}"
    )
    print(f"Saved {len(saved_result['saved_results'])} ranked opportunities (validated + experiments).")
    print(f"Blocked {len(saved_result['blocked_results'])} candidates due to clear contradiction or lookup failure.")
    print("Top exploit opportunities:")
    for index, result in enumerate(saved_result["top_exploit_opportunities"], start=1):
        saved_opportunity = result["saved_opportunity"]
        print(
            f"{index}. "
            f"part={saved_opportunity['part_name']} | "
            f"lane={saved_opportunity['opportunity_lane']} | "
            f"type={saved_opportunity['opportunity_type']} | "
            f"evidence={saved_opportunity['evidence_status']} | "
            f"score={saved_opportunity['score']:.4f}"
        )

    print("Top explore experiments:")
    for index, result in enumerate(saved_result["top_explore_experiments"], start=1):
        saved_opportunity = result["saved_opportunity"]
        print(
            f"{index}. "
            f"part={saved_opportunity['part_name']} | "
            f"lane={saved_opportunity['opportunity_lane']} | "
            f"type={saved_opportunity['opportunity_type']} | "
            f"evidence={saved_opportunity['evidence_status']} | "
            f"score={saved_opportunity['score']:.4f}"
        )

    print("Combined top results:")

    for index, result in enumerate(saved_result["top_results"], start=1):
        saved_opportunity = result["saved_opportunity"]
        market_summary = result["market_summary"]
        print(
            f"{index}. "
            f"opportunity_id={saved_opportunity['id']} | "
            f"part={saved_opportunity['part_name']} | "
            f"score={saved_opportunity['score']:.4f} | "
            f"lane={saved_opportunity['opportunity_lane']} | "
            f"type={saved_opportunity['opportunity_type']} | "
            f"evidence={saved_opportunity['evidence_status']} | "
            f"estimated_net_profit={result['estimated_net_profit']:.2f} | "
            f"sold_count={market_summary['sold_count']} | "
            f"source={market_summary['source']}"
        )
        scoring_trace = json.loads(saved_opportunity["scoring_trace_json"])
        memory_context = scoring_trace.get("memory_context_json", {})
        contradiction = scoring_trace.get("market_memory_contradiction", {})
        print(
            f"   memory_risk={memory_context.get('memory_risk_level', 'unknown')} | "
            f"risk_signals={memory_context.get('risk_signals', {})} | "
            f"memory_notes={memory_context.get('memory_notes', [])}"
        )
        print(
            f"   contradiction_type={contradiction.get('contradiction_type', 'none')} | "
            f"severity={contradiction.get('severity', 1)} | "
            f"notes={contradiction.get('notes', [])}"
        )

    if not saved_result["top_results"] and saved_result["triage_output"]["candidate_parts"]:
        fallback_candidate = saved_result["triage_output"]["candidate_parts"][0]
        fallback_memory_context = fallback_candidate.get("memory_context", {})
        fallback_saved = save_opportunity(
            {
                "vehicle_id": vehicle_summary["vehicle_id"],
                "vehicle_part_id": fallback_candidate["vehicle_part_id"],
                "part_name": fallback_candidate["part_name"],
                "score": fallback_candidate["candidate_score"],
                "reason": (
                    "Pipeline test fallback save to verify memory trace persistence; "
                    f"memory_note={fallback_memory_context.get('memory_notes', ['No previous field memory found.'])[0]}"
                ),
                "scoring_trace_json": {
                    "opportunity_score_components": {
                        "triage_score": fallback_candidate["candidate_score"],
                        "memory_risk_level": fallback_memory_context.get("memory_risk_level", "unknown"),
                    },
                    "final_score": fallback_candidate["candidate_score"],
                    "confidence": 0.0,
                    "urgency_score": 0.0,
                    "estimated_resale": 0.0,
                    "estimated_net_profit": 0.0,
                    "memory_context_json": fallback_memory_context,
                },
                "triage_trace_json": fallback_candidate.get("triage_trace_json"),
                "market_trace_json": {"evidence_status": "test_fallback"},
                "market_summary_json": {"source": "test_fallback", "sold_count": 0},
                "opportunity_lane": fallback_candidate.get("opportunity_lane", "explore"),
                "opportunity_type": "experiment",
                "evidence_status": "no_data_but_plausible",
                "source": "ai",
                "data_origin": "test",
                "status": "candidate",
            }
        )
        fallback_scoring_trace = json.loads(fallback_saved["scoring_trace_json"])
        print("Saved fallback opportunity to verify memory trace persistence:")
        print(
            f"opportunity_id={fallback_saved['id']} | "
            f"part={fallback_saved['part_name']} | "
            f"memory_risk={fallback_scoring_trace.get('memory_context_json', {}).get('memory_risk_level', 'unknown')}"
        )
        print(f"risk_signals={fallback_scoring_trace.get('memory_context_json', {}).get('risk_signals', {})}")
        print(f"contradiction={fallback_scoring_trace.get('market_memory_contradiction', {})}")
        print(f"memory_notes={fallback_scoring_trace.get('memory_context_json', {}).get('memory_notes', [])}")


if __name__ == "__main__":
    Main()
