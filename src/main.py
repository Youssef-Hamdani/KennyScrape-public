from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parent
DEFAULT_SCRAPE_TO_DATE = "2026-06-17"


def run_scrape(args: argparse.Namespace) -> dict:
    from clients.KennyScraper.branch import LAVAL, MONTREAL, ST_LAZARE, ST_SOPHIE
    from pipelines.kenny_inventory_pipeline import KennyInventoryPipeline

    scrape_to_date = _parse_datetime(args.scrape_to_date)
    pipeline = KennyInventoryPipeline(
        db_path=SOURCE_ROOT / "db" / "base.db",
        schema_path=SOURCE_ROOT / "db" / "schema.sql",
        selected_branches=[LAVAL, MONTREAL, ST_LAZARE, ST_SOPHIE],
        scrape_to_date=scrape_to_date,
        pages_to_scrape=args.pages_to_scrape,
    )
    result = pipeline.Run()
    _print_json(result)
    return result


def run_opportunities(args: argparse.Namespace) -> dict:
    from pipelines.opportunity_pipeline import OpportunityPipeline, pick_recent_vehicle

    vehicle_id = args.vehicle_id or int(pick_recent_vehicle()["vehicle_id"])
    result = OpportunityPipeline().Run(vehicle_id)
    summary = {
        "vehicle_id": vehicle_id,
        "triage_decision": result.get("triage_output", {}).get("triage_decision"),
        "saved_results": len(result.get("saved_results", [])),
        "blocked_results": len(result.get("blocked_results", [])),
        "discovery_results": len(result.get("discovery_results", [])),
    }
    _print_json(summary)
    return result


def run_market(args: argparse.Namespace) -> dict:
    if args.vehicle_part_id is None and args.vehicle_vin is None and args.vehicle_url is None:
        return _not_wired(
            "market",
            "no explicit target was provided; use --vehicle-part-id, --vehicle-vin, or --vehicle-url",
        )

    from db.connection import get_connection, initialize_database
    from processing.market_lookup import run_sold_market_lookup

    conn = get_connection(SOURCE_ROOT / "db" / "base.db")
    try:
        initialize_database(conn, SOURCE_ROOT / "db" / "schema.sql")
        result = run_sold_market_lookup(
            conn,
            vehicle_part_id=args.vehicle_part_id,
            vehicle_vin=args.vehicle_vin,
            vehicle_url=args.vehicle_url,
            page=args.page,
            count=args.count,
            days_to_scrape=args.days_to_scrape,
            ebay_site=args.ebay_site,
        )
        conn.commit()
    finally:
        conn.close()

    _print_json(result)
    return result


def run_all(args: argparse.Namespace) -> dict:
    print("== scrape ==")
    scrape_result = run_scrape(args)

    print("== market ==")
    market_result = run_market(args)

    print("== opportunities ==")
    opportunities_result = run_opportunities(args)

    return {
        "scrape": scrape_result,
        "market": market_result,
        "opportunities": opportunities_result,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Root CLI for the KennyScrape project.")
    subparsers = parser.add_subparsers(dest="command")

    scrape_parser = subparsers.add_parser("scrape", help="Run the Kenny inventory scrape pipeline.")
    scrape_parser.add_argument(
        "--scrape-to-date",
        default=DEFAULT_SCRAPE_TO_DATE,
        help=f"ISO date or datetime cutoff. Defaults to {DEFAULT_SCRAPE_TO_DATE}.",
    )
    scrape_parser.add_argument(
        "--pages-to-scrape",
        type=int,
        default=-1,
        help="How many pages each branch scraper should process. -1 means no explicit limit.",
    )
    scrape_parser.set_defaults(handler=run_scrape)

    opportunities_parser = subparsers.add_parser(
        "opportunities",
        help="Run the opportunity pipeline for a specific vehicle or the newest eligible one.",
    )
    opportunities_parser.add_argument(
        "--vehicle-id",
        type=int,
        default=None,
        help="Optional vehicle id. If not set, the newest vehicle with parts is used.",
    )
    opportunities_parser.set_defaults(handler=run_opportunities)

    market_parser = subparsers.add_parser(
        "market",
        help="Run a direct sold-comps market lookup when an explicit target is provided.",
    )
    market_parser.add_argument("--vehicle-part-id", type=int, default=None)
    market_parser.add_argument("--vehicle-vin", default=None)
    market_parser.add_argument("--vehicle-url", default=None)
    market_parser.add_argument("--page", type=int, default=1)
    market_parser.add_argument("--count", type=int, default=50)
    market_parser.add_argument("--days-to-scrape", type=int, default=90)
    market_parser.add_argument("--ebay-site", default="ebay.ca")
    market_parser.set_defaults(handler=run_market)

    all_parser = subparsers.add_parser(
        "all",
        help="Run scrape, then market if explicitly targeted, then opportunities.",
    )
    all_parser.add_argument(
        "--scrape-to-date",
        default=DEFAULT_SCRAPE_TO_DATE,
        help=f"ISO date or datetime cutoff. Defaults to {DEFAULT_SCRAPE_TO_DATE}.",
    )
    all_parser.add_argument(
        "--pages-to-scrape",
        type=int,
        default=-1,
        help="How many pages each branch scraper should process. -1 means no explicit limit.",
    )
    all_parser.add_argument(
        "--vehicle-id",
        type=int,
        default=None,
        help="Optional vehicle id for the opportunities step.",
    )
    all_parser.add_argument("--vehicle-part-id", type=int, default=None)
    all_parser.add_argument("--vehicle-vin", default=None)
    all_parser.add_argument("--vehicle-url", default=None)
    all_parser.add_argument("--page", type=int, default=1)
    all_parser.add_argument("--count", type=int, default=50)
    all_parser.add_argument("--days-to-scrape", type=int, default=90)
    all_parser.add_argument("--ebay-site", default="ebay.ca")
    all_parser.set_defaults(handler=run_all)

    return parser


def Main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0

    handler(args)
    return 0



def _not_wired(command: str, reason: str) -> dict:
    result = {
        "command": command,
        "status": "not wired yet",
        "reason": reason,
    }
    _print_json(result)
    return result


def _parse_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, indent=2, default=str))


if __name__ == "__main__":
    raise SystemExit(Main())
