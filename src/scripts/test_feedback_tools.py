"""Smoke tests for writing and reading operator feedback through agent tools."""

from pathlib import Path
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.tools.tools import (  # noqa: E402
    get_depletion_signals,
    get_failure_memory,
    get_previous_experiences,
    record_field_feedback,
    record_opportunity_failure,
)
from agent.opportunities.memory_context import build_memory_context  # noqa: E402


def Main() -> None:
    context = _pick_recent_vehicle_part()
    part_fingerprint = _build_part_fingerprint(context)

    feedback_result = record_field_feedback(
        {
            "vehicle_id": context["vehicle_id"],
            "vehicle_part_id": context["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": context["vehicle_fingerprint"],
            "branch_id": context["branch_id"],
            "part_name": context["part_name"],
            "outcome": "found",
            "pull_difficulty": 4,
            "time_to_find_minutes": 7.0,
            "time_to_pull_minutes": 12.5,
            "tools_needed_json": ["10mm socket", "trim tool"],
            "operator_notes": "Seeded by test_feedback_tools.",
            "agent_assumption_json": {"source": "test_feedback_tools", "lane": "explore"},
            "human_feedback_json": {"worth_retry": True},
        }
    )

    failure_result = record_opportunity_failure(
        {
            "vehicle_id": context["vehicle_id"],
            "vehicle_part_id": context["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": context["vehicle_fingerprint"],
            "branch_id": context["branch_id"],
            "failure_type": "too_hard_to_remove",
            "wrong_assumption": "Access looked simpler than it was.",
            "actual_result": "Extra teardown made the pull less attractive.",
            "avoid_next_time_rule": "Only pursue if already removing adjacent trim.",
            "severity": 6,
        }
    )

    experiences = get_previous_experiences(
        part_fingerprint=part_fingerprint,
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        make=context["make"],
        model=context["model"],
        limit=8,
    )
    failures = get_failure_memory(
        part_fingerprint=part_fingerprint,
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        limit=8,
    )
    depletion = get_depletion_signals(
        part_fingerprint=part_fingerprint,
        part_name=context["part_name"],
        vehicle_id=context["vehicle_id"],
        limit=8,
    )
    memory_context = build_memory_context(
        vehicle_id=context["vehicle_id"],
        vehicle_part_id=context["vehicle_part_id"],
        part_name=context["part_name"],
        part_fingerprint=part_fingerprint,
    )

    print(
        f"Vehicle {context['vehicle_id']} | "
        f"{context['year']} {context['make']} {context['model']} | "
        f"part={context['part_name']}"
    )
    print(f"part_fingerprint={part_fingerprint}")
    print(f"record_field_feedback={feedback_result}")
    print(f"record_opportunity_failure={failure_result}")
    print("get_previous_experiences=")
    print(json.dumps(experiences, indent=2))
    print("get_failure_memory=")
    print(json.dumps(failures, indent=2))
    print("get_depletion_signals=")
    print(json.dumps(depletion, indent=2))
    print("build_memory_context=")
    print(json.dumps(memory_context, indent=2))


def _pick_recent_vehicle_part() -> dict:
    from db.connection import get_connection, initialize_database

    db_path = SOURCE_ROOT / "db" / "base.db"
    schema_path = SOURCE_ROOT / "db" / "schema.sql"
    conn = get_connection(db_path)
    try:
        initialize_database(conn, schema_path)
        row = conn.execute(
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
            ORDER BY v.date_added DESC, v.id DESC, vp.id DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            raise RuntimeError("No vehicle parts available to test feedback tools.")
        return dict(row)
    finally:
        conn.close()


def _build_part_fingerprint(context: dict) -> str:
    return (
        f"{context.get('year')}|"
        f"{str(context.get('make') or '').strip().lower()}|"
        f"{str(context.get('model') or '').strip().lower()}|"
        f"{str(context.get('part_name') or '').strip().lower()}"
    )


if __name__ == "__main__":
    Main()
