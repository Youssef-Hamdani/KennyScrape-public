"""Route-level smoke tests for the Flask operator web application."""

import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from db.connection import get_connection, initialize_database  # noqa: E402
from db.repositories import (  # noqa: E402
    cancel_operator_trip,
    get_active_operator_trip,
    list_market_research_queue_items,
    get_open_operator_opportunities,
    get_operator_opportunity_by_id,
    get_operator_trip_summary,
    get_promising_vehicles_for_branch,
    get_vehicle_operator_opportunities,
)
from operator_web.app import create_app  # noqa: E402


def _fake_discovery_queue_processor(conn, queue_item: dict) -> dict:
    return {
        "ok": True,
        "opportunity_id": int(queue_item["opportunity_id"]),
        "evidence_status": "promising_experiment",
        "message": "Fake queued discovery research complete.",
    }


def _fake_vehicle_part_queue_processor(conn, queue_item: dict) -> dict:
    return {
        "ok": True,
        "opportunity_id": int(queue_item.get("opportunity_id") or 0),
        "evidence_status": "promising_experiment",
        "message": "Fake queued candidate research complete.",
    }


def Main() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_copy = Path(tmp_dir) / "base.db"
        schema_path = SOURCE_ROOT / "db" / "schema.sql"
        copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

        conn = get_connection(db_copy)
        initialize_database(conn, schema_path)
        open_rows = get_open_operator_opportunities(conn)
        if not open_rows:
            raise RuntimeError("No open/planned operator opportunities available for smoke test.")
        opportunity_id = int(open_rows[0]["opportunity_id"])
        branch_id = int(open_rows[0]["branch_id"])
        promising_vehicles = get_promising_vehicles_for_branch(conn, branch_id)
        if not promising_vehicles:
            raise RuntimeError("No promising vehicles available for smoke test.")
        vehicle_id = int(promising_vehicles[0]["vehicle_id"])
        vehicle_opportunities = get_vehicle_operator_opportunities(conn, vehicle_id)
        if not vehicle_opportunities:
            raise RuntimeError("No opportunities for the promising vehicle.")
        queue_target = vehicle_opportunities[0]
        queue_opportunity_id = int(queue_target["opportunity_id"])
        queue_vehicle_part_id = int(queue_target["vehicle_part_id"])
        queue_part_name = str(queue_target["part_name"])
        # Start from a clean trip state so the trip-start assertion is meaningful
        # even if the snapshot already has a leftover active trip for this branch.
        existing_active_trip = get_active_operator_trip(conn, branch_id=branch_id)
        if existing_active_trip is not None:
            cancel_operator_trip(conn, int(existing_active_trip["id"]), notes="Smoke test reset.")
            conn.commit()
        before_feedback_count = conn.execute(
            "SELECT COUNT(*) AS count FROM field_feedback"
        ).fetchone()["count"]
        conn.execute(
            """
            UPDATE opportunities
            SET market_summary_json = ?
            WHERE id = ?
            """,
            (
                json.dumps(
                    {
                        "query": "2017 Nissan Sentra cluster bezel",
                        "sold_count": 3,
                        "median_sold_price": 89.99,
                        "average_sold_price": 91.49,
                        "min_sold_price": 79.99,
                        "max_sold_price": 104.5,
                        "selected_sold_comps": [
                            {
                                "title": "2017 Nissan Sentra OEM cluster bezel trim panel",
                                "url": "https://www.ebay.com/itm/test-comp-1",
                                "sold_price": 89.99,
                                "sold_date": "2026-06-20T00:00:00+00:00",
                                "condition": "Used",
                                "title_match_score": 0.91,
                            }
                        ],
                        "sample_titles": ["2017 Nissan Sentra OEM cluster bezel trim panel"],
                    }
                ),
                opportunity_id,
            ),
        )
        conn.commit()
        conn.close()

        app = create_app(
            db_path=db_copy,
            schema_path=schema_path,
            market_queue_sync=True,
            market_queue_processors={
                "discovery_opportunity": _fake_discovery_queue_processor,
                "vehicle_part": _fake_vehicle_part_queue_processor,
            },
        )
        client = app.test_client()

        home_response = client.get("/")
        branch_response = client.get(f"/branch/{branch_id}?view=opportunities")
        branch_catalogue_response = client.get(f"/branch/{branch_id}")
        branch_parts_response = client.get(f"/branch/{branch_id}?view=parts")
        vehicle_response = client.get(f"/vehicle/{vehicle_id}")
        queue_add_response = client.post(
            f"/vehicle/{vehicle_id}/research-queue/add",
            data={
                "request_kind": "discovery_opportunity",
                "opportunity_id": str(queue_opportunity_id),
                "vehicle_part_id": str(queue_vehicle_part_id),
                "part_name": queue_part_name,
                "next": f"/vehicle/{vehicle_id}",
            },
            follow_redirects=True,
        )
        queue_start_response = client.post(
            f"/vehicle/{vehicle_id}/research-queue/start",
            data={"next": f"/vehicle/{vehicle_id}"},
            follow_redirects=True,
        )
        remote_report_response = client.post(
            f"/vehicle/{vehicle_id}/check-part",
            data={
                "part_name": queue_part_name,
                "physically_there": "",
                "notes": "Remote report only.",
                "research": "",
                "next": f"/vehicle/{vehicle_id}",
            },
            follow_redirects=True,
        )
        detail_response = client.get(f"/opportunity/{opportunity_id}")
        trip_start_response = client.post(
            "/trip/start",
            data={"branch_id": str(branch_id)},
            follow_redirects=True,
        )

        conn = get_connection(db_copy)
        active_trip = get_active_operator_trip(conn, branch_id=branch_id)
        assert active_trip is not None, "Active trip was not created."
        trip_id = int(active_trip["id"])
        conn.close()

        trip_add_response = client.post(
            f"/trip/{trip_id}/add-opportunity/{opportunity_id}",
            data={"next": f"/trip/{trip_id}"},
            follow_redirects=True,
        )
        # Re-add via the vehicle page redirect target. add_opportunity_to_trip is
        # idempotent, so this exercises the vehicle-page add flow without changing
        # the trip's final item set.
        trip_add_from_vehicle_response = client.post(
            f"/trip/{trip_id}/add-opportunity/{opportunity_id}",
            data={"next": f"/vehicle/{vehicle_id}"},
            follow_redirects=True,
        )
        trip_status_response = client.post(
            f"/trip/{trip_id}/item/{opportunity_id}/status",
            data={"status": "skipped"},
            follow_redirects=True,
        )
        status_response = client.post(
            f"/opportunity/{opportunity_id}/status",
            data={
                "operator_status": "planned",
                "operator_notes": "Smoke test moved to planned.",
            },
            follow_redirects=True,
        )
        feedback_response = client.post(
            f"/opportunity/{opportunity_id}/feedback",
            data={
                "outcome": "found",
                "pull_difficulty": "4",
                "time_to_find_minutes": "2.5",
                "time_to_pull_minutes": "",
                "notes": "Smoke test feedback submission.",
                "failure_type": "none",
            },
            follow_redirects=True,
        )
        trip_complete_response = client.post(
            f"/trip/{trip_id}/complete",
            follow_redirects=True,
        )

        conn = get_connection(db_copy)
        after_feedback_count = conn.execute(
            "SELECT COUNT(*) AS count FROM field_feedback"
        ).fetchone()["count"]
        latest_feedback = conn.execute(
            """
            SELECT outcome, source, operator_notes
            FROM field_feedback
            WHERE opportunity_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (opportunity_id,),
        ).fetchone()
        latest_manual_check = conn.execute(
            """
            SELECT outcome, human_feedback_json, operator_notes
            FROM field_feedback
            WHERE vehicle_id = ?
              AND vehicle_part_id = ?
              AND human_feedback_json LIKE ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (vehicle_id, queue_vehicle_part_id, "%operator_web_manual_check%"),
        ).fetchone()
        updated_opportunity = get_operator_opportunity_by_id(conn, opportunity_id)
        trip_summary = get_operator_trip_summary(conn, trip_id)
        queue_items = list_market_research_queue_items(conn, vehicle_id=vehicle_id)
        default_visible_ids = {
            int(row["opportunity_id"])
            for row in get_open_operator_opportunities(conn, include_closed=False)
        }
        include_closed_ids = {
            int(row["opportunity_id"])
            for row in get_open_operator_opportunities(conn, include_closed=True)
        }
        conn.close()

        assert home_response.status_code == 200, home_response.status_code
        assert branch_response.status_code == 200, branch_response.status_code
        assert b"promising vehicles" in branch_response.data
        assert b"Inspect vehicle" in branch_response.data
        assert branch_catalogue_response.status_code == 200, branch_catalogue_response.status_code
        assert b"Open vehicle" in branch_catalogue_response.data  # catalogue default
        assert branch_parts_response.status_code == 200, branch_parts_response.status_code
        assert b"View details" in branch_parts_response.data
        assert vehicle_response.status_code == 200, vehicle_response.status_code
        assert b"High chance pulls" in vehicle_response.data
        assert b"Data to collect" in vehicle_response.data
        assert queue_add_response.status_code == 200, queue_add_response.status_code
        assert b"Added" in queue_add_response.data
        assert queue_start_response.status_code == 200, queue_start_response.status_code
        assert b"Processed the queued market research items." in queue_start_response.data
        assert b"Fake queued discovery research complete." in queue_start_response.data
        assert remote_report_response.status_code == 200, remote_report_response.status_code
        assert b"no search used" in remote_report_response.data
        assert trip_add_from_vehicle_response.status_code == 200, (
            trip_add_from_vehicle_response.status_code
        )
        assert b"Opportunity added to trip." in trip_add_from_vehicle_response.data
        assert b"High chance pulls" in trip_add_from_vehicle_response.data
        assert detail_response.status_code == 200, detail_response.status_code
        assert b"https://www.ebay.com/itm/test-comp-1" in detail_response.data
        assert trip_start_response.status_code == 200, trip_start_response.status_code
        assert trip_add_response.status_code == 200, trip_add_response.status_code
        assert trip_status_response.status_code == 200, trip_status_response.status_code
        assert status_response.status_code == 200, status_response.status_code
        assert feedback_response.status_code == 200, feedback_response.status_code
        assert trip_complete_response.status_code == 200, trip_complete_response.status_code
        assert b"Trip started." in trip_start_response.data
        assert b"Opportunity added to trip." in trip_add_response.data
        assert b"Trip item marked skipped." in trip_status_response.data
        assert b"Operator status updated to planned." in status_response.data
        assert b"Feedback saved." in feedback_response.data
        assert b"Trip completed." in trip_complete_response.data
        assert after_feedback_count == before_feedback_count + 2
        assert latest_feedback["outcome"] == "found"
        assert latest_feedback["source"] == "operator"
        assert updated_opportunity is not None
        assert updated_opportunity["operator_status"] == "checked"
        assert trip_summary is not None
        assert trip_summary["status"] == "completed"
        assert trip_summary["status_counts"]["checked"] == 1
        assert trip_summary["status_counts"]["skipped"] == 0
        assert queue_items, "Expected at least one market research queue item."
        assert queue_items[0]["status"] == "completed"
        assert queue_items[0]["result_message"] == "Fake queued discovery research complete."
        assert latest_manual_check is not None
        latest_manual_check_feedback = json.loads(latest_manual_check["human_feedback_json"])
        assert latest_manual_check["outcome"] == "unknown"
        assert latest_manual_check_feedback["physically_there"] is False
        assert latest_manual_check_feedback["entry_mode"] == "remote_research"
        assert opportunity_id not in default_visible_ids
        assert opportunity_id in include_closed_ids

        print("PASS")
        print(
            {
                "branch_id": branch_id,
                "trip_id": trip_id,
                "opportunity_id": opportunity_id,
                "feedback_count_before": before_feedback_count,
                "feedback_count_after": after_feedback_count,
                "queue_item_status": queue_items[0]["status"],
                "final_operator_status": updated_opportunity["operator_status"],
                "trip_status": trip_summary["status"],
                "trip_item_checked_count": trip_summary["status_counts"]["checked"],
            }
        )


if __name__ == "__main__":
    Main()
