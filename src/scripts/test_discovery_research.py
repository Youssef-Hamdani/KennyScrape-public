"""Tests for operator-triggered market validation of discovery targets.

No real sold-comps searches: the search function is mocked everywhere.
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
from db.connection import get_connection, initialize_database  # noqa: E402
from operator_web.app import create_app  # noqa: E402


class CountingSearch:
    """Mock sold-comps search that records how many times it was called."""

    def __init__(self, sold_items):
        self.calls = 0
        self._sold_items = sold_items

    def __call__(self, query):
        self.calls += 1
        prices = [item["sold_price"] for item in self._sold_items]
        return {
            "query": query,
            "source": "mock_sold_comps",
            "sold_count": len(prices),
            "median_sold_price": (sorted(prices)[len(prices) // 2] if prices else 0.0),
            "average_sold_price": (sum(prices) / len(prices) if prices else 0.0),
            "min_sold_price": (min(prices) if prices else 0.0),
            "max_sold_price": (max(prices) if prices else 0.0),
            "sample_titles": [item["title"] for item in self._sold_items[:5]],
            "sold_items": self._sold_items,
        }


def _strong_items(make, model, part_name, n=8, price=90.0):
    title = f"{make} {model} {part_name} OEM"
    return [
        {
            "title": title,
            "sold_price": price,
            "total_price": price + 5,
            "url": f"https://example/{i}",
            "sold_date": "2025-05-01",
            "condition": "Used",
        }
        for i in range(n)
    ]


def _discovery_opp(conn):
    return conn.execute(
        """
        SELECT o.id, o.part_name, o.vehicle_id, v.make, v.model
        FROM opportunities o JOIN vehicles v ON v.id = o.vehicle_id
        WHERE o.opportunity_type = 'discovery'
        ORDER BY o.id
        """
    ).fetchall()


def _snapshot(conn):
    return {
        r["id"]: (round(r["score"] or 0, 4), r["evidence_status"], r["opportunity_type"])
        for r in conn.execute(
            "SELECT id, score, evidence_status, opportunity_type FROM opportunities"
        ).fetchall()
    }


# Strong market promotes one discovery target to validated explore, touching only it.
def test_validated_and_isolated(conn, make, model, opp):
    before = _snapshot(conn)
    search = CountingSearch(_strong_items(make, model, opp["part_name"]))
    result = research_discovery_opportunity(conn, opp["id"], max_searches=1, search_fn=search)
    conn.commit()

    assert result["ok"] is True, result
    assert search.calls == 1, f"Exactly one search expected, got {search.calls}"
    assert result["searches_used"] == 1, result
    assert result["validated"] is True, result

    row = conn.execute(
        "SELECT opportunity_lane, opportunity_type, evidence_status, score, scoring_trace_json "
        "FROM opportunities WHERE id = ?",
        (opp["id"],),
    ).fetchone()
    assert row["opportunity_lane"] == "explore", "Must NOT auto-promote to exploit."
    assert row["evidence_status"] in {"confirmed", "promising_experiment"}, dict(row)
    assert row["opportunity_type"] in {"validated", "experiment"}, dict(row)
    trace = json.loads(row["scoring_trace_json"])
    assert trace["market_validated"] is True
    assert trace["is_discovery"] is False
    assert trace.get("originated_as_discovery") is True

    after = _snapshot(conn)
    changed = [oid for oid in before if before[oid] != after.get(oid)]
    assert changed == [opp["id"]], f"Only the researched opp should change, changed={changed}"


# A no-result search must NOT become a buy recommendation; stays a discovery target.
def test_no_market_stays_discovery(conn, opp):
    before_score = conn.execute(
        "SELECT score FROM opportunities WHERE id = ?", (opp["id"],)
    ).fetchone()["score"]
    search = CountingSearch([])  # zero sold items
    result = research_discovery_opportunity(conn, opp["id"], max_searches=1, search_fn=search)
    conn.commit()

    assert result["ok"] is True and result["validated"] is False, result
    assert search.calls == 1
    row = conn.execute(
        "SELECT opportunity_lane, opportunity_type, evidence_status, score FROM opportunities WHERE id = ?",
        (opp["id"],),
    ).fetchone()
    assert row["opportunity_type"] == "discovery"
    assert row["evidence_status"] == "no_data_but_plausible"
    assert row["opportunity_lane"] == "explore"
    assert (row["score"] or 0) <= 0.30, "No-market research must keep buy score low."
    assert round(row["score"] or 0, 4) == round(before_score or 0, 4), "Buy score unchanged."


# A non-discovery / confirmed opportunity cannot be researched and spends no search.
def test_ineligible_opportunity_uses_no_search(conn):
    confirmed = conn.execute(
        "SELECT id FROM opportunities WHERE evidence_status = 'confirmed' ORDER BY id LIMIT 1"
    ).fetchone()
    search = CountingSearch(_strong_items("x", "y", "z"))
    result = research_discovery_opportunity(conn, confirmed["id"], max_searches=1, search_fn=search)
    assert result["ok"] is False, result
    assert search.calls == 0, "No search should run for ineligible opportunities."
    assert result["searches_used"] == 0


# The web route runs exactly one (mocked) search and updates only that opportunity.
def test_web_route(db_copy, schema_path, opp, make, model):
    search = CountingSearch(_strong_items(make, model, opp["part_name"]))
    original_search_market = tools.search_market
    tools.search_market = search
    try:
        app = create_app(db_path=db_copy, schema_path=schema_path)
        client = app.test_client()
        response = client.post(
            f"/opportunity/{opp['id']}/research-market",
            data={"next": f"/vehicle/{opp['vehicle_id']}"},
            follow_redirects=True,
        )
        assert response.status_code == 200, response.status_code
        assert b"searches used" in response.data or b"Market validated" in response.data
        assert search.calls == 1, f"Route must run exactly one search, got {search.calls}"
    finally:
        tools.search_market = original_search_market

    conn = get_connection(db_copy)
    row = conn.execute(
        "SELECT evidence_status, opportunity_lane FROM opportunities WHERE id = ?",
        (opp["id"],),
    ).fetchone()
    conn.close()
    assert row["evidence_status"] in {"confirmed", "promising_experiment"}
    assert row["opportunity_lane"] == "explore"


def Main() -> None:
    with TemporaryDirectory() as tmp_dir:
        db_copy = Path(tmp_dir) / "base.db"
        schema_path = SOURCE_ROOT / "db" / "schema.sql"
        copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

        original_db_path = tools.DEFAULT_DB_PATH
        tools.DEFAULT_DB_PATH = db_copy
        try:
            conn = get_connection(db_copy)
            initialize_database(conn, schema_path)
            opps = _discovery_opp(conn)
            if len(opps) < 3:
                raise RuntimeError("Need at least 3 discovery opportunities for the test.")
            make, model = opps[0]["make"], opps[0]["model"]

            test_validated_and_isolated(conn, make, model, opps[0])
            test_no_market_stays_discovery(conn, opps[1])
            test_ineligible_opportunity_uses_no_search(conn)
            conn.close()

            # Web route exercised against a third discovery target.
            test_web_route(db_copy, schema_path, opps[2], make, model)
        finally:
            tools.DEFAULT_DB_PATH = original_db_path

    print("PASS")


if __name__ == "__main__":
    Main()
