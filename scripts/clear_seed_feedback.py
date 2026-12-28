from __future__ import annotations

from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from db.connection import get_connection, initialize_database  # noqa: E402


def Main() -> None:
    conn = get_connection(SOURCE_ROOT / "db" / "base.db")
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")

        feedback_count = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM field_feedback
            WHERE source IN ('seed', 'test', 'agent_simulated')
            """
        ).fetchone()["count"]
        failure_count = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM opportunity_failures
            WHERE source IN ('seed', 'test', 'agent_simulated')
            """
        ).fetchone()["count"]
        demo_opportunity_count = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM opportunities
            WHERE reason LIKE '%contradiction_demo=%'
               OR market_summary_json LIKE '%seed_feedback_test_data:strong_market_demo%'
               OR scoring_trace_json LIKE '%seed_contradiction_demo%'
               OR triage_trace_json LIKE '%seed_contradiction_demo%'
            """
        ).fetchone()["count"]

        conn.execute(
            """
            DELETE FROM field_feedback
            WHERE source IN ('seed', 'test', 'agent_simulated')
            """
        )
        conn.execute(
            """
            DELETE FROM opportunity_failures
            WHERE source IN ('seed', 'test', 'agent_simulated')
            """
        )
        conn.execute(
            """
            DELETE FROM opportunities
            WHERE reason LIKE '%contradiction_demo=%'
               OR market_summary_json LIKE '%seed_feedback_test_data:strong_market_demo%'
               OR scoring_trace_json LIKE '%seed_contradiction_demo%'
               OR triage_trace_json LIKE '%seed_contradiction_demo%'
            """
        )
        conn.commit()
    finally:
        conn.close()

    print(f"Deleted seed/test feedback rows: {feedback_count}")
    print(f"Deleted seed/test failure rows: {failure_count}")
    print(f"Deleted seeded demo opportunities: {demo_opportunity_count}")


if __name__ == "__main__":
    Main()
