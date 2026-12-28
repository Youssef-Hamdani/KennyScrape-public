from __future__ import annotations

import argparse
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
    get_previous_experiences,
    record_field_feedback,
    record_opportunity_failure,
)
from db.connection import get_connection, initialize_database  # noqa: E402


def Main() -> None:
    args = _parse_args()
    context = _load_context(args.vehicle_id, args.vehicle_part_id)

    feedback_payload = {
        "vehicle_id": args.vehicle_id,
        "vehicle_part_id": args.vehicle_part_id,
        "part_fingerprint": context["part_fingerprint"],
        "vehicle_fingerprint": context["vehicle_fingerprint"],
        "branch_id": context["branch_id"],
        "part_name": context["part_name"],
        "outcome": args.outcome,
        "pull_difficulty": args.pull_difficulty,
        "operator_notes": args.notes,
        "human_feedback_json": {
            "source": "record_feedback_cli",
            "manual_entry": True,
        },
    }

    feedback_result = record_field_feedback(feedback_payload)
    print("record_field_feedback=")
    print(json.dumps(feedback_result, indent=2))

    if args.failure_type:
        failure_result = record_opportunity_failure(
            {
                "vehicle_id": args.vehicle_id,
                "vehicle_part_id": args.vehicle_part_id,
                "part_fingerprint": context["part_fingerprint"],
                "vehicle_fingerprint": context["vehicle_fingerprint"],
                "branch_id": context["branch_id"],
                "failure_type": args.failure_type,
                "actual_result": args.notes,
                "wrong_assumption": "Manual operator feedback recorded after yard visit.",
                "avoid_next_time_rule": "Review field memory before prioritizing similar parts again.",
                "severity": _default_severity(args.failure_type),
            }
        )
        print("record_opportunity_failure=")
        print(json.dumps(failure_result, indent=2))

    if context["part_fingerprint"] is not None or context["part_name"] is not None:
        print("get_previous_experiences=")
        print(
            json.dumps(
                get_previous_experiences(
                    part_fingerprint=context["part_fingerprint"],
                    vehicle_part_id=args.vehicle_part_id,
                    part_name=context["part_name"],
                    make=context["make"],
                    model=context["model"],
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
                    vehicle_part_id=args.vehicle_part_id,
                    part_name=context["part_name"],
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
                    vehicle_id=args.vehicle_id,
                    limit=8,
                ),
                indent=2,
            )
        )


def _parse_args():
    parser = argparse.ArgumentParser(description="Record manual yard feedback into field_feedback and opportunity_failures.")
    parser.add_argument("--vehicle-id", type=int, required=True, dest="vehicle_id")
    parser.add_argument("--vehicle-part-id", type=int, required=False, dest="vehicle_part_id")
    parser.add_argument("--outcome", type=str, required=True)
    parser.add_argument("--notes", type=str, required=True)
    parser.add_argument("--pull-difficulty", type=int, required=False, dest="pull_difficulty")
    parser.add_argument("--failure-type", type=str, required=False, dest="failure_type")
    return parser.parse_args()


def _load_context(vehicle_id: int, vehicle_part_id: int | None) -> dict:
    conn = get_connection(SOURCE_ROOT / "db" / "base.db")
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
        if vehicle_part_id is not None:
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
                WHERE v.id = ?
                  AND vp.id = ?
                """,
                (vehicle_id, vehicle_part_id),
            ).fetchone()
            if row is None:
                raise RuntimeError(
                    f"vehicle_part_id {vehicle_part_id} was not found for vehicle_id {vehicle_id}."
                )
            context = dict(row)
            context["part_fingerprint"] = _build_part_fingerprint(context)
            return context

        row = conn.execute(
            """
            SELECT
                id AS vehicle_id,
                year,
                make,
                model,
                branch_id,
                research_fingerprint AS vehicle_fingerprint
            FROM vehicles
            WHERE id = ?
            """,
            (vehicle_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"vehicle_id {vehicle_id} was not found.")

        context = dict(row)
        context["vehicle_part_id"] = None
        context["part_name"] = None
        context["part_fingerprint"] = None
        return context
    finally:
        conn.close()


def _build_part_fingerprint(context: dict) -> str | None:
    part_name = context.get("part_name")
    if part_name is None:
        return None
    return (
        f"{context.get('year')}|"
        f"{str(context.get('make') or '').strip().lower()}|"
        f"{str(context.get('model') or '').strip().lower()}|"
        f"{str(part_name).strip().lower()}"
    )


def _default_severity(failure_type: str) -> int:
    mapping = {
        "part_missing": 6,
        "missing_module": 7,
        "too_hard_to_remove": 6,
        "market_false_positive": 5,
    }
    return mapping.get(str(failure_type).strip().lower(), 5)


if __name__ == "__main__":
    Main()
