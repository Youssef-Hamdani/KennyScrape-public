"""Checks that opportunity listings filter pipeline/test origins correctly."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from db.connection import get_connection, initialize_database  # noqa: E402
from db.repositories import (  # noqa: E402
    get_open_operator_opportunities,
    get_operator_opportunity_by_id,
    get_vehicle_operator_opportunities,
)
from operator_web.app import create_app  # noqa: E402


def _insert_opportunity(conn, *, vehicle_part_id, vehicle_id, part_name, data_origin):
    cur = conn.execute(
        """
        INSERT INTO opportunities (
            vehicle_part_id,
            vehicle_id,
            part_name,
            score,
            reason,
            opportunity_lane,
            evidence_status,
            source,
            data_origin,
            status,
            estimated_net_profit,
            confidence,
            urgency_score,
            operator_status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'ai', ?, 'candidate', ?, ?, ?, 'open')
        """,
        (
            vehicle_part_id,
            vehicle_id,
            part_name,
            0.55,
            f"{data_origin} opportunity for source-filtering test.",
            "exploit",
            "confirmed",
            data_origin,
            120.0,
            0.6,
            0.6,
        ),
    )
    return int(cur.lastrowid)


def Main() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_copy = Path(tmp_dir) / "base.db"
        schema_path = SOURCE_ROOT / "db" / "schema.sql"
        copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

        conn = get_connection(db_copy)
        initialize_database(conn, schema_path)

        context_row = conn.execute(
            """
            SELECT vp.id AS vehicle_part_id, v.id AS vehicle_id, pd.name_en AS part_name
            FROM vehicle_parts vp
            JOIN vehicles v ON v.id = vp.vehicle_id
            JOIN part_definitions pd ON pd.id = vp.part_id
            JOIN branches b ON b.id = v.branch_id
            LIMIT 1
            """
        ).fetchone()
        if context_row is None:
            raise RuntimeError("No vehicle_part with a branch is available for the test.")

        pipeline_id = _insert_opportunity(
            conn,
            vehicle_part_id=context_row["vehicle_part_id"],
            vehicle_id=context_row["vehicle_id"],
            part_name=context_row["part_name"],
            data_origin="pipeline",
        )
        smoke_id = _insert_opportunity(
            conn,
            vehicle_part_id=context_row["vehicle_part_id"],
            vehicle_id=context_row["vehicle_id"],
            part_name=context_row["part_name"],
            data_origin="smoke",
        )
        conn.commit()

        # --- Repository-level filtering ---
        default_ids = {int(r["opportunity_id"]) for r in get_open_operator_opportunities(conn)}
        included_ids = {
            int(r["opportunity_id"])
            for r in get_open_operator_opportunities(conn, include_test_data=True)
        }

        vehicle_default_ids = {
            int(r["opportunity_id"])
            for r in get_vehicle_operator_opportunities(conn, context_row["vehicle_id"])
        }
        vehicle_included_ids = {
            int(r["opportunity_id"])
            for r in get_vehicle_operator_opportunities(
                conn, context_row["vehicle_id"], include_test_data=True
            )
        }

        by_id_default = get_operator_opportunity_by_id(conn, smoke_id, include_test_data=False)
        by_id_included = get_operator_opportunity_by_id(conn, smoke_id, include_test_data=True)
        conn.close()

        assert pipeline_id in default_ids, "Pipeline opportunity should be visible by default."
        assert smoke_id not in default_ids, "Smoke opportunity must be hidden by default."
        assert pipeline_id in included_ids and smoke_id in included_ids, (
            "include_test_data=True must show both."
        )
        assert smoke_id not in vehicle_default_ids, "Vehicle view must hide smoke by default."
        assert smoke_id in vehicle_included_ids, "Vehicle view must show smoke when included."
        assert by_id_default is None, "by_id should hide smoke row when include_test_data=False."
        assert by_id_included is not None, "by_id should return smoke row when included."

        # --- Web-route filtering ---
        app = create_app(db_path=db_copy, schema_path=schema_path)
        client = app.test_client()
        vehicle_id = context_row["vehicle_id"]
        default_page = client.get(f"/vehicle/{vehicle_id}")
        included_page = client.get(f"/vehicle/{vehicle_id}?include_test_data=1")

        assert default_page.status_code == 200, default_page.status_code
        assert included_page.status_code == 200, included_page.status_code
        assert b"smoke opportunity" not in default_page.data, (
            "Default vehicle page must not render the smoke opportunity."
        )
        assert b"smoke opportunity" in included_page.data, (
            "include_test_data=1 vehicle page must render the smoke opportunity."
        )
        assert b"pipeline opportunity" in default_page.data, (
            "Default vehicle page must render the pipeline opportunity."
        )

        print("PASS")
        print(
            {
                "pipeline_id": pipeline_id,
                "smoke_id": smoke_id,
                "default_visible_count": len(default_ids),
                "included_visible_count": len(included_ids),
            }
        )


if __name__ == "__main__":
    Main()
