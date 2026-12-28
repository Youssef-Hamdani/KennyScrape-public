from __future__ import annotations

from pathlib import Path
import argparse
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from db.connection import get_connection, initialize_database  # noqa: E402


# Origins that represent non-real data the operator app hides by default.
TEST_DATA_ORIGINS = ("seed", "test", "smoke", "demo", "agent_simulated")


def Main() -> None:
    parser = argparse.ArgumentParser(
        description="Delete test/seed/smoke/demo opportunities (by data_origin) from base.db."
    )
    parser.add_argument(
        "--db",
        default=str(SOURCE_ROOT / "db" / "base.db"),
        help="Path to the SQLite database (defaults to src/db/base.db).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be deleted without deleting anything.",
    )
    args = parser.parse_args()

    placeholders = ", ".join("?" for _ in TEST_DATA_ORIGINS)
    conn = get_connection(args.db)
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")

        opportunity_ids = [
            row["id"]
            for row in conn.execute(
                f"SELECT id FROM opportunities WHERE data_origin IN ({placeholders})",
                TEST_DATA_ORIGINS,
            ).fetchall()
        ]
        opportunity_count = len(opportunity_ids)

        trip_item_count = 0
        if opportunity_ids:
            id_placeholders = ", ".join("?" for _ in opportunity_ids)
            trip_item_count = conn.execute(
                f"SELECT COUNT(*) AS count FROM operator_trip_items "
                f"WHERE opportunity_id IN ({id_placeholders})",
                opportunity_ids,
            ).fetchone()["count"]

        by_origin = {
            row["data_origin"]: row["count"]
            for row in conn.execute(
                f"""
                SELECT data_origin, COUNT(*) AS count
                FROM opportunities
                WHERE data_origin IN ({placeholders})
                GROUP BY data_origin
                """,
                TEST_DATA_ORIGINS,
            ).fetchall()
        }

        if args.dry_run:
            print("Dry run - nothing deleted.")
        elif opportunity_ids:
            id_placeholders = ", ".join("?" for _ in opportunity_ids)
            # Remove dependent trip items first so the trips themselves stay intact.
            # (operator_trip_items also cascade on opportunity delete, but we are explicit.)
            conn.execute(
                f"DELETE FROM operator_trip_items WHERE opportunity_id IN ({id_placeholders})",
                opportunity_ids,
            )
            conn.execute(
                f"DELETE FROM opportunities WHERE id IN ({id_placeholders})",
                opportunity_ids,
            )
            conn.commit()

        print(f"Database: {args.db}")
        print(f"Test/seed/smoke/demo opportunities matched: {opportunity_count}")
        print(f"  by origin: {by_origin}")
        print(f"Related trip items removed: {trip_item_count}")
    finally:
        conn.close()


if __name__ == "__main__":
    Main()
