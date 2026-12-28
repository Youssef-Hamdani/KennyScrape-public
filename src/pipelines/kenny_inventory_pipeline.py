"""End-to-end Kenny U-Pull inventory scraping and ingestion pipeline."""

import copy
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from clients.KennyScraper.KennyBrowser import Kenny
from clients.KennyScraper.branch import LAVAL, MONTREAL, ST_LAZARE, ST_SOPHIE
from clients.KennyScraper.url_builder import NumberOfItems, SortBy, URLBuilder
from db.connection import get_connection, initialize_database
from db.repositories import (
    already_seen,
    build_base_vehicle_signature,
    build_vehicle_fingerprint,
    find_vehicle_id_by_url,
    finish_scrape_run_branch,
    last_researched_at,
    same_base_vehicle,
    touch_vehicle_last_seen,
)
from processing.ingest import (
    complete_scrape_run,
    fail_scrape_run,
    ingest_scrape_page,
    prepare_scrape_run_branch,
    start_scrape_run,
)
from processing.vin_decode import EnrichCarWithVinDecode


# Enrich one listing with details, VIN data, and parts before ingestion.
def Worker(car, kenny, db_path):
    print(f"Processing car: {car.details.image_alt} ({car.details.date_listed})")

    conn = get_connection(db_path)
    try:
        existing_vehicle_id = find_vehicle_id_by_url(conn, car.more_details.url)
        if existing_vehicle_id is not None:
            touch_vehicle_last_seen(conn, existing_vehicle_id)
            conn.commit()
            print(f"Skipped enrichment for existing car ({car.details.image_alt})")
            return None
    finally:
        conn.close()

    if not kenny.EnrichCarDetails(car):
        print(f"Failed to enrich details for {car.details.image_alt}")
        return None

    try:
        EnrichCarWithVinDecode(car)
    except Exception as error:
        print(f"VIN decode skipped for {car.details.image_alt}: {error}")

    conn = get_connection(db_path)
    try:
        vehicle_fingerprint = build_vehicle_fingerprint(car)
        base_vehicle_signature = build_base_vehicle_signature(car)
        seen_before = already_seen(
            conn,
            vin=car.more_details.vin,
            vehicle_url=car.more_details.url,
            vehicle_fingerprint=vehicle_fingerprint,
        )
        prior_research = last_researched_at(
            conn,
            vehicle_fingerprint=vehicle_fingerprint,
            base_vehicle_signature=base_vehicle_signature,
        )
        has_same_base_vehicle = same_base_vehicle(conn, base_vehicle_signature)

        if seen_before or has_same_base_vehicle or prior_research is not None:
            print(
                "Cache context for "
                f"{car.details.image_alt}: seen_before={seen_before}, "
                f"same_base_vehicle={has_same_base_vehicle}, "
                f"last_researched_at={prior_research}"
            )
    finally:
        conn.close()

    if not kenny.EnrichCarParts(car):
        print(f"Failed to enrich parts for {car.details.image_alt}")
        return None

    print(f"Saved {car.details.image_alt} to list.")
    return car


# Clone the search URL and narrow it to a single branch/page cursor.
def BuildBranchUrlBuilder(base_url_builder, branch):
    branch_url_builder = copy.deepcopy(base_url_builder)
    branch_url_builder.params = {
        key: value
        for key, value in branch_url_builder.params.items()
        if not key.startswith("branch[")
    }
    branch_url_builder.number_of_branches = 0
    branch_url_builder.AddBranch(branch.id)
    branch_url_builder.page = 1
    return branch_url_builder


class KennyInventoryPipeline:
    """Scrape configured branches, enrich vehicles, and persist each page."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        schema_path: str | Path | None = None,
        selected_branches=None,
        scrape_to_date: datetime | None = datetime(2026, 6, 17),
        pages_to_scrape: int = -1,
    ) -> None:
        project_root = Path(__file__).resolve().parent.parent
        self.db_path = Path(db_path) if db_path is not None else project_root / "db" / "base.db"
        self.schema_path = Path(schema_path) if schema_path is not None else project_root / "db" / "schema.sql"
        self.selected_branches = (
            list(selected_branches)
            if selected_branches is not None
            else [LAVAL, MONTREAL, ST_LAZARE, ST_SOPHIE]
        )
        self.scrape_to_date = scrape_to_date
        self.pages_to_scrape = pages_to_scrape

    # Run the scrape loop and return aggregate ingestion totals.
    def Run(self) -> dict:
        search_url = URLBuilder(
            "https://kennyupull.com",
            path="/auto-parts/our-inventory/",
            page=1,
        )

        search_url.SetNumberOfItems(NumberOfItems.ITEMS42)
        search_url.SetSortBy(SortBy.NEW_ARRIVALS)
        for branch in self.selected_branches:
            search_url.AddBranch(branch.id)
        ingest_url_builder = copy.deepcopy(search_url)

        print(f"Search URL: {search_url.BuildUrl()}")
        print(search_url.ToDict())

        conn = get_connection(self.db_path)
        scrape_run_id = None
        totals = {
            "vehicles_found": 0,
            "new_vehicles_found": 0,
            "updated_vehicles_found": 0,
            "parts_processed": 0,
        }
        pages_processed = 0

        try:
            initialize_database(conn, self.schema_path)
            scrape_run_id = start_scrape_run(conn, url_builder=ingest_url_builder, source="kenny")

            for branch in self.selected_branches:
                branch_url_builder = BuildBranchUrlBuilder(ingest_url_builder, branch)
                branch_scraper = Kenny(pages_to_scrape=self.pages_to_scrape)
                branch_totals = 0
                branch_record = prepare_scrape_run_branch(
                    conn,
                    scrape_run_id=scrape_run_id,
                    branch=branch,
                    url_builder=branch_url_builder,
                )
                print(f"Processing branch {branch.name} with URL {branch_url_builder.BuildUrl()}")

                try:
                    while branch_scraper.current_page <= branch_scraper.last_page or branch_scraper.last_page == -1:
                        page_number = branch_scraper.current_page
                        branch_url_builder.page = page_number
                        page_url = branch_url_builder.BuildUrl()
                        pages_processed += 1
                        print(
                            f"Processing branch {branch.name}, page {page_number}... "
                            f"(Last page: {branch_scraper.last_page if branch_scraper.last_page != -1 else 'Unknown'})"
                        )

                        cars = branch_scraper.GetPageListings(page_url)
                        branch_scraper.current_page += 1
                        if not cars:
                            print(f"No cars found for {branch.name} on page {page_number}.")
                            break

                        for car in cars:
                            if car.details.date_listed is not None:
                                if self.scrape_to_date is not None and car.details.date_listed < self.scrape_to_date:
                                    print(
                                        f"Car {car.details.image_alt} listed on {car.details.date_listed} is older "
                                        f"than scrape_to_date {self.scrape_to_date} - skipping remaining cars for "
                                        "this branch if they are sorted by new arrivals."
                                    )
                                    cars = [
                                        candidate
                                        for candidate in cars
                                        if (
                                            candidate.details.date_listed
                                            and candidate.details.date_listed >= self.scrape_to_date
                                        )
                                        or candidate.details.date_listed is None
                                    ]

                                    if search_url.ToDict().get("sort") == SortBy.NEW_ARRIVALS.value:
                                        branch_scraper.last_page = page_number - 1
                                        break

                        page_cars = []
                        with ThreadPoolExecutor(max_workers=max(12, len(cars))) as executor:
                            futures = [executor.submit(Worker, car, branch_scraper, self.db_path) for car in cars]
                            for future in as_completed(futures):
                                processed_car = future.result()
                                if processed_car is not None:
                                    processed_car.details.branch = branch
                                    page_cars.append(processed_car)

                        print(
                            f"Branch {branch.name}, page {page_number} enriched {len(page_cars)} vehicles. "
                            "Ingesting this page into SQLite..."
                        )
                        page_stats = ingest_scrape_page(
                            conn,
                            scrape_run_id=scrape_run_id,
                            cars=page_cars,
                            url_builder=branch_url_builder,
                            branch_records={branch.id: branch_record},
                        )
                        branch_totals += page_stats["vehicles_found"]
                        totals["vehicles_found"] += page_stats["vehicles_found"]
                        totals["new_vehicles_found"] += page_stats["new_vehicles_found"]
                        totals["updated_vehicles_found"] += page_stats["updated_vehicles_found"]
                        totals["parts_processed"] += page_stats["parts_processed"]

                        print(
                            f"Branch {branch.name}, page {page_number} committed. "
                            f"Branch total: {branch_totals} vehicles. "
                            f"Run totals: {totals['vehicles_found']} vehicles, "
                            f"{totals['parts_processed']} parts."
                        )

                    finish_scrape_run_branch(
                        conn,
                        scrape_run_branch_id=branch_record["scrape_run_branch_id"],
                        success=True,
                        vehicles_found=branch_totals,
                        error_message=None,
                    )
                    conn.commit()
                except Exception as error:
                    finish_scrape_run_branch(
                        conn,
                        scrape_run_branch_id=branch_record["scrape_run_branch_id"],
                        success=False,
                        vehicles_found=branch_totals,
                        error_message=str(error),
                    )
                    conn.commit()
                    raise

            complete_scrape_run(
                conn,
                scrape_run_id=scrape_run_id,
                success=True,
                totals=totals,
                raw_summary={
                    "pages_processed": pages_processed,
                    "branches_processed": len(self.selected_branches),
                    "parts_processed": totals["parts_processed"],
                },
            )
            print(f"Scrape run {scrape_run_id} ingested into {self.db_path}.")
            return {
                "scrape_run_id": scrape_run_id,
                "success": True,
                "totals": totals,
                "pages_processed": pages_processed,
                "branches_processed": len(self.selected_branches),
            }
        except Exception as error:
            if scrape_run_id is not None:
                fail_scrape_run(
                    conn,
                    scrape_run_id=scrape_run_id,
                    totals=totals,
                    error_message=str(error),
                    raw_summary={
                        "pages_processed_before_failure": pages_processed,
                        "parts_processed": totals["parts_processed"],
                    },
                )
            raise
        finally:
            conn.close()
