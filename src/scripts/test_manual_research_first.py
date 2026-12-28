"""Tests for the manual-research-first operator workflow.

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
from agent.research.comp_filter import filter_sold_comp_titles_with_llm  # noqa: E402
from agent.research.manual import research_vehicle_part  # noqa: E402
from db.connection import get_connection, initialize_database  # noqa: E402
from db.repositories import get_vehicle_part_by_name  # noqa: E402
from operator_web.app import create_app  # noqa: E402


class MockFilterLLM:
    """Mocked LLM: rejects clip/bracket/holder unless the target is that accessory."""

    def Chat(self, messages):
        user = json.loads([m for m in messages if m["role"] == "user"][0]["content"])
        titles = user["titles"]
        target = user["target_part"].lower()
        accepted, rejected = [], []
        for title in titles:
            lowered = title.lower()
            if any(w in lowered for w in ("clip", "bracket", "holder")) and not any(
                w in target for w in ("clip", "bracket", "holder")
            ):
                rejected.append({"title": title, "reason": "accessory/sub-component"})
            else:
                accepted.append(title)
        return json.dumps(
            {"accepted_titles": accepted, "rejected_titles": rejected, "filter_notes": "mock", "confidence": 0.9}
        )


class CountingSearch:
    def __init__(self, visors=6, clips=0, price=45.0):
        self.calls = 0
        self.visors = visors
        self.clips = clips
        self.price = price

    def __call__(self, query):
        self.calls += 1
        # Titles derive from the query so they match the vehicle's make/model;
        # clip/bracket variants are the noise the LLM filter should remove.
        items = [
            {"title": f"{query} Assembly OEM", "sold_price": self.price,
             "total_price": self.price + 5, "url": "u", "sold_date": "2025-05-01", "condition": "Used"}
            for _ in range(self.visors)
        ] + [
            {"title": f"{query} Clip Bracket Repair Kit", "sold_price": 6.0,
             "total_price": 8, "url": "u", "sold_date": "2025-05-01", "condition": "Used"}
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


def test_llm_rejects_accessories_for_full_part():
    titles = [
        "2003 Honda Accord Sun Visor Left OEM",
        "Sun Visor Clip Retainer",
        "Sun Visor Mounting Bracket",
        "Sun Visor Holder Hook",
        "Honda Sun Visor Assembly Grey",
    ]
    result = filter_sold_comp_titles_with_llm("Honda Accord Sun Visor", "Sun Visor", {}, titles, llm=MockFilterLLM())
    assert "2003 Honda Accord Sun Visor Left OEM" in result["accepted_titles"]
    assert "Honda Sun Visor Assembly Grey" in result["accepted_titles"]
    rejected = {r["title"] for r in result["rejected_titles"]}
    assert "Sun Visor Clip Retainer" in rejected
    assert "Sun Visor Mounting Bracket" in rejected
    assert "Sun Visor Holder Hook" in rejected
    assert result["accepted_count"] == 2 and result["rejected_count"] == 3


def test_pages_load_without_searches(client, search, branch_id):
    search.calls = 0
    assert client.get("/vehicles").status_code == 200
    assert client.get("/vehicles?sort=opportunities").status_code == 200
    assert client.get(f"/branch/{branch_id}").status_code == 200
    assert client.get("/vehicle/1").status_code == 200
    assert client.get("/vehicle/292").status_code == 200
    assert search.calls == 0, f"Page loads must not spend searches, used {search.calls}"


def test_branch_catalogue_includes_zero_opportunity_vehicles(client, branch_id):
    page = client.get(f"/branch/{branch_id}").data
    assert b"Open vehicle" in page
    assert page.count(b"Open vehicle") > 1, "Catalogue should list many vehicles"
    assert b"researched: 0" in page, "Zero-opportunity vehicles must be shown"


def test_generate_candidates_uses_no_searches(client, search):
    search.calls = 0
    response = client.post("/vehicle/1/generate-candidates", data={"next": "/vehicle/1"}, follow_redirects=True)
    assert response.status_code == 200
    assert search.calls == 0, "generate-candidates must not spend searches"
    assert b"discovery target" in response.data


def test_add_custom_part_saves_field_note(client, db_copy):
    response = client.post(
        "/vehicle/1/add-part",
        data={"part_name": "Glove Box Door", "outcome": "found", "notes": "present, clean", "oem": "ZZ-9", "next": "/vehicle/1"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    conn = get_connection(db_copy)
    row = conn.execute(
        "SELECT outcome, part_name, operator_notes FROM field_feedback WHERE vehicle_id = 1 AND part_name = 'Glove Box Door' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert row is not None and row["outcome"] == "found"


def test_research_part_route_one_search(client, search):
    search.calls = 0
    response = client.post(
        "/vehicle/1/research-part",
        data={"part_name": "Sun Visor", "next": "/vehicle/1"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert search.calls == 1, f"research-part must use exactly one search, used {search.calls}"


def test_too_many_rejections_prevents_confirmed(db_copy):
    conn = get_connection(db_copy)
    vehicle_part_id = get_vehicle_part_by_name(conn, 2, "Sun Visor")["vehicle_part_id"]
    # 1 real visor, 9 clips/brackets -> LLM rejects 9 -> accepted_count 1 (< 3).
    noisy = CountingSearch(visors=1, clips=9, price=80.0)
    result = research_vehicle_part(
        conn, 2, vehicle_part_id, max_searches=1, search_fn=noisy, llm=MockFilterLLM()
    )
    conn.commit()
    row = conn.execute(
        "SELECT evidence_status, opportunity_lane FROM opportunities WHERE id = ?",
        (result["opportunity_id"],),
    ).fetchone()
    conn.close()
    assert noisy.calls == 1
    assert result["accepted_count"] == 1 and result["rejected_count"] == 9
    assert row["evidence_status"] != "confirmed", "Too many rejected comps must not confirm."
    assert row["opportunity_lane"] == "explore", "Never auto-promote to exploit."


def test_accepted_comps_create_validated(db_copy):
    conn = get_connection(db_copy)
    vehicle_part_id = get_vehicle_part_by_name(conn, 3, "Sun Visor")["vehicle_part_id"]
    strong = CountingSearch(visors=10, clips=2, price=120.0)
    result = research_vehicle_part(
        conn, 3, vehicle_part_id, max_searches=1, search_fn=strong, llm=MockFilterLLM()
    )
    conn.commit()
    row = conn.execute(
        "SELECT evidence_status, opportunity_type, opportunity_lane, scoring_trace_json FROM opportunities WHERE id = ?",
        (result["opportunity_id"],),
    ).fetchone()
    conn.close()
    assert strong.calls == 1
    assert result["validated"] is True, result
    assert result["accepted_count"] == 10 and result["rejected_count"] == 2
    assert row["evidence_status"] in {"confirmed", "promising_experiment"}
    assert row["opportunity_lane"] == "explore"
    trace = json.loads(row["scoring_trace_json"])
    assert trace["market_validated"] is True
    assert trace["market_research_reason"] == "manual_part_research"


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
            branch_id = conn.execute("SELECT branch_id FROM vehicles WHERE branch_id IS NOT NULL LIMIT 1").fetchone()["branch_id"]
            conn.close()

            app = create_app(db_path=db_copy, schema_path=schema_path)
            client = app.test_client()

            test_llm_rejects_accessories_for_full_part()
            test_pages_load_without_searches(client, search, branch_id)
            test_branch_catalogue_includes_zero_opportunity_vehicles(client, branch_id)
            test_generate_candidates_uses_no_searches(client, search)
            test_add_custom_part_saves_field_note(client, db_copy)
            test_research_part_route_one_search(client, search)
            test_too_many_rejections_prevents_confirmed(db_copy)
            test_accepted_comps_create_validated(db_copy)

            print("PASS")
        finally:
            tools.DEFAULT_DB_PATH = original_db_path
            tools.search_market = original_search
            comp_filter._maybe_default_llm = original_llm


if __name__ == "__main__":
    Main()
