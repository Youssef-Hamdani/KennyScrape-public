"""Smoke test for deterministic market-agent output."""

from pathlib import Path
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.workflows.market import MarketAgent  # noqa: E402
from pipelines.opportunity_pipeline import pick_recent_vehicle  # noqa: E402
from agent.workflows.triage import TriageAgent  # noqa: E402


def Main() -> None:
    recent_vehicle = pick_recent_vehicle()
    triage_output = TriageAgent().Run(recent_vehicle["vehicle_id"])
    if triage_output["triage_decision"] != "research" or not triage_output["candidate_parts"]:
        raise RuntimeError("TriageAgent did not return any research candidates to test.")

    first_candidate = triage_output["candidate_parts"][0]
    market_output = MarketAgent().Run(
        {
            "vehicle_id": triage_output["vehicle_id"],
            "candidate_parts": [first_candidate],
        }
    )
    normalized_market_result = market_output["market_candidates"][0]

    print(
        f"Vehicle {triage_output['vehicle_id']} | "
        f"part={first_candidate['part_name']} | "
        f"candidate_score={first_candidate['candidate_score']:.4f} | "
        f"lane={first_candidate.get('candidate_strategy', 'exploit')}"
    )
    market_summary = normalized_market_result["market_summary"]
    print(
        f"market_evidence_status={normalized_market_result['market_evidence_status']} | "
        f"raw_sold_count={market_summary['raw_sold_count']} | "
        f"filtered_sold_count={market_summary['filtered_sold_count']} | "
        f"filtered_median={market_summary['median_sold_price']:.2f}"
    )
    print(
        f"accepted_title_count={market_summary.get('accepted_title_count', 0)} | "
        f"rejected_title_count={market_summary.get('rejected_title_count', 0)} | "
        f"incompatible_title_ratio={market_summary.get('incompatible_title_ratio', 0.0):.2f}"
    )
    print(
        f"sales_last_30d={market_summary.get('sales_last_30d', 0)} | "
        f"sales_last_90d={market_summary.get('sales_last_90d', 0)} | "
        f"sales_last_180d={market_summary.get('sales_last_180d', 0)} | "
        f"liquidity={market_summary.get('market_liquidity_signal', 0.0):.2f}"
    )
    print(
        f"average_gap_days={market_summary.get('average_gap_days', 0.0):.2f} | "
        f"median_gap_days={market_summary.get('median_gap_days', 0.0):.2f} | "
        f"gap_variance={market_summary.get('gap_variance', 0.0):.2f} | "
        f"recency_weighted_sales={market_summary.get('recency_weighted_sales', 0.0):.2f}"
    )
    print(f"estimated_net_after_friction={market_summary['estimated_net_after_friction']:.2f}")
    print(f"ambiguity_flags={market_summary['ambiguity_flags']}")
    print(f"liquidity_notes={market_summary.get('liquidity_notes', [])}")
    print(f"what_to_verify_in_yard={market_summary.get('what_to_verify_in_yard', [])}")
    print(f"data_to_collect={market_summary.get('data_to_collect', [])}")
    print(f"accepted_titles_sample={market_summary['accepted_titles_sample']}")
    print(f"rejected_titles_sample={market_summary['rejected_titles_sample']}")
    print(f"selected_sold_comps={market_summary.get('selected_sold_comps', [])}")
    print(json.dumps(normalized_market_result, indent=2))


if __name__ == "__main__":
    Main()
