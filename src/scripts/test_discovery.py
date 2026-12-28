"""Discovery layer tests. No LLM calls, no sold-comps searches, no network."""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.opportunities.discovery import (  # noqa: E402
    build_discovery_candidates,
    compute_discovery_priority,
)
from agent.opportunities.scoring import score_market_opportunity  # noqa: E402
from processing.part_catalog import infer_default_relevance  # noqa: E402


VEHICLE = {"make": "nissan", "model": "sentra", "year": 2017}


def _part(name, yard=20.0, core=0.0, vp_id=0):
    return {"vehicle_part_id": vp_id, "part_name": name, "yard_price": yard, "core_price": core}


def _discovery(name, yard=20.0):
    part = _part(name, yard)
    return compute_discovery_priority(VEHICLE, part, infer_default_relevance(name))


# Headliner: appears as discovery target, bulky/fragile -> inspect tier, low buy.
def test_pure_discovery_priority():
    headliner = _discovery("Headliner", 29.49)
    assert headliner["discovery_tier"] in {"medium", "high"}, headliner
    assert "bulky_fragile" in headliner["discovery_tags"], headliner
    assert headliner["discovery_tier"] != "high", "Bulky headliner must not be auto-high."

    # Steering wheel / glove box / sun visor / console appear as discovery targets.
    for name, price in [
        ("Steering Wheel (no airbag)", 28.49),
        ("Glove Box Door", 20.99),
        ("Sun Visor", 13.99),
        ("Console - Center Console with Lid", 29.99),
    ]:
        result = _discovery(name, price)
        assert result["discovery_tier"] in {"medium", "high"}, (name, result)

    # Catalog winners are NOT discovery targets.
    for name in ["Headlight (each)", "Alternator", "Starter"]:
        assert _discovery(name)["discovery_tier"] == "none", name

    # Safety/legal parts stay irrelevant.
    assert _discovery("Air Bag (not available in Quebec)")["discovery_tier"] == "none"
    assert _discovery("Seat Belt - Latch (male part)")["discovery_tier"] == "none"


def test_build_discovery_candidates_curated_and_capped():
    parts = [
        _part("Headliner", 29.49, vp_id=1),
        _part("Steering Wheel (no airbag)", 28.49, vp_id=2),
        _part("Glove Box Door", 20.99, vp_id=3),
        _part("Sun Visor", 13.99, vp_id=4),
        _part("Console - Center Console with Lid", 29.99, vp_id=5),
        _part("Cup Holder", 9.99, vp_id=6),
        _part("Headlight (each)", 50.79, vp_id=7),
        _part("Alternator", 63.79, vp_id=8),
        _part("Air Bag (not available in Quebec)", 64.99, vp_id=9),
    ]
    vehicle_summary = {**VEHICLE, "vehicle_id": 1, "parts": parts}
    candidates = build_discovery_candidates(vehicle_summary, max_total=10, per_category=3)
    names = {c["part_name"] for c in candidates}

    # Only interior discovery parts are eligible here; winners/safety never are.
    assert "Headlight (each)" not in names
    assert "Alternator" not in names
    assert "Air Bag (not available in Quebec)" not in names
    # Several interior discovery targets are surfaced.
    assert names & {
        "Steering Wheel (no airbag)",
        "Glove Box Door",
        "Sun Visor",
        "Cup Holder",
    }, names
    # Per-category cap is respected (6 interior parts -> at most 3 surfaced).
    interior = [c for c in candidates if c["primary_category"] == "interior"]
    assert len(interior) <= 3, interior
    # Compact/cheap parts sort ahead of bulky ones (headliner/console are bulky-last).
    assert all(not c["is_bulky"] for c in interior), interior

    # Bulky parts CAN surface as discovery targets when not crowded out.
    small_vehicle = {
        **VEHICLE,
        "vehicle_id": 1,
        "parts": [
            _part("Headliner", 29.49, vp_id=1),
            _part("Headlight (each)", 50.79, vp_id=2),
            _part("Alternator", 63.79, vp_id=3),
        ],
    }
    small_names = {c["part_name"] for c in build_discovery_candidates(small_vehicle)}
    assert "Headliner" in small_names, small_names


# A confirmed strong market summary should yield a solid buy score (exploit-worthy).
def test_headlight_still_exploit_when_market_confirms():
    market_summary = {
        "sold_count": 30,
        "median_sold_price": 120.0,
        "average_sold_price": 122.0,
        "max_sold_price": 160.0,
        "market_liquidity_signal": 0.9,
        "confidence_penalty": 0.0,
        "evidence_status": "confirmed",
    }
    part = _part("Headlight (each)", 50.79)
    history = {"times_sold": 0, "times_pulled": 0, "average_profit": 0.0, "times_seen": 0}
    result = score_market_opportunity(part, history, market_summary, triage_score=0.46)
    assert result["score"] >= 0.45, result
    assert result["estimated_net_profit"] > 0, result


def test_db_pipeline_discovery(tmp_dir):
    import agent.tools.tools as tools

    db_copy = Path(tmp_dir) / "base.db"
    schema_path = SOURCE_ROOT / "db" / "schema.sql"
    copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

    from db.connection import get_connection, initialize_database

    original_db_path = tools.DEFAULT_DB_PATH
    tools.DEFAULT_DB_PATH = db_copy
    try:
        conn = get_connection(db_copy)
        initialize_database(conn, schema_path)
        vehicle_row = conn.execute(
            """
            SELECT v.id AS vehicle_id, vp.id AS vehicle_part_id
            FROM vehicles v
            JOIN vehicle_parts vp ON vp.vehicle_id = v.id
            ORDER BY v.id
            LIMIT 1
            """
        ).fetchone()
        vehicle_id = int(vehicle_row["vehicle_id"])
        exploit_vehicle_part_id = int(vehicle_row["vehicle_part_id"])

        # Insert a confirmed exploit opportunity (as if the market confirmed a headlight).
        conn.execute(
            """
            INSERT INTO opportunities (
                vehicle_part_id, vehicle_id, part_name, score, reason,
                opportunity_lane, opportunity_type, evidence_status,
                source, data_origin, status,
                estimated_net_profit, confidence, urgency_score, operator_status
            )
            VALUES (?, ?, 'Headlight (each)', 0.62, 'confirmed market',
                    'exploit', 'validated', 'confirmed',
                    'ai', 'pipeline', 'candidate', 95.0, 0.6, 0.62, 'open')
            """,
            (exploit_vehicle_part_id, vehicle_id),
        )
        conn.commit()
        conn.close()

        from pipelines.opportunity_pipeline import OpportunityPipeline
        from agent.tools.tools import get_vehicle_parts

        vehicle_summary = get_vehicle_parts(vehicle_id)
        discovery_candidates = build_discovery_candidates(vehicle_summary)
        assert discovery_candidates, "Vehicle should yield discovery candidates."
        triage_output = {
            "vehicle_id": vehicle_id,
            "triage_decision": "research",
            "discovery_candidate_parts": discovery_candidates,
        }

        pipeline = OpportunityPipeline()
        discovery_results = pipeline._save_discovery_opportunities(
            vehicle_summary, triage_output, already_saved_part_ids={exploit_vehicle_part_id}
        )
        assert discovery_results, "Discovery pass should save opportunities."

        conn = get_connection(db_copy)
        discovery_rows = conn.execute(
            """
            SELECT part_name, opportunity_lane, opportunity_type, evidence_status,
                   score, urgency_score, source, data_origin
            FROM opportunities
            WHERE opportunity_type = 'discovery' AND vehicle_id = ?
            """,
            (vehicle_id,),
        ).fetchall()
        exploit_row = conn.execute(
            "SELECT opportunity_lane, score FROM opportunities "
            "WHERE part_name = 'Headlight (each)' AND vehicle_id = ?",
            (vehicle_id,),
        ).fetchone()
        conn.close()

        assert discovery_rows, "Discovery opportunities should be persisted."
        for row in discovery_rows:
            assert row["opportunity_lane"] == "explore", dict(row)
            assert row["evidence_status"] == "no_data_but_plausible", dict(row)
            assert row["score"] <= 0.30, dict(row)  # buy score stays low
            assert row["data_origin"] == "pipeline", dict(row)
        # Discovery must NOT replace the exploit opportunity.
        assert exploit_row is not None, "Exploit opportunity must survive the discovery pass."
        assert exploit_row["opportunity_lane"] == "exploit"

        # Web page renders both sections with the right cards.
        from operator_web.app import create_app

        app = create_app(db_path=db_copy, schema_path=schema_path)
        client = app.test_client()
        page = client.get(f"/vehicle/{vehicle_id}")
        assert page.status_code == 200, page.status_code
        assert b"High chance pulls" in page.data
        assert b"Discovery targets" in page.data
        assert b"Headlight (each)" in page.data
        assert b"Inspect, don" in page.data  # discovery banner ("Inspect, don't buy yet")

        return {
            "vehicle_id": vehicle_id,
            "discovery_saved": len(discovery_rows),
            "exploit_preserved": exploit_row["opportunity_lane"] == "exploit",
        }
    finally:
        tools.DEFAULT_DB_PATH = original_db_path


def Main() -> None:
    test_pure_discovery_priority()
    test_build_discovery_candidates_curated_and_capped()
    test_headlight_still_exploit_when_market_confirms()
    with TemporaryDirectory() as tmp_dir:
        db_summary = test_db_pipeline_discovery(tmp_dir)
    print("PASS")
    print(db_summary)


if __name__ == "__main__":
    Main()
