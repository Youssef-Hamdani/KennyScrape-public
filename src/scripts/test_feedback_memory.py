"""Integration test for feedback memory aggregation and interpretation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from db.connection import get_connection, initialize_database  # noqa: E402
from db.repositories import (  # noqa: E402
    create_field_feedback,
    create_opportunity_failure,
    get_depletion_signals_for_part,
    get_failure_memory_for_part,
    get_field_feedback_for_part,
)


def Main() -> None:
    db_path = SOURCE_ROOT / "db" / "base.db"
    schema_path = SOURCE_ROOT / "db" / "schema.sql"

    conn = get_connection(db_path)
    initialize_database(conn, schema_path)

    vehicle_part = conn.execute(
        """
        SELECT
            v.id AS vehicle_id,
            v.branch_id,
            v.year,
            v.make,
            v.model,
            v.trim,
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
    if vehicle_part is None:
        raise RuntimeError("No vehicle parts found to seed feedback memory.")

    vehicle_summary = dict(vehicle_part)
    part_fingerprint = _build_part_fingerprint(vehicle_summary)
    now = datetime.now(timezone.utc)

    feedback_rows = [
        {
            "vehicle_id": vehicle_summary["vehicle_id"],
            "vehicle_part_id": vehicle_summary["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": vehicle_summary["vehicle_fingerprint"],
            "branch_id": vehicle_summary["branch_id"],
            "part_name": vehicle_summary["part_name"],
            "checked_at": (now - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S"),
            "outcome": "found",
            "pull_difficulty": 4,
            "time_to_find_minutes": 6.5,
            "time_to_pull_minutes": 11.0,
            "tools_needed_json": ["10mm socket", "trim tool"],
            "condition_notes": "Looked clean and complete.",
            "operator_notes": "Easy first pass locate.",
            "photos_json": ["yard-photo-1.jpg"],
            "agent_assumption_json": {
                "lane": "explore",
                "reason": "Small easy-to-ship interior/electrical candidate.",
            },
            "human_feedback_json": {
                "confidence_after_check": 0.72,
                "would_pull_again": True,
            },
        },
        {
            "vehicle_id": vehicle_summary["vehicle_id"],
            "vehicle_part_id": vehicle_summary["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": vehicle_summary["vehicle_fingerprint"],
            "branch_id": vehicle_summary["branch_id"],
            "part_name": vehicle_summary["part_name"],
            "checked_at": (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"),
            "outcome": "missing",
            "pull_difficulty": None,
            "time_to_find_minutes": 4.0,
            "time_to_pull_minutes": None,
            "tools_needed_json": [],
            "condition_notes": "Mounting area empty.",
            "operator_notes": "Likely already taken.",
            "photos_json": [],
            "agent_assumption_json": {
                "lane": "explore",
                "reason": "Wanted a second depletion signal sample.",
            },
            "human_feedback_json": {
                "confidence_after_check": 0.35,
                "would_pull_again": False,
            },
        },
        {
            "vehicle_id": vehicle_summary["vehicle_id"],
            "vehicle_part_id": vehicle_summary["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": vehicle_summary["vehicle_fingerprint"],
            "branch_id": vehicle_summary["branch_id"],
            "part_name": vehicle_summary["part_name"],
            "checked_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "outcome": "pulled",
            "pull_difficulty": 5,
            "time_to_find_minutes": 5.0,
            "time_to_pull_minutes": 14.5,
            "tools_needed_json": ["10mm socket", "pick set"],
            "condition_notes": "Tabs intact, connector included.",
            "operator_notes": "Worth bagging and labeling.",
            "photos_json": ["yard-photo-2.jpg"],
            "agent_assumption_json": {
                "lane": "exploit",
                "reason": "Direct confirmation sample for future priors.",
            },
            "human_feedback_json": {
                "confidence_after_check": 0.88,
                "would_pull_again": True,
            },
        },
    ]

    for feedback in feedback_rows:
        create_field_feedback(conn, feedback)

    failure_rows = [
        {
            "vehicle_id": vehicle_summary["vehicle_id"],
            "vehicle_part_id": vehicle_summary["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": vehicle_summary["vehicle_fingerprint"],
            "branch_id": vehicle_summary["branch_id"],
            "failure_type": "wrong_part_match",
            "wrong_assumption": "Generic title match overstated compatibility.",
            "actual_result": "Listing demand existed, but it was for a different trim variant.",
            "avoid_next_time_rule": "Require trim or connector match before promotion.",
            "severity": 7,
        },
        {
            "vehicle_id": vehicle_summary["vehicle_id"],
            "vehicle_part_id": vehicle_summary["vehicle_part_id"],
            "part_fingerprint": part_fingerprint,
            "vehicle_fingerprint": vehicle_summary["vehicle_fingerprint"],
            "branch_id": vehicle_summary["branch_id"],
            "failure_type": "too_hard_to_remove",
            "wrong_assumption": "Underestimated hidden fasteners.",
            "actual_result": "Pull took too long for the expected margin.",
            "avoid_next_time_rule": "Only pursue when already grabbing adjacent dash parts.",
            "severity": 6,
        },
    ]

    for failure in failure_rows:
        create_opportunity_failure(conn, failure)

    conn.commit()

    feedback_history = get_field_feedback_for_part(
        conn,
        part_fingerprint=part_fingerprint,
        limit=5,
    )
    failure_history = get_failure_memory_for_part(
        conn,
        part_fingerprint=part_fingerprint,
        limit=5,
    )
    depletion_signals = get_depletion_signals_for_part(
        conn,
        part_fingerprint=part_fingerprint,
        limit=5,
    )

    experience_summary = conn.execute(
        """
        SELECT *
        FROM part_experience_summary
        WHERE part_fingerprint = ?
        ORDER BY last_checked_at DESC
        LIMIT 1
        """,
        (part_fingerprint,),
    ).fetchone()
    failure_summary = conn.execute(
        """
        SELECT *
        FROM failure_memory_summary
        WHERE part_fingerprint = ?
        LIMIT 1
        """,
        (part_fingerprint,),
    ).fetchone()

    print(
        f"Vehicle {vehicle_summary['vehicle_id']} | "
        f"{vehicle_summary['year']} {vehicle_summary['make']} {vehicle_summary['model']} | "
        f"part={vehicle_summary['part_name']}"
    )
    print(f"Part fingerprint: {part_fingerprint}")
    print(f"Inserted feedback rows: {len(feedback_rows)}")
    print(f"Inserted failure rows: {len(failure_rows)}")
    print(f"Recent field feedback: {feedback_history}")
    print(f"Failure memory rows: {failure_history}")
    print(f"Depletion signals: {depletion_signals}")
    print(f"Part experience summary: {dict(experience_summary) if experience_summary else None}")
    print(f"Failure memory summary: {dict(failure_summary) if failure_summary else None}")

    conn.close()


def _build_part_fingerprint(vehicle_summary: dict) -> str:
    year = vehicle_summary.get("year")
    make = str(vehicle_summary.get("make") or "").strip().lower()
    model = str(vehicle_summary.get("model") or "").strip().lower()
    part_name = str(vehicle_summary.get("part_name") or "").strip().lower()
    return f"{year}|{make}|{model}|{part_name}"


if __name__ == "__main__":
    Main()
