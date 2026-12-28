"""Smoke test for MarketAgent when backed by an LLM runner."""

from pathlib import Path
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.workflows.market import CreateMarketLlmRunner, MarketAgent  # noqa: E402
from pipelines.opportunity_pipeline import pick_recent_vehicle  # noqa: E402
from agent.workflows.triage import TriageAgent  # noqa: E402


class DemoMarketLLM:
    def Chat(self, messages):
        context = _extract_initial_context(messages)
        tool_results = _extract_tool_results(messages)

        if not tool_results:
            vehicle_part_id = context["triage_handoff"]["candidate_part"]["vehicle_part_id"]
            return json.dumps(
                {
                    "type": "tool_call",
                    "plan": "Re-run the local market lookup once to confirm the evidence before refining status.",
                    "tool_calls": [
                        {
                            "tool_name": "search_market_for_vehicle_part",
                            "arguments": {
                                "vehicle_part_id": vehicle_part_id,
                            },
                        }
                    ],
                }
            )

        deterministic_result = context["deterministic_market_result"]
        summary = deterministic_result["market_summary"]
        status_override = None
        block_reason = None
        penalty_adjustment = 0.0

        if (
            summary.get("raw_sold_count", 0) >= 3
            and summary.get("accepted_title_count", 0) == 0
            and summary.get("incompatible_title_ratio", 0.0) >= 0.6
        ):
            status_override = "blocked_mismatch"
            block_reason = "LLM review agrees the sold titles contradict the candidate strongly enough to block it."
            penalty_adjustment = 0.10
        elif "low_sample_size" in summary["ambiguity_flags"]:
            status_override = "weak_experiment"
            block_reason = "LLM review agrees the sold sample is thin, but this still looks plausible enough to keep as an experiment."
            penalty_adjustment = 0.08
        elif "extreme_price_spread" in summary["ambiguity_flags"]:
            penalty_adjustment = 0.05

        return json.dumps(
            {
                "type": "final",
                "result": {
                    "market_evidence_status_override": status_override,
                    "confidence_penalty_adjustment": penalty_adjustment,
                    "block_reason": block_reason,
                    "accepted_titles_notes": [
                        "Accepted titles mostly align with the requested make/model and part wording."
                    ],
                    "rejected_titles_notes": [
                        "Rejected titles suggest the deterministic filter is catching adjacent but incompatible vehicles."
                    ],
                    "uncertainty_notes": [
                        "This demo LLM only refines market evidence classification and does not replace deterministic filtering."
                    ],
                },
            }
        )


def Main() -> None:
    recent_vehicle = pick_recent_vehicle()
    triage_output = TriageAgent().Run(recent_vehicle["vehicle_id"])
    if triage_output["triage_decision"] != "research" or not triage_output["candidate_parts"]:
        raise RuntimeError("TriageAgent did not return any research candidates to test.")

    first_candidate = triage_output["candidate_parts"][0]
    market_input = {
        "vehicle_id": triage_output["vehicle_id"],
        "candidate_parts": [first_candidate],
    }

    deterministic_market_result = MarketAgent().Run(market_input)["market_candidates"][0]
    llm_runner = CreateMarketLlmRunner(DemoMarketLLM(), name="demo_llm_market_agent", max_steps=4)
    llm_market_result = MarketAgent(use_llm=True, llm_runner=llm_runner).Run(market_input)["market_candidates"][0]

    print(
        f"Vehicle {triage_output['vehicle_id']} | "
        f"part={first_candidate['part_name']} | "
        f"candidate_score={first_candidate['candidate_score']:.4f}"
    )
    print("Deterministic market result:")
    print(json.dumps(deterministic_market_result, indent=2))
    print("LLM-assisted market result:")
    print(json.dumps(llm_market_result, indent=2))


def _extract_initial_context(messages: list[dict]) -> dict:
    user_message = next(message for message in messages if message["role"] == "user")
    return json.loads(user_message["content"].split("Current task/context:\n", 1)[1])


def _extract_tool_results(messages: list[dict]) -> list[dict]:
    for message in reversed(messages):
        if message["role"] == "user" and message["content"].startswith("Tool results:\n"):
            return json.loads(message["content"].split("Tool results:\n", 1)[1])
    return []


if __name__ == "__main__":
    Main()
