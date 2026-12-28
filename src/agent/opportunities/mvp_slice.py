"""Tiny convenience wrappers for running the MVP triage/opportunity flow."""

from pipelines.opportunity_pipeline import OpportunityPipeline, pick_recent_vehicle
from agent.workflows.triage import TriageAgent


# Run deterministic triage for a vehicle.
def run_triage(vehicle_id: int) -> dict:
    return TriageAgent().Run(vehicle_id)


# Run the full opportunity pipeline for a vehicle.
def save_ranked_opportunities(vehicle_id: int) -> dict:
    return OpportunityPipeline().Run(vehicle_id)
