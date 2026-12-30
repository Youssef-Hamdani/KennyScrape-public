"""Regression tests for evidence checks and first-run setup.

Runs offline on a temporary database, so no local data or API key is needed:

    python src/scripts/test_evidence_checks.py
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest


SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import agent.tools.tools as tools  # noqa: E402
import agent.workflows.triage_engine as triage_engine  # noqa: E402
import pipelines.opportunity_pipeline as opportunity_pipeline  # noqa: E402
from agent.workflows.market_evidence import _analyze_title_match  # noqa: E402
from agent.workflows.triage import TriageAgent  # noqa: E402
from clients.KennyScraper.branch import LAVAL  # noqa: E402
from clients.KennyScraper.Car import Car, CarBasicDetails, CarMoreDetails  # noqa: E402
from clients.KennyScraper.PartPrice import PartPrice  # noqa: E402
from db.connection import get_connection, initialize_database  # noqa: E402
from db.repos import _shared  # noqa: E402
from processing.ingest import ingest_scrape_run  # noqa: E402

SCHEMA_PATH = SOURCE_ROOT / "db" / "schema.sql"

# year, make, model, part, sold title. All titles are invented.
SHOULD_REJECT = [
    # Another part on the same car.
    (2014, "chrysler", "200", "Radio - CD, Bluetooth, MP3", "2014 Chrysler 200 Leather Steering Wheel"),
    (2014, "chrysler", "200", "A/C Compressor", "2014 Chrysler 200 Alternator"),
    (2014, "chrysler", "200", "ECU", "2014 Chrysler 200 Floor Mats"),
    (2014, "chrysler", "200", "ABS Pump", "2014 Chrysler 200 Fuel Pump"),
    (2012, "honda", "civic", "Switch - Headlight", "2012 Honda Civic Window Switch"),
    (2012, "honda", "civic", "Module - Body Control (BCM)", "2012 Honda Civic Airbag Module"),
    # Another car whose year or model contains the same digits.
    (2014, "chrysler", "200", "Alternator", "2009 Mazda 6 Alternator"),
    (2010, "mazda", "3", "Alternator", "2013 Ford Escape Alternator"),
    (2010, "mazda", "3", "Alternator", "2013 Mazda 6 Alternator"),
    (2010, "mazda", "mazda3", "Alternator", "2013 Mazda 6 Alternator"),
    (2012, "fiat", "500", "Alternator", "2012 Ram 1500 Alternator"),
    # Another model of the same make.
    (2014, "chrysler", "200", "Alternator", "2014 Chrysler 300 Alternator"),
    (2014, "chrysler", "200", "Alternator", "2005 Chrysler Sebring Alternator"),
    # The model name is an ordinary word or a measurement here.
    (2014, "chrysler", "200", "Alternator", "2005 Chrysler Sebring 200 Amp Alternator"),
    (2010, "honda", "fit", "Alternator", "Alternator Fits Honda Civic 2006-2011"),
    (2010, "honda", "fit", "Alternator", "Alternator Fit For Honda Civic 2006-2011"),
    (2010, "dodge", "charger", "Battery Box", "Battery Charger Box Universal"),
]
SHOULD_ACCEPT = [
    # Sellers often leave accents out.
    (2012, "Citroën", "C4", "Alternator", "2012 Citroen C4 Alternator"),
    (2012, "Škoda", "200", "Alternator", "2012 Skoda 200 Alternator"),
    (2014, "chrysler", "200", "Alternator", "2011-2014 Chrysler 200 Alternator OEM"),
    (2014, "chrysler", "200", "ECU", "2014 Chrysler 200 ECU Engine Computer"),
    (2014, "ford", "f-150", "Alternator", "2014 Ford F150 Alternator"),
    (2014, "ford", "f-150", "Alternator", "2014 Ford F-150 Alternator"),
    (2008, "saab", "9-3", "Radio - CD, Bluetooth, MP3", "2008 Saab 9-3 Radio"),
    (2010, "mazda", "mazda3", "Alternator", "2010 Mazda 3 Alternator"),
    (2010, "mazda", "3", "Alternator", "2010 Mazda3 Alternator"),
    (2009, "bmw", "328", "Headlight (each)", "2007-2011 BMW 328i Headlight Left"),
    (2008, "hyundai", "santa_fe", "Tail Light - Type LED", "2008 Hyundai Santa Fe Taillight LED"),
    (2010, "chrysler", "town_&_country", "Alternator", "2010 Chrysler Town and Country Alternator"),
    (2010, "chevrolet", "silverado_1500", "Mirror - Outside Door (electric)", "2010 Chevy Silverado 1500 Door Mirror"),
    (2012, "audi", "a4", "Headlight (each)", "2009-2012 Audi A4 Headlamp Assembly Left"),
    (2014, "bmw", "x1", "Sun Visor", "2013 BMW X1 Left Sunvisor Grey"),
    (2012, "honda", "civic", "A/C Compressor", "2012 Honda Civic AC Compressor"),
    (2012, "honda", "civic", "A/C Compressor", "2012 Civic A/C Compressor"),
    (2012, "honda", "civic", "Module - Body Control (BCM)", "2012 Honda Civic BCM OEM"),
    (2012, "honda", "civic", "Switch - Miscellaneous", "2012 Honda Civic Window Switch"),
    (2010, "honda", "fit", "Alternator", "2010 Honda Fit Alternator"),
]


class FirstRunTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "new.db"

    def _initialize(self):
        conn = get_connection(self.path)
        try:
            initialize_database(conn, SCHEMA_PATH)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0], 0)
        finally:
            conn.close()

    def test_new_database_can_be_created_and_reopened(self):
        self._initialize()
        self._initialize()

    def test_interrupted_first_run_can_be_finished(self):
        # The schema is written table by table, so a stop can leave only branches.
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        start = schema.index("CREATE TABLE IF NOT EXISTS branches")
        conn = get_connection(self.path)
        conn.executescript(schema[start:schema.index(";", start) + 1])
        conn.close()
        self._initialize()


class TitleMatchTest(unittest.TestCase):
    def _accepted(self, year, make, model, part, title):
        return _analyze_title_match(
            {"year": year, "make": make, "model": model}, {"part_name": part}, title
        )["accepted"]

    def test_wrong_listings_are_rejected(self):
        for case in SHOULD_REJECT:
            with self.subTest(case=case):
                self.assertFalse(self._accepted(*case))

    def test_good_listings_survive(self):
        for case in SHOULD_ACCEPT:
            with self.subTest(case=case):
                self.assertTrue(self._accepted(*case))


class _ScriptedRunner:
    """Stands in for a model that proposes one candidate part."""

    def Run(self, _context):
        return {"candidate_parts": [{"part_name": "Alternator", "reason": "test"}]}


class YardPriceTest(unittest.TestCase):
    """The evidence check must subtract what the yard charges."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        database = Path(self.folder.name) / "test.db"
        self.saved = [
            (module, name, getattr(module, name))
            for module, name in (
                (tools, "DEFAULT_DB_PATH"),
                (triage_engine, "DEFAULT_DB_PATH"),
                (opportunity_pipeline, "DEFAULT_DB_PATH"),
                (tools, "search_market"),
            )
        ]
        for module, name, _ in self.saved[:3]:
            setattr(module, name, database)

        car = Car(
            CarBasicDetails("Honda", "Civic", 2012, LAVAL, datetime(2026, 6, 20), "A1", "test", None, True),
            CarMoreDetails(url="https://example.invalid/car"),
            # A car with too few sellable parts scores too low to be priced at all.
            [
                PartPrice("Alternator", None, "$90", "$15"),
                PartPrice("AC Compressor", None, "$90", "$15"),
                PartPrice("Radio", None, "$45", "$0"),
                PartPrice("Headlight", None, "$55", "$0"),
                PartPrice("Module Body Control", None, "$30", "$0"),
            ],
        )
        # Category ids are cached per connection object, and Python can reuse an
        # object's id, so ids from the previous test's database could leak in.
        _shared._PART_CATEGORY_ID_CACHE.clear()
        conn = get_connection(database)
        # Schema first, so this test does not depend on the first-run fix.
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        ingest_scrape_run(conn, [car])
        self.vehicle_id = conn.execute("SELECT id FROM vehicles").fetchone()[0]
        conn.close()

    def tearDown(self):
        for module, name, value in self.saved:
            setattr(module, name, value)
        self.folder.cleanup()

    def _run(self, sold_price, triage_agent=None):
        now = datetime.now(timezone.utc)
        items = [
            {
                "title": f"2012 Honda Civic Alternator {number}",
                "sold_price": float(sold_price),
                "total_price": float(sold_price),
                "url": None,
                "condition": "used",
                "sold_date": (now - timedelta(days=7 * number)).isoformat(),
            }
            for number in range(1, 10)
        ]
        tools.search_market = lambda query: {"query": query, "sold_items": items, "source": "test"}
        result = opportunity_pipeline.OpportunityPipeline(triage_agent=triage_agent).Run(self.vehicle_id)
        self.assertEqual(result["triage_output"]["triage_decision"], "research")
        alternator_id = next(
            part["vehicle_part_id"]
            for part in result["vehicle"]["parts"]
            if part["part_name"] == "Alternator"
        )
        saved = [row for row in result["saved_results"] if row["saved_opportunity"]["vehicle_part_id"] == alternator_id]
        blocked = [row for row in result["blocked_results"] if row["part_name"] == "Alternator"]
        return saved, blocked

    def test_sure_loss_is_blocked(self):
        # Costs 105, resells for 78.
        saved, blocked = self._run(78)
        self.assertEqual(len(saved), 0, "a sure loss was saved")
        self.assertIn("negative economics", blocked[0]["reason"])

    def test_sure_loss_is_blocked_after_model_review(self):
        agent = TriageAgent(use_llm=True, llm_runner=_ScriptedRunner())
        saved, blocked = self._run(78, agent)
        self.assertEqual(len(saved), 0, "a sure loss was saved")
        self.assertIn("negative economics", blocked[0]["reason"])

    def test_real_profit_is_still_confirmed(self):
        saved, _ = self._run(200)
        self.assertEqual([row["market_evidence_status"] for row in saved], ["confirmed"])
        # 200 - 105 for the part - 20 friction.
        self.assertEqual(saved[0]["market_summary"]["estimated_net_after_friction"], 75.0)


if __name__ == "__main__":
    unittest.main()
