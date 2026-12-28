"""Triage workflow that chooses which vehicle parts deserve market research."""

from agent.workflows.triage_engine import _build_deterministic_state
from agent.workflows.triage_llm import CreateTriageLlmRunner, _merge_llm_triage_output, _run_llm_triage_reasoning


class TriageAgent:
    """Run deterministic part scoring with optional LLM review/augmentation."""

    def __init__(self, use_llm: bool = False, llm_runner=None):
        self.use_llm = use_llm
        self.llm_runner = llm_runner

    def Run(self, vehicle_id: int) -> dict:
        deterministic_state = _build_deterministic_state(vehicle_id)
        deterministic_output = deterministic_state["output"]

        if not self.use_llm or self.llm_runner is None:
            return deterministic_output

        llm_triage_result = _run_llm_triage_reasoning(self.llm_runner, deterministic_state)
        if llm_triage_result is None:
            return deterministic_output

        return _merge_llm_triage_output(deterministic_state, llm_triage_result)


__all__ = ["TriageAgent", "CreateTriageLlmRunner"]
