"""Smoke test for deterministic triage-agent output."""

from pathlib import Path
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from pipelines.opportunity_pipeline import pick_recent_vehicle  # noqa: E402
from agent.workflows.triage import TriageAgent  # noqa: E402


def Main() -> None:
    recent_vehicle = pick_recent_vehicle()
    triage_output = TriageAgent().Run(recent_vehicle["vehicle_id"])

    print(
        f"Vehicle {triage_output['vehicle_id']}: "
        f"{recent_vehicle['year']} {recent_vehicle['make']} {recent_vehicle['model']} "
        f"at {recent_vehicle['branch']}"
    )
    print(
        f"Decision={triage_output['triage_decision']} | "
        f"priority_score={triage_output['priority_score']:.4f}"
    )
    print(
        f"excluded_count={triage_output.get('excluded_count', 0)} | "
        f"low_priority_count={triage_output.get('low_priority_count', 0)} | "
        f"exploit_pool_count={triage_output.get('exploit_pool_count', 0)} | "
        f"explore_pool_count={triage_output.get('explore_pool_count', 0)}"
    )
    print("Reasons:")
    for reason in triage_output["reasons"]:
        print(f"- {reason}")

    print("Top candidate parts:")
    if not triage_output["candidate_parts"]:
        print("- none")
        return

    print("Selected exploit candidates:")
    for candidate_part in triage_output.get("selected_exploit_candidates", []):
        print(
            f"- vehicle_part_id={candidate_part['vehicle_part_id']} | "
            f"part={candidate_part['part_name']} | "
            f"score={candidate_part['candidate_score']:.4f}"
        )

    print("Selected explore candidates:")
    for candidate_part in triage_output.get("selected_explore_candidates", []):
        print(
            f"- vehicle_part_id={candidate_part['vehicle_part_id']} | "
            f"part={candidate_part['part_name']} | "
            f"score={candidate_part['candidate_score']:.4f}"
        )

    for index, candidate_part in enumerate(triage_output["candidate_parts"], start=1):
        print(
            f"{index}. "
            f"vehicle_part_id={candidate_part['vehicle_part_id']} | "
            f"part={candidate_part['part_name']} | "
            f"score={candidate_part['candidate_score']:.4f} | "
            f"source={candidate_part['source']} | "
            f"lane={candidate_part.get('candidate_strategy', 'exploit')}"
        )
        print(f"   reason={candidate_part['reason']}")


if __name__ == "__main__":
    Main()
