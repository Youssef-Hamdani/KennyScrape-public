"""Smoke test for TriageAgent when backed by an LLM runner."""

from pathlib import Path
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.opportunities.mvp_slice import pick_recent_vehicle  # noqa: E402
from agent.workflows.triage import CreateTriageLlmRunner, TriageAgent  # noqa: E402


class DemoTriageLLM:
    def Chat(self, messages):
        context = _extract_initial_context(messages)
        tool_results = _extract_tool_results(messages)

        if not tool_results:
            top_part = context["prefiltered_parts"][0]
            return json.dumps(
                {
                    "type": "tool_call",
                    "plan": "Check local part history for the strongest deterministic candidate before refining triage.",
                    "tool_calls": [
                        {
                            "tool_name": "get_known_part_history",
                            "arguments": {
                                "part_name": top_part["part_name"],
                                "make": context["vehicle"]["make"],
                                "model": context["vehicle"]["model"],
                            },
                        }
                    ],
                }
            )

        deterministic_output = context["deterministic_output"]
        suggested_candidates = []
        for prefiltered_part in context["prefiltered_parts"][:3]:
            suggested_candidates.append(
                {
                    "vehicle_part_id": prefiltered_part["vehicle_part_id"],
                    "part_name": prefiltered_part["part_name"],
                    "reason": "LLM agrees this part aligns with the deterministic signals and should stay in research scope.",
                }
            )

        extra_parts_to_consider = []
        if len(context["prefiltered_parts"]) > 3:
            extra_parts_to_consider.append(
                {
                    "vehicle_part_id": context["prefiltered_parts"][3]["vehicle_part_id"],
                    "part_name": context["prefiltered_parts"][3]["part_name"],
                    "reason": "Borderline candidate worth keeping as a backup if research time allows.",
                }
            )

        priority_score_adjustment = 0.03 if tool_results[0].get("execution_success") else 0.0
        return json.dumps(
            {
                "type": "final",
                "result": {
                    "triage_decision": deterministic_output["triage_decision"],
                    "priority_score_adjustment": priority_score_adjustment,
                    "candidate_parts": suggested_candidates,
                    "extra_parts_to_consider": extra_parts_to_consider,
                    "uncertainty_notes": [
                        "This demo LLM runner does not inspect market evidence and should only refine research scope."
                    ],
                },
            }
        )


def Main() -> None:
    recent_vehicle = pick_recent_vehicle()
    deterministic_agent = TriageAgent()
    deterministic_result = deterministic_agent.Run(recent_vehicle["vehicle_id"])

    llm_runner = CreateTriageLlmRunner(DemoTriageLLM(), name="demo_llm_triage_agent", max_steps=4)
    llm_agent = TriageAgent(use_llm=True, llm_runner=llm_runner)
    llm_result = llm_agent.Run(recent_vehicle["vehicle_id"])

    print(
        f"Vehicle {recent_vehicle['vehicle_id']}: "
        f"{recent_vehicle['year']} {recent_vehicle['make']} {recent_vehicle['model']} "
        f"at {recent_vehicle['branch']}"
    )
    print("Deterministic triage:")
    print(json.dumps(deterministic_result, indent=2))
    print("LLM-assisted triage:")
    print(json.dumps(llm_result, indent=2))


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
