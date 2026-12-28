"""Tests for the 'Check parts manually' vehicle inspection panel.

Mocked SoldComps + mocked LLM. No real searches, no real LLM calls.
"""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import agent.research.comp_filter as comp_filter  # noqa: E402
import agent.tools.tools as tools  # noqa: E402
from agent.research.manual import research_manual_vehicle_part_check  # noqa: E402
from db.connection import get_connection, initialize_database  # noqa: E402
from db.repositories import (  # noqa: E402
    create_manual_vehicle_part_check,
    get_vehicle_part_by_name,
    list_manual_vehicle_part_checks,
)
from operator_web.app import create_app  # noqa: E402


class MockFilterLLM:
    def Chat(self, messages):
        user = json.loads([m for m in messages if m["role"] == "user"][0]["content"])
        target = user["target_part"].lower()
        accepted, rejected = [], []
        for title in user["titles"]:
            lowered = title.lower()
            if any(w in lowered for w in ("clip", "bracket", "holder")) and not any(
                w in target for w in ("clip", "bracket", "holder")
            ):
                rejected.append({"title": title, "reason": "accessory"})
            else:
                accepted.append(title)
        return json.dumps(
            {"accepted_titles": accepted, "rejected_titles": rejected, "filter_notes": "mock", "confidence": 0.9}
        )


class CountingSearch:
    def __init__(self, visors=8, clips=0, price=120.0):
        self.calls = 0
        self.visors, self.clips, self.price = visors, clips, price

    def __call__(self, query):
        self.calls += 1
        items = [
            {"title": f"{query} Assembly OEM", "sold_price": self.price, "total_price": self.price + 5,
             "url": "u", "sold_date": "2025-05-01", "condition": "Used"}
            for _ in range(self.visors)
        ] + [
            {"title": f"{query} Clip Bracket Repair Kit", "sold_price": 6.0, "total_price": 8,
             "url": "u", "sold_date": "2025-05-01", "condition": "Used"}
            for _ in range(self.clips)
        ]
        prices = [i["sold_price"] for i in items]
        return {
            "query": query, "source": "mock", "sold_count": len(items),
            "median_sold_price": (sorted(prices)[len(prices) // 2] if prices else 0.0),
            "average_sold_price": (sum(prices) / len(prices) if prices else 0.0),
            "min_sold_price": min(prices) if prices else 0.0,
            "max_sold_price": max(prices) if prices else 0.0,
            "sample_titles": [], "sold_items": items,
        }


def _opp_count(db_copy, vehicle_id, vehicle_part_id):
    conn = get_connection(db_copy)
    count = conn.execute(
        "SELECT COUNT(*) AS c FROM opportunities WHERE vehicle_id = ? AND vehicle_part_id = ?",
        (vehicle_id, vehicle_part_id),
    ).fetchone()["c"]
    conn.close()
    return count


def test_check_without_research_creates_feedback_only(client, db_copy, search):
    search.calls = 0
    conn = get_connection(db_copy)
    vp = get_vehicle_part_by_name(conn, 1, "Glove Box Door")["vehicle_part_id"]
    conn.close()
    response = client.post(
        "/vehicle/1/check-part",
        data={"part_name": "Glove Box Door", "state": "found", "present": "on", "notes": "clean", "next": "/vehicle/1"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert search.calls == 0, "Saving without research must not search."
    conn = get_connection(db_copy)
    fb = conn.execute(
        "SELECT outcome, source, opportunity_id FROM field_feedback WHERE vehicle_id=1 AND part_name='Glove Box Door' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert fb is not None and fb["outcome"] == "found" and fb["source"] == "operator"
    assert fb["opportunity_id"] is None
    assert _opp_count(db_copy, 1, vp) == 0, "No opportunity should be created without research."


def test_check_with_research_one_search_and_links(client, db_copy, search):
    search.calls = 0
    conn = get_connection(db_copy)
    vp = get_vehicle_part_by_name(conn, 1, "Sun Visor")["vehicle_part_id"]
    conn.close()
    response = client.post(
        "/vehicle/1/check-part",
        data={"part_name": "Sun Visor", "state": "found", "present": "on", "research": "on", "oem": "AB123", "next": "/vehicle/1"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert search.calls == 1, f"Research must use exactly one search, used {search.calls}"
    conn = get_connection(db_copy)
    fb = conn.execute(
        "SELECT opportunity_id FROM field_feedback WHERE vehicle_id=1 AND part_name='Sun Visor' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert fb["opportunity_id"] is not None, "Feedback should be linked to the resulting opportunity."
    assert _opp_count(db_copy, 1, vp) == 1


def test_vehicle_page_renders_manual_checks(client):
    page = client.get("/vehicle/1").data
    assert b"Check parts manually" in page
    assert b"Manually checked parts" in page  # rows from earlier tests
    assert b"Research market? (1 search)" in page


def test_useful_result_creates_and_links_opportunity(db_copy):
    conn = get_connection(db_copy)
    check = create_manual_vehicle_part_check(conn, 3, part_name="Sun Visor", present=True, state="found")
    conn.commit()
    strong = CountingSearch(visors=10, clips=2, price=120.0)
    result = research_manual_vehicle_part_check(
        conn, 3, check["vehicle_part_id"], feedback_id=check["feedback_id"],
        max_searches=1, search_fn=strong, llm=MockFilterLLM(),
    )
    conn.commit()
    checks = list_manual_vehicle_part_checks(conn, 3)
    row = conn.execute(
        "SELECT evidence_status, opportunity_lane FROM opportunities WHERE id=?", (result["opportunity_id"],)
    ).fetchone()
    conn.close()
    assert strong.calls == 1 and result["validated"] is True
    assert result["accepted_count"] == 10 and result["rejected_count"] == 2
    assert row["evidence_status"] in {"confirmed", "promising_experiment"}
    assert row["opportunity_lane"] == "explore"
    linked = [c for c in checks if c["part_name"] == "Sun Visor"]
    assert linked and linked[0]["opportunity_id"] == result["opportunity_id"]
    assert linked[0]["researched"] is True


def test_noisy_result_no_buy_recommendation(db_copy):
    conn = get_connection(db_copy)
    check = create_manual_vehicle_part_check(conn, 2, part_name="Sun Visor", present=True, state="found")
    conn.commit()
    noisy = CountingSearch(visors=1, clips=9, price=90.0)
    result = research_manual_vehicle_part_check(
        conn, 2, check["vehicle_part_id"], feedback_id=check["feedback_id"],
        max_searches=1, search_fn=noisy, llm=MockFilterLLM(),
    )
    conn.commit()
    row = conn.execute(
        "SELECT evidence_status, opportunity_type, opportunity_lane FROM opportunities WHERE id=?",
        (result["opportunity_id"],),
    ).fetchone()
    conn.close()
    assert noisy.calls == 1
    assert result["accepted_count"] == 1 and result["rejected_count"] == 9
    assert result["validated"] is False
    assert row["evidence_status"] != "confirmed", "Noisy comps must not confirm a buy."
    assert row["opportunity_lane"] == "explore"


def Main() -> None:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        db_copy = Path(tmp_dir) / "base.db"
        schema_path = SOURCE_ROOT / "db" / "schema.sql"
        copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

        original_db_path = tools.DEFAULT_DB_PATH
        original_search = tools.search_market
        original_llm = comp_filter._maybe_default_llm
        tools.DEFAULT_DB_PATH = db_copy
        comp_filter._maybe_default_llm = lambda: MockFilterLLM()
        search = CountingSearch()
        tools.search_market = search
        try:
            conn = get_connection(db_copy)
            initialize_database(conn, schema_path)
            conn.close()

            app = create_app(db_path=db_copy, schema_path=schema_path)
            client = app.test_client()

            test_check_without_research_creates_feedback_only(client, db_copy, search)
            test_check_with_research_one_search_and_links(client, db_copy, search)
            test_vehicle_page_renders_manual_checks(client)
            test_useful_result_creates_and_links_opportunity(db_copy)
            test_noisy_result_no_buy_recommendation(db_copy)

            print("PASS")
        finally:
            tools.DEFAULT_DB_PATH = original_db_path
            tools.search_market = original_search
            comp_filter._maybe_default_llm = original_llm


if __name__ == "__main__":
    Main()
