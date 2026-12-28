"""Market workflow that validates triage candidates against sold-comps evidence."""

from agent.tools.tools import get_vehicle_parts
from agent.workflows.market_evidence import (
    _build_deterministic_market_candidates,
    _is_prepared_only_error,
    _normalize_market_summary,
)
from agent.workflows.market_llm import CreateMarketLlmRunner, _merge_llm_market_result, _run_llm_market_reasoning


class MarketAgent:
    """Build deterministic market summaries with optional LLM interpretation."""

    def __init__(self, use_llm: bool = False, llm_runner=None):
        self.use_llm = use_llm
        self.llm_runner = llm_runner

    def Run(self, triage_output: dict) -> dict:
        vehicle_summary = get_vehicle_parts(triage_output["vehicle_id"])
        market_candidates = _build_deterministic_market_candidates(vehicle_summary, triage_output)

        if not self.use_llm or self.llm_runner is None:
            return {
                "vehicle_id": triage_output["vehicle_id"],
                "market_candidates": market_candidates,
            }

        merged_market_candidates: list[dict] = []
        for market_candidate in market_candidates:
            llm_market_result = _run_llm_market_reasoning(
                llm_runner=self.llm_runner,
                vehicle_summary=vehicle_summary,
                triage_output=triage_output,
                market_candidate=market_candidate,
            )
            if llm_market_result is None:
                merged_market_candidates.append(market_candidate)
                continue
            merged_market_candidates.append(_merge_llm_market_result(market_candidate, llm_market_result))

        return {
            "vehicle_id": triage_output["vehicle_id"],
            "market_candidates": merged_market_candidates,
        }


__all__ = [
    "MarketAgent",
    "CreateMarketLlmRunner",
    "_is_prepared_only_error",
    "_normalize_market_summary",
]
