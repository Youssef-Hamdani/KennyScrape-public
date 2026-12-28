"""RockAuto catalog adapter tests. Fixtures only - NO live network, ever."""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import json
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from agent.catalog.intel import build_market_query, catalog_rows_to_payloads  # noqa: E402
from agent.catalog.rockauto_lookup import list_catalog_parts, lookup_and_store_part  # noqa: E402
from catalog_sources.rockauto import CATALOG_API_URL, RockAutoCatalogSource  # noqa: E402
from db.connection import get_connection, initialize_database  # noqa: E402
from db.repositories import (  # noqa: E402
    get_best_catalog_part_number,
    get_catalog_part_intelligence,
    upsert_catalog_part_intelligence,
)

FIXTURES = SOURCE_ROOT / "catalog_sources" / "fixtures"
FIXTURE_LISTINGS = FIXTURES / "rockauto_part_listings.json"
FIXTURE_NAV = FIXTURES / "rockauto_navnode_makes.json"  # real (trimmed) live response
FIXTURE_REAL_LISTINGS = FIXTURES / "rockauto_listings_sunvisor.json"  # real live listings (OOS)
FIXTURE_GRADED_LISTINGS = FIXTURES / "rockauto_listings_differential.json"  # tiers + prices + images


class ExplodingSession:
    """Any attempt to use the network fails the test loudly."""

    def post(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Network must not be used in tests.")


def test_cache_key_deterministic_and_sensitive(cache_dir):
    src = RockAutoCatalogSource(allow_network=False, cache_dir=cache_dir)
    payload_a = {"func": "navnode_fetch", "make": "CHRYSLER", "year": "2007", "model": "SEBRING"}
    payload_b = {"func": "navnode_fetch", "make": "CHRYSLER", "year": "2008", "model": "SEBRING"}
    key_a1 = src.build_cache_key(endpoint=CATALOG_API_URL, method="POST", payload=payload_a, year="2007", make="Chrysler", model="Sebring")
    key_a2 = src.build_cache_key(endpoint=CATALOG_API_URL, method="POST", payload=payload_a, year="2007", make="Chrysler", model="Sebring")
    key_b = src.build_cache_key(endpoint=CATALOG_API_URL, method="POST", payload=payload_b, year="2008", make="Chrysler", model="Sebring")
    assert key_a1 == key_a2 and len(key_a1) == 64
    assert key_a1 != key_b


# Real RockAuto navnode_fetch shape: HTML-in-JSON with jsn[...] hidden inputs.
def test_parser_navnodes_real_fixture(cache_dir):
    src = RockAutoCatalogSource(allow_network=False, cache_dir=cache_dir)
    raw = json.loads(FIXTURE_NAV.read_text(encoding="utf-8"))
    rows = src.parse_catalog_response(raw)
    makes = {r["make"] for r in rows}
    assert {"ACURA", "CHRYSLER", "NISSAN"} <= makes
    chrysler = next(r for r in rows if r["make"] == "CHRYSLER")
    assert chrysler["node_type"] == "make"
    assert chrysler["label"] == "CHRYSLER"
    assert chrysler["jsn"].get("groupindex")  # state preserved for traversal
    body = src.build_child_payload(chrysler)
    assert body["func"] == "navnode_fetch"
    inner = json.loads(body["payload"])
    assert inner["jsn"]["make"] == "CHRYSLER"  # node state wrapped in payload


def test_parser_part_listings_fixture(cache_dir):
    src = RockAutoCatalogSource(allow_network=False, cache_dir=cache_dir)
    raw = json.loads(FIXTURE_LISTINGS.read_text(encoding="utf-8"))
    rows = src.parse_catalog_response(raw)
    by_part = {r["part_name"]: r for r in rows}
    assert len(rows) == 3
    visor = by_part["Sun Visor"]
    assert visor["brand"] == "DORMAN"
    assert visor["aftermarket_part_number"] == "74430"
    assert visor["new_price"] == 48.79  # parsed from "$48.79"
    assert visor["currency"] == "USD"
    assert visor["source_url"].startswith("https://www.rockauto.com/")
    bcm = by_part["Body Control Module"]
    assert bcm["aftermarket_part_number"] == "RL026151AH" and bcm["new_price"] == 189.0


def test_cache_hit_and_miss_no_network(cache_dir):
    src = RockAutoCatalogSource(allow_network=False, cache_dir=cache_dir, session=ExplodingSession())
    payload = {"func": "navnode_fetch"}
    cache_key = src.build_cache_key(endpoint=CATALOG_API_URL, method="POST", payload=payload)

    # Miss -> empty + clear message, no network.
    miss = src.fetch_catalog_node(payload, cache_key)
    assert miss == {} and "cache miss" in src.last_message
    assert src.live_request_count == 0

    # Write a cache file -> hit returns the raw, still no network.
    src.cache_path(cache_key).write_text(
        json.dumps({"raw": {"listings": [{"partnumber": "X1", "manufacturername": "ACME", "price": "$10.00"}]}}),
        encoding="utf-8",
    )
    hit = src.fetch_catalog_node(payload, cache_key)
    assert hit["listings"][0]["partnumber"] == "X1"
    assert src.live_request_count == 0


def test_db_upsert_from_parsed(db_copy):
    src = RockAutoCatalogSource(allow_network=False)
    rows = src.parse_catalog_response(json.loads(FIXTURE_LISTINGS.read_text(encoding="utf-8")))
    conn = get_connection(db_copy)
    initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
    for row in rows:
        upsert_catalog_part_intelligence(
            conn,
            {**row, "source": "rockauto", "vehicle_fingerprint": "chrysler|sebring|2007",
             "year": 2007, "make": "chrysler", "model": "sebring", "confidence": 0.6},
        )
    conn.commit()
    stored = get_catalog_part_intelligence(conn, vehicle_fingerprint="chrysler|sebring|2007")
    assert len(stored) == 3
    pn = get_best_catalog_part_number(conn, vehicle_fingerprint="chrysler|sebring|2007", part_name="Sun Visor")
    assert pn == "74430"
    # Re-upsert is idempotent (no duplicate rows).
    upsert_catalog_part_intelligence(
        conn,
        {**rows[0], "source": "rockauto", "vehicle_fingerprint": "chrysler|sebring|2007"},
    )
    conn.commit()
    assert len(get_catalog_part_intelligence(conn, vehicle_fingerprint="chrysler|sebring|2007")) == 3
    conn.close()


def test_listings_parser_real_fixture():
    src = RockAutoCatalogSource(allow_network=False)
    raw = json.loads(FIXTURE_REAL_LISTINGS.read_text(encoding="utf-8"))
    rows = src.parse_catalog_response(raw)
    assert len(rows) == 2
    by_pn = {r["aftermarket_part_number"]: r for r in rows}
    assert set(by_pn) == {"SM2742", "SM2743"}
    left = by_pn["SM2742"]
    assert left["part_name"] == "Sun Visor"
    assert left["brand"] == "SHEE-MAR"
    assert "Left" in left["fitment_notes"]
    assert "1HW51DW1AA" in left["oe_part_numbers"]
    assert left["source_url"].startswith("https://www.rockauto.com/en/moreinfo.php?pk=")


def test_listings_to_db_and_query(db_copy):
    src = RockAutoCatalogSource(allow_network=False)
    rows = src.parse_catalog_response(json.loads(FIXTURE_REAL_LISTINGS.read_text(encoding="utf-8")))
    fingerprint = "chrysler|sebring|2007|listings"  # distinct from the upsert test's data
    payloads = catalog_rows_to_payloads(
        rows, vehicle_fingerprint=fingerprint, year=2007, make="chrysler", model="sebring"
    )
    conn = get_connection(db_copy)
    initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
    for payload in payloads:
        upsert_catalog_part_intelligence(conn, payload)
    conn.commit()
    # Catalog part number is retrievable and feeds the SoldComps query builder.
    pn = get_best_catalog_part_number(conn, vehicle_fingerprint=fingerprint, part_name="Sun Visor")
    assert pn in {"SM2742", "SM2743"}
    conn.close()
    query = build_market_query(year=2007, make="chrysler", model="sebring", part_name="Sun Visor", catalog_part_number=pn)
    assert pn in query


def test_graded_listings_with_tier_price_image(db_copy):
    src = RockAutoCatalogSource(allow_network=False)
    rows = src.parse_catalog_response(json.loads(FIXTURE_GRADED_LISTINGS.read_text(encoding="utf-8")))
    assert rows, "Differential listings should parse."
    grades = {r["part_grade"] for r in rows}
    assert "Economy" in grades and "Standard Replacement" in grades
    priced = [r for r in rows if r["new_price"] is not None]
    assert priced and priced[0]["new_price"] > 0  # in-stock parts have prices
    assert any(r["image_url"] and r["image_url"].startswith("https://www.rockauto.com/info/") for r in rows)

    # Tier + image survive the DB round-trip.
    payloads = catalog_rows_to_payloads(
        rows, vehicle_fingerprint="chrysler|sebring|2007|diff", year=2007, make="chrysler", model="sebring"
    )
    conn = get_connection(db_copy)
    initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
    for payload in payloads:
        upsert_catalog_part_intelligence(conn, payload)
    conn.commit()
    stored = get_catalog_part_intelligence(conn, vehicle_fingerprint="chrysler|sebring|2007|diff")
    conn.close()
    assert any(s["part_grade"] == "Economy" for s in stored)
    assert any(s["image_url"] for s in stored)


class FakeSource:
    """Stand-in for RockAutoCatalogSource.navigate() - returns canned rows, no network."""

    def __init__(self, rows):
        self._rows = rows
        self.live_request_count = 0
        self.last_message = "fake source"

    def navigate(self, make, **kwargs):
        return self._rows


def test_lookup_and_store_part_writes_to_db(db_copy):
    listing_rows = RockAutoCatalogSource(allow_network=False).parse_catalog_response(
        json.loads(FIXTURE_REAL_LISTINGS.read_text(encoding="utf-8"))
    )
    conn = get_connection(db_copy)
    initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
    result = lookup_and_store_part(
        conn,
        make="CHRYSLER", year=2007, model="Sebring", engine="2.4L",
        category="Interior", part="Sun Visor",
        vehicle_fingerprint="chrysler|sebring|2007|store",
        source=FakeSource(listing_rows),
    )
    conn.commit()
    assert result["ok"] and result["found"] and result["searches_used"] == 0
    assert result["stored"] == 2
    assert set(result["part_numbers"]) == {"SM2742", "SM2743"}
    stored = get_catalog_part_intelligence(conn, vehicle_fingerprint="chrysler|sebring|2007|store")
    conn.close()
    assert len(stored) == 2 and all(s["source"] == "rockauto" for s in stored)
    assert all(s["image_url"] for s in stored)


def test_list_catalog_parts_for_verification():
    rows = [
        {"node_type": "parttype", "part_name": "Sun Visor"},
        {"node_type": "parttype", "part_name": "Floor Mat"},
        {"node_type": "parttype", "part_name": "Inside Door Handle"},
    ]
    parts = list_catalog_parts("CHRYSLER", year=2007, model="Sebring", engine="2.4L",
                               category="Interior", source=FakeSource(rows))
    assert parts == ["Floor Mat", "Inside Door Handle", "Sun Visor"]


def test_fetch_rockauto_route(db_copy, schema_path):
    import operator_web.app as appmod
    from db.repositories import upsert_catalog_part_intelligence
    from operator_web.app import create_app

    def fake_lookup(conn, **kwargs):
        upsert_catalog_part_intelligence(
            conn,
            {"source": "rockauto", "vehicle_id": kwargs.get("vehicle_id"), "part_name": kwargs.get("part"),
             "brand": "SKF", "aftermarket_part_number": "JL69310", "part_grade": "Standard Replacement",
             "new_price": 4.64, "currency": "USD", "image_url": "https://www.rockauto.com/info/x.jpg"},
        )
        return {"ok": True, "found": True, "stored": 1, "searches_used": 0, "part_name": kwargs.get("part"),
                "brands": ["SKF"], "grades": ["Standard Replacement"], "price_min": 4.64, "price_max": 4.64,
                "part_numbers": ["JL69310"], "image_urls": ["https://www.rockauto.com/info/x.jpg"], "message": "ok"}

    conn = get_connection(db_copy)
    initialize_database(conn, schema_path)
    opp = conn.execute("SELECT id FROM opportunities LIMIT 1").fetchone()
    conn.close()
    if opp is None:
        return  # no opportunities in this snapshot; nothing to exercise

    original = appmod.lookup_and_store_part
    appmod.lookup_and_store_part = fake_lookup  # never hit the network in tests
    try:
        client = create_app(db_path=db_copy, schema_path=schema_path).test_client()
        page = client.get(f"/opportunity/{opp['id']}").data
        assert b"Fetch RockAuto catalog" in page  # form renders
        response = client.post(
            f"/opportunity/{opp['id']}/fetch-rockauto",
            data={"engine": "2.4L", "category": "Drivetrain", "part": "Differential Carrier Bearing / Race"},
            follow_redirects=True,
        )
        assert response.status_code == 200
        assert b"Stored 1 RockAuto catalog listing" in response.data
        assert b"no SoldComps spent" in response.data
    finally:
        appmod.lookup_and_store_part = original


# Catalog part number wins over plain year/make/model when no operator OEM.
def test_query_builder_prefers_catalog_part_number():
    q_catalog = build_market_query(
        year=2007, make="chrysler", model="sebring", part_name="Sun Visor", catalog_part_number="74430"
    )
    assert "74430" in q_catalog
    q_plain = build_market_query(year=2007, make="chrysler", model="sebring", part_name="Sun Visor")
    assert "74430" not in q_plain and "Sun Visor" in q_plain
    # Operator OEM beats catalog part number.
    q_oem = build_market_query(
        year=2007, make="chrysler", model="sebring", part_name="Sun Visor",
        oem="OEMXYZ", catalog_part_number="74430",
    )
    assert "OEMXYZ" in q_oem and "74430" not in q_oem


def Main() -> None:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        cache_dir = Path(tmp_dir) / "cache"
        db_copy = Path(tmp_dir) / "base.db"
        schema_path = SOURCE_ROOT / "db" / "schema.sql"
        copyfile(SOURCE_ROOT / "db" / "base.db", db_copy)

        test_cache_key_deterministic_and_sensitive(cache_dir)
        test_parser_navnodes_real_fixture(cache_dir)
        test_parser_part_listings_fixture(cache_dir)
        test_cache_hit_and_miss_no_network(cache_dir)
        test_db_upsert_from_parsed(db_copy)
        test_listings_parser_real_fixture()
        test_listings_to_db_and_query(db_copy)
        test_graded_listings_with_tier_price_image(db_copy)
        test_lookup_and_store_part_writes_to_db(db_copy)
        test_list_catalog_parts_for_verification()
        test_fetch_rockauto_route(db_copy, schema_path)
        test_query_builder_prefers_catalog_part_number()
        print("PASS")


if __name__ == "__main__":
    Main()
