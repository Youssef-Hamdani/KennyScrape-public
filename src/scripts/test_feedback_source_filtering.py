"""Checks that feedback-memory queries separate real and test data correctly."""

from datetime import datetime, timezone
from pathlib import Path
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.opportunities.memory_context import build_memory_context  # noqa: E402
from agent.tools.tools import (  # noqa: E402
    get_depletion_signals,
    get_failure_memory,
    get_previous_experiences,
    record_field_feedback,
    record_opportunity_failure,
)
from db.connection import get_connection, initialize_database  # noqa: E402


def Main() -> None:
    context = _pick_recent_vehicle_part()
    unique_suffix = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    unique_fingerprint = f"test-source-filter|{context['vehicle_id']}|{context['vehicle_part_id']}|{unique_suffix}"

    operator_feedback = record_field_feedback(
        {
            "vehicle_id": context["vehicle_id"],
            "vehicle_part_id": context["vehicle_part_id"],
            "part_fingerprint": unique_fingerprint,
            "vehicle_fingerprint": context["vehicle_fingerprint"],
            "branch_id": context["branch_id"],
            "part_name": context["part_name"],
            "outcome": "found",
            "operator_notes": "Operator-only feedback row for source filtering test.",
            "source": "operator",
        }
    )
    seed_feedback = record_field_feedback(
        {
            "vehicle_id": context["vehicle_id"],
            "vehicle_part_id": context["vehicle_part_id"],
            "part_fingerprint": unique_fingerprint,
            "vehicle_fingerprint": context["vehicle_fingerprint"],
            "branch_id": context["branch_id"],
            "part_name": context["part_name"],
            "outcome": "missing",
            "operator_notes": "Seed-only feedback row for source filtering test.",
            "source": "seed",
        }
    )
    seed_failure = record_opportunity_failure(
        {
            "vehicle_id": context["vehicle_id"],
            "vehicle_part_id": context["vehicle_part_id"],
            "part_fingerprint": unique_fingerprint,
            "vehicle_fingerprint": context["vehicle_fingerprint"],
            "branch_id": context["branch_id"],
            "failure_type": "part_missing",
            "actual_result": "Seeded failure for source filtering test.",
            "wrong_assumption": "Expected the part to still be present.",
            "avoid_next_time_rule": "Only include when test data is enabled.",
            "source": "seed",
        }
    )

    experiences_default = get_previous_experiences(
        part_fingerprint=unique_fingerprint,
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        make=context["make"],
        model=context["model"],
        limit=8,
    )
    experiences_with_seed = get_previous_experiences(
        part_fingerprint=unique_fingerprint,
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        make=context["make"],
        model=context["model"],
        include_test_data=True,
        limit=8,
    )
    failures_default = get_failure_memory(
        part_fingerprint=unique_fingerprint,
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        limit=8,
    )
    failures_with_seed = get_failure_memory(
        part_fingerprint=unique_fingerprint,
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        include_test_data=True,
        limit=8,
    )
    depletion_default = get_depletion_signals(
        part_fingerprint=unique_fingerprint,
        part_name=context["part_name"],
        vehicle_id=context["vehicle_id"],
        limit=8,
    )
    depletion_with_seed = get_depletion_signals(
        part_fingerprint=unique_fingerprint,
        part_name=context["part_name"],
        vehicle_id=context["vehicle_id"],
        include_test_data=True,
        limit=8,
    )
    memory_context_default = build_memory_context(
        vehicle_id=context["vehicle_id"],
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        part_fingerprint=unique_fingerprint,
    )
    memory_context_with_seed = build_memory_context(
        vehicle_id=context["vehicle_id"],
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        part_fingerprint=unique_fingerprint,
        include_test_data=True,
    )

    assert len(experiences_default["matching_feedback"]) == 1
    assert len(experiences_with_seed["matching_feedback"]) == 2
    assert len(failures_default["matching_failures"]) == 0
    assert len(failures_with_seed["matching_failures"]) == 1
    assert depletion_default["aggregate_summary"]["total_found_count"] == 1
    assert depletion_default["aggregate_summary"]["total_missing_count"] == 0
    assert depletion_with_seed["aggregate_summary"]["total_found_count"] == 1
    assert depletion_with_seed["aggregate_summary"]["total_missing_count"] == 1
    assert memory_context_default["memory_risk_level"] in {"low", "unknown"}
    assert memory_context_with_seed["memory_risk_level"] in {"medium", "high"}

    print(f"operator_feedback={operator_feedback}")
    print(f"seed_feedback={seed_feedback}")
    print(f"seed_failure={seed_failure}")
    print("experiences_default=")
    print(json.dumps(experiences_default, indent=2))
    print("experiences_with_seed=")
    print(json.dumps(experiences_with_seed, indent=2))
    print("failures_default=")
    print(json.dumps(failures_default, indent=2))
    print("failures_with_seed=")
    print(json.dumps(failures_with_seed, indent=2))
    print("depletion_default=")
    print(json.dumps(depletion_default, indent=2))
    print("depletion_with_seed=")
    print(json.dumps(depletion_with_seed, indent=2))
    print("memory_context_default=")
    print(json.dumps(memory_context_default, indent=2))
    print("memory_context_with_seed=")
    print(json.dumps(memory_context_with_seed, indent=2))


def _pick_recent_vehicle_part() -> dict:
    conn = get_connection(SOURCE_ROOT / "db" / "base.db")
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
        row = conn.execute(
            """
            SELECT
                v.id AS vehicle_id,
                v.year,
                v.make,
                v.model,
                v.branch_id,
                v.research_fingerprint AS vehicle_fingerprint,
                vp.id AS vehicle_part_id,
                pd.name_en AS part_name
            FROM vehicles v
            JOIN vehicle_parts vp ON vp.vehicle_id = v.id
            JOIN part_definitions pd ON pd.id = vp.part_id
            ORDER BY (v.date_added IS NULL), v.date_added DESC, v.id DESC, vp.id DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            raise RuntimeError("No vehicle parts available for source filtering test.")
        return dict(row)
    finally:
        conn.close()


if __name__ == "__main__":
    Main()
