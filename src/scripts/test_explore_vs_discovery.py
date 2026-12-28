"""Prove explore candidates ARE market-researched and only discovery bypasses it.

No real sold-comps: tools.search_market is mocked. No LLM (deterministic agents).
"""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import agent.tools.tools as tools  # noqa: E402
from agent.research.discovery import research_discovery_opportunity  # noqa: E402
from pipelines.opportunity_pipeline import OpportunityPipeline  # noqa: E402
from db.connection import get_connection, initialize_database  # noqa: E402


class RawSearch:
    """Mock of tools.search_market: counts calls, returns a strong canned result."""

    def __init__(self):
        self.calls = 0
        self.queries = []

    def __call__(self, query):
        self.calls += 1
        self.queries.append(query)
        items = [
            {
                "title": f"{query} OEM",
                "sold_price": 90.0,
                "total_price": 95.0,
                "url": f"https://example/{i}",
                "sold_date": "2025-05-01",
                "condition": "Used",
            }
            for i in range(8)
        ]
        return {
            "query": query,
            "source": "mock_sold_comps",
            "sold_count": len(items),
            "median_sold_price": 90.0,
            "average_sold_price": 90.0,
            "min_sold_price": 90.0,
            "max_sold_price": 90.0,
            "sample_titles": [f"{query} OEM"],
            "sold_items": items,
        }


# Find a vehicle whose deterministic triage decides to research.
#
# Runs triage with NO outer connection open (triage opens its own writing
# connections, so an overlapping handle would lock the SQLite file).
def _pick_research_vehicle(db_copy) -> int:
    from agent.workflows.triage import TriageAgent

    conn = get_connection(db_copy)
    try:
        vehicle_ids = [
            row["vehicle_id"]
            for row in conn.execute(
                "SELECT DISTINCT vehicle_id FROM vehicle_parts ORDER BY vehicle_id LIMIT 40"
            ).fetchall()
        ]
    finally:
        conn.close()

    agent = TriageAgent()
    for vehicle_id in vehicle_ids:
        output = agent.Run(vehicle_id)
        if output["triage_decision"] == "research" and output["candidate_parts"]:
            return vehicle_id
    raise RuntimeError("No vehicle triaged to research.")


def Main() -> None:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        db_copy = Path(tmp_dir) / "base.db"
        schema_path = SOURCE_ROOT / "db" / "schema.sql"
        copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

        original_db_path = tools.DEFAULT_DB_PATH
        original_search = tools.search_market
        tools.DEFAULT_DB_PATH = db_copy
        try:
            conn = get_connection(db_copy)
            initialize_database(conn, schema_path)
            conn.execute("DELETE FROM opportunities")  # clean slate
            conn.commit()
            conn.close()
            vehicle_id = _pick_research_vehicle(db_copy)

            search = RawSearch()
            tools.search_market = search
            result = OpportunityPipeline().Run(vehicle_id)

            candidate_parts = result["triage_output"]["candidate_parts"]
            lanes = {c.get("opportunity_lane", c.get("candidate_strategy")) for c in candidate_parts}
            discovery_results = result.get("discovery_results", [])

            # --- market was called once per triage candidate, and NOT for discovery ---
            assert search.calls == len(candidate_parts), (
                f"Expected one market search per triage candidate ({len(candidate_parts)}), "
                f"got {search.calls}. Discovery targets must not add searches."
            )
            assert "explore" in lanes, f"Test needs an explore candidate; lanes={lanes}"
            assert "exploit" in lanes, f"Test needs an exploit candidate; lanes={lanes}"
            assert discovery_results, "Discovery targets should still be saved (no market)."

            # --- inspect saved traces ---
            conn = get_connection(db_copy)
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, part_name, opportunity_lane, opportunity_type, evidence_status,
                           scoring_trace_json
                    FROM opportunities WHERE vehicle_id = ?
                    """,
                    (vehicle_id,),
                ).fetchall()
            ]
            conn.close()

            normal = []
            discovery = []
            for row in rows:
                trace = json.loads(row["scoring_trace_json"] or "{}")
                row["_trace"] = trace
                if trace.get("originated_as_discovery") or row["opportunity_type"] == "discovery":
                    discovery.append(row)
                else:
                    normal.append(row)

            # Normal candidates (exploit AND explore) were market-researched.
            assert normal, "Expected market-researched normal opportunities."
            for row in normal:
                trace = row["_trace"]
                assert trace.get("market_researched") is True, row
                assert trace.get("originated_as_discovery") is False, row
                assert trace.get("market_research_reason") == "triage_candidate", row
                assert row["evidence_status"] not in (None, ""), row

            explore_market = [
                row for row in normal if row["opportunity_lane"] == "explore"
            ]
            assert explore_market, "A normal EXPLORE opportunity must be market-researched."
            for row in explore_market:
                assert row["evidence_status"] == "confirmed", (
                    "Explore evidence must come from market results, "
                    f"not no_data_but_plausible by default: {row}"
                )

            # Discovery targets bypassed market and stay no_data_but_plausible.
            assert discovery, "Expected discovery targets."
            for row in discovery:
                trace = row["_trace"]
                assert trace.get("market_researched") is False, row
                assert trace.get("originated_as_discovery") is True, row
                assert trace.get("market_research_reason") == "skipped_discovery_target", row
                assert row["evidence_status"] == "no_data_but_plausible", row
                assert trace.get("candidate_source") == "discovery", row

            # --- manual research of a discovery target uses exactly one search ---
            manual_search = RawSearch()
            discovery_id = discovery[0]["id"]
            conn = get_connection(db_copy)
            research_result = research_discovery_opportunity(
                conn, discovery_id, max_searches=1, search_fn=manual_search
            )
            conn.commit()
            researched_row = conn.execute(
                "SELECT evidence_status, opportunity_lane, scoring_trace_json FROM opportunities WHERE id = ?",
                (discovery_id,),
            ).fetchone()
            conn.close()

            assert research_result["ok"] and research_result["searches_used"] == 1, research_result
            assert manual_search.calls == 1, f"Manual research must call exactly one search, got {manual_search.calls}"
            researched_trace = json.loads(researched_row["scoring_trace_json"])
            assert researched_trace.get("market_research_reason") == "manual_discovery_research", researched_trace
            assert researched_row["opportunity_lane"] == "explore", "Manual research never auto-exploits."

            print("PASS")
            print(
                {
                    "vehicle_id": vehicle_id,
                    "triage_candidates": len(candidate_parts),
                    "lanes": sorted(lanes),
                    "market_searches_for_candidates": search.calls,
                    "normal_saved": len(normal),
                    "discovery_saved": len(discovery),
                    "manual_research_searches": manual_search.calls,
                }
            )
        finally:
            tools.DEFAULT_DB_PATH = original_db_path
            tools.search_market = original_search


if __name__ == "__main__":
    Main()
