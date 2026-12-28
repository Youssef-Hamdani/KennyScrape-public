from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.tools.tools import (  # noqa: E402
    get_depletion_signals,
    get_failure_memory,
    get_known_part_history,
    get_previous_experiences,
    get_vehicle_parts,
    record_field_feedback,
    record_opportunity_failure,
    save_opportunity,
)
from agent.memory_context import build_memory_context  # noqa: E402
from agent.scoring import (  # noqa: E402
    build_opportunity_reason,
    detect_market_memory_contradictions,
    score_market_opportunity,
)
from db.connection import get_connection, initialize_database  # noqa: E402


def Main() -> None:
    contexts = _pick_vehicle_part_contexts(limit=5)
    if not contexts:
        raise RuntimeError("No vehicle parts were found to seed feedback test data.")

    feedback_specs = [
        {
            "outcome": "found",
            "days_ago": 9,
            "pull_difficulty": 3,
            "time_to_find_minutes": 5.0,
            "time_to_pull_minutes": None,
            "condition_notes": "Visible and intact on first pass.",
            "operator_notes": "Quick locate. Seeded fake found case.",
            "failure_type": None,
        },
        {
            "outcome": "missing",
            "days_ago": 7,
            "pull_difficulty": None,
            "time_to_find_minutes": 4.0,
            "time_to_pull_minutes": None,
            "condition_notes": "Mounting location empty.",
            "operator_notes": "Likely already harvested before arrival.",
            "failure_type": "part_missing",
        },
        {
            "outcome": "damaged",
            "days_ago": 5,
            "pull_difficulty": None,
            "time_to_find_minutes": 6.0,
            "time_to_pull_minutes": None,
            "condition_notes": "Connector or module portion missing.",
            "operator_notes": "Present but incomplete for resale.",
            "failure_type": "missing_module",
        },
        {
            "outcome": "pulled",
            "days_ago": 3,
            "pull_difficulty": 8,
            "time_to_find_minutes": 8.0,
            "time_to_pull_minutes": 24.0,
            "condition_notes": "Pulled successfully but access was annoying.",
            "operator_notes": "Worth it, but only with the right tools.",
            "failure_type": "too_hard_to_remove",
        },
        {
            "outcome": "not_worth_pull",
            "days_ago": 1,
            "pull_difficulty": 6,
            "time_to_find_minutes": 5.0,
            "time_to_pull_minutes": 18.0,
            "condition_notes": "Market thesis felt weaker up close.",
            "operator_notes": "Left it behind after checking condition and value.",
            "failure_type": "market_false_positive",
        },
    ]

    inserted_feedback: list[dict] = []
    inserted_failures: list[dict] = []
    seeded_contexts: list[dict] = []
    now = datetime.now(timezone.utc)

    for index, spec in enumerate(feedback_specs):
        context = contexts[index % len(contexts)]
        seeded_contexts.append(context)
        checked_at = (now - timedelta(days=spec["days_ago"])).strftime("%Y-%m-%d %H:%M:%S")

        feedback_result = record_field_feedback(
            {
                "vehicle_id": context["vehicle_id"],
                "vehicle_part_id": context["vehicle_part_id"],
                "part_fingerprint": context["part_fingerprint"],
                "vehicle_fingerprint": context["vehicle_fingerprint"],
                "branch_id": context["branch_id"],
                "part_name": context["part_name"],
                "source": "seed",
                "checked_at": checked_at,
                "outcome": spec["outcome"],
                "pull_difficulty": spec["pull_difficulty"],
                "time_to_find_minutes": spec["time_to_find_minutes"],
                "time_to_pull_minutes": spec["time_to_pull_minutes"],
                "tools_needed_json": _seed_tools_for_outcome(spec["outcome"]),
                "condition_notes": spec["condition_notes"],
                "operator_notes": spec["operator_notes"],
                "agent_assumption_json": {
                    "source": "seed_feedback_test_data",
                    "vehicle_id": context["vehicle_id"],
                    "part_name": context["part_name"],
                },
                "human_feedback_json": {
                    "seeded": True,
                    "reviewed_by": "script",
                },
            }
        )
        inserted_feedback.append(feedback_result)

        failure_type = spec["failure_type"]
        if failure_type is not None:
            failure_result = record_opportunity_failure(
                {
                    "vehicle_id": context["vehicle_id"],
                    "vehicle_part_id": context["vehicle_part_id"],
                    "part_fingerprint": context["part_fingerprint"],
                    "vehicle_fingerprint": context["vehicle_fingerprint"],
                    "branch_id": context["branch_id"],
                    "source": "seed",
                    "failure_type": failure_type,
                    "wrong_assumption": _wrong_assumption_for_failure(failure_type),
                    "actual_result": spec["operator_notes"],
                    "avoid_next_time_rule": _avoid_rule_for_failure(failure_type),
                    "severity": _severity_for_failure(failure_type),
                }
            )
            inserted_failures.append(failure_result)

    print(f"Seeded feedback rows: {len(inserted_feedback)}")
    print(f"Seeded failure rows: {len(inserted_failures)}")

    unique_contexts = _unique_contexts(seeded_contexts)
    for context in unique_contexts:
        print()
        print(
            f"Vehicle {context['vehicle_id']} | "
            f"{context['year']} {context['make']} {context['model']} | "
            f"part={context['part_name']}"
        )
        print(f"part_fingerprint={context['part_fingerprint']}")
        print("get_previous_experiences=")
        print(
            json.dumps(
                get_previous_experiences(
                    part_fingerprint=context["part_fingerprint"],
                    vehicle_part_id=context["vehicle_part_id"],
                    part_name=context["part_name"],
                    make=context["make"],
                    model=context["model"],
                    include_test_data=True,
                    limit=8,
                ),
                indent=2,
            )
        )
        print("get_failure_memory=")
        print(
            json.dumps(
                get_failure_memory(
                    part_fingerprint=context["part_fingerprint"],
                    vehicle_part_id=context["vehicle_part_id"],
                    part_name=context["part_name"],
                    include_test_data=True,
                    limit=8,
                ),
                indent=2,
            )
        )
        print("get_depletion_signals=")
        print(
            json.dumps(
                get_depletion_signals(
                    part_fingerprint=context["part_fingerprint"],
                    part_name=context["part_name"],
                    vehicle_id=context["vehicle_id"],
                    include_test_data=True,
                    limit=8,
                ),
                indent=2,
            )
        )

    contradiction_demo = _run_contradiction_demo(unique_contexts)
    if contradiction_demo is not None:
        print()
        print("Contradiction demo=")
        print(json.dumps(contradiction_demo, indent=2))


def _pick_vehicle_part_contexts(limit: int) -> list[dict]:
    conn = get_connection(SOURCE_ROOT / "db" / "base.db")
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
        rows = conn.execute(
            """
            SELECT
                v.id AS vehicle_id,
                v.year,
                v.make,
                v.model,
                v.trim,
                v.branch_id,
                v.research_fingerprint AS vehicle_fingerprint,
                vp.id AS vehicle_part_id,
                pd.name_en AS part_name
            FROM vehicles v
            JOIN vehicle_parts vp ON vp.vehicle_id = v.id
            JOIN part_definitions pd ON pd.id = vp.part_id
            ORDER BY (v.date_added IS NULL), v.date_added DESC, v.id DESC, vp.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        conn.close()

    contexts: list[dict] = []
    for row in rows:
        context = dict(row)
        context["part_fingerprint"] = _build_part_fingerprint(context)
        contexts.append(context)
    return contexts


def _build_part_fingerprint(context: dict) -> str:
    return (
        f"{context.get('year')}|"
        f"{str(context.get('make') or '').strip().lower()}|"
        f"{str(context.get('model') or '').strip().lower()}|"
        f"{str(context.get('part_name') or '').strip().lower()}"
    )


def _seed_tools_for_outcome(outcome: str) -> list[str]:
    if outcome in {"pulled", "not_worth_pull"}:
        return ["10mm socket", "trim tool", "pick set"]
    if outcome == "damaged":
        return ["flashlight"]
    return ["flashlight", "trim tool"]


def _wrong_assumption_for_failure(failure_type: str) -> str:
    mapping = {
        "part_missing": "Expected the part to still be on the car.",
        "missing_module": "Assumed the visible assembly was complete.",
        "too_hard_to_remove": "Assumed labor time would be reasonable.",
        "market_false_positive": "Expected stronger resale demand than the real part justified.",
    }
    return mapping.get(failure_type, "Seeded failure memory case.")


def _avoid_rule_for_failure(failure_type: str) -> str:
    mapping = {
        "part_missing": "Re-check depletion memory before prioritizing this part at the yard.",
        "missing_module": "Verify completeness and matching submodules before pulling.",
        "too_hard_to_remove": "Only pursue when adjacent trim is already being removed.",
        "market_false_positive": "Require a tighter market query or stronger title match before saving again.",
    }
    return mapping.get(failure_type, "Collect more field evidence next time.")


def _severity_for_failure(failure_type: str) -> int:
    mapping = {
        "part_missing": 6,
        "missing_module": 7,
        "too_hard_to_remove": 6,
        "market_false_positive": 5,
    }
    return mapping.get(failure_type, 5)


def _unique_contexts(contexts: list[dict]) -> list[dict]:
    deduped: dict[str, dict] = {}
    for context in contexts:
        deduped[context["part_fingerprint"]] = context
    return list(deduped.values())


def _run_contradiction_demo(contexts: list[dict]) -> dict | None:
    contradiction_context = None
    for context in contexts:
        memory_context = build_memory_context(
            vehicle_id=context["vehicle_id"],
            vehicle_part_id=context["vehicle_part_id"],
            part_name=context["part_name"],
            part_fingerprint=context["part_fingerprint"],
            include_test_data=True,
        )
        if memory_context.get("risk_signals", {}).get("availability_risk") == "high":
            contradiction_context = (context, memory_context)
            break
        if memory_context.get("risk_signals", {}).get("damage_risk") == "high":
            contradiction_context = (context, memory_context)
            break

    if contradiction_context is None:
        return None

    context, memory_context = contradiction_context
    vehicle_summary = get_vehicle_parts(context["vehicle_id"])
    part = next(
        (
            part_row
            for part_row in vehicle_summary["parts"]
            if part_row["vehicle_part_id"] == context["vehicle_part_id"]
        ),
        None,
    )
    if part is None:
        return None

    market_summary = _build_fake_strong_market_summary(context["part_name"])
    contradiction = detect_market_memory_contradictions(market_summary, memory_context)
    history = get_known_part_history(
        part_name=context["part_name"],
        make=context["make"],
        model=context["model"],
    )
    opportunity_result = score_market_opportunity(
        part=part,
        history=history,
        market_summary=market_summary,
        triage_score=0.72,
        memory_context=memory_context,
    )
    reason = build_opportunity_reason(
        "contradiction_demo=strong market with seeded bad field memory",
        market_summary,
        opportunity_result,
        memory_context=memory_context,
    )
    saved_opportunity = save_opportunity(
        {
            "vehicle_id": context["vehicle_id"],
            "vehicle_part_id": context["vehicle_part_id"],
            "part_name": context["part_name"],
            "score": opportunity_result["score"],
            "reason": reason,
            "scoring_trace_json": {
                "test_marker": "seed_contradiction_demo",
                "opportunity_score_components": opportunity_result.get("components", {}),
                "final_score": opportunity_result["score"],
                "confidence": opportunity_result["confidence"],
                "urgency_score": opportunity_result["urgency_score"],
                "estimated_resale": opportunity_result["estimated_resale"],
                "estimated_net_profit": opportunity_result["estimated_net_profit"],
                "memory_context_json": memory_context,
                "market_memory_contradiction": opportunity_result.get("market_memory_contradiction", {}),
            },
            "triage_trace_json": {
                "candidate_strategy": "exploit",
                "opportunity_lane": "exploit",
                "candidate_reason": "contradiction demo candidate",
                "test_marker": "seed_contradiction_demo",
                "memory_context_json": memory_context,
            },
            "market_trace_json": {
                "evidence_status": market_summary["evidence_status"],
                "block_reason": None,
            },
            "market_summary_json": market_summary,
            "opportunity_lane": "exploit",
            "opportunity_type": "validated",
            "evidence_status": market_summary["evidence_status"],
            "estimated_net_profit": opportunity_result["estimated_net_profit"],
            "confidence": opportunity_result["confidence"],
            "urgency_score": opportunity_result["urgency_score"],
            "source": "ai",
            "data_origin": "seed",
            "status": "candidate",
        }
    )
    saved_scoring_trace = json.loads(saved_opportunity["scoring_trace_json"])

    return {
        "vehicle_id": context["vehicle_id"],
        "vehicle_part_id": context["vehicle_part_id"],
        "part_name": context["part_name"],
        "memory_risk_level": memory_context.get("memory_risk_level"),
        "risk_signals": memory_context.get("risk_signals"),
        "market_summary": market_summary,
        "contradiction": contradiction,
        "opportunity_result": opportunity_result,
        "saved_opportunity_id": saved_opportunity["id"],
        "saved_reason": saved_opportunity["reason"],
        "saved_market_memory_contradiction": saved_scoring_trace.get("market_memory_contradiction"),
    }


def _build_fake_strong_market_summary(part_name: str) -> dict:
    return {
        "query": f"demo strong sold comps for {part_name}",
        "sold_count": 8,
        "raw_sold_count": 8,
        "filtered_sold_count": 8,
        "median_sold_price": 149.99,
        "average_sold_price": 157.50,
        "min_sold_price": 119.99,
        "max_sold_price": 219.99,
        "price_spread_ratio": 1.47,
        "sample_title_match_score": 0.88,
        "accepted_title_match_score": 0.91,
        "incompatible_title_count": 0,
        "incompatible_title_ratio": 0.0,
        "market_liquidity_signal": 0.86,
        "liquidity_notes": ["Recent sold comps suggest active demand."],
        "confidence_penalty": 0.08,
        "estimated_net_after_friction": 88.0,
        "evidence_status": "confirmed",
        "source": "seed_feedback_test_data:strong_market_demo",
        "test_marker": "seed_contradiction_demo",
    }


if __name__ == "__main__":
    Main()
