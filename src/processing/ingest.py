"""Convert scraped Kenny vehicle objects into normalized SQLite records."""

import copy
import sqlite3
from collections import OrderedDict

from clients.KennyScraper.Car import Car
from clients.KennyScraper.branch import Branch

from db.repositories import (
    create_scrape_run,
    create_scrape_run_branch,
    finish_scrape_run,
    finish_scrape_run_branch,
    get_scrape_run_branch_progress,
    insert_vehicle_images,
    insert_vehicle_snapshot,
    update_scrape_run_branch_progress,
    upsert_branch,
    upsert_part_definition,
    upsert_vehicle,
    upsert_vehicle_part,
)


# Persist a complete batch of scraped cars and finish the scrape run.
def ingest_scrape_run(conn: sqlite3.Connection,cars: list[Car],url_builder=None,source: str = "kenny" ) -> int:
    scrape_run_id = start_scrape_run(conn, url_builder=url_builder, source=source)
    try:
        page_stats = ingest_scrape_page(
            conn,
            scrape_run_id=scrape_run_id,
            cars=cars,
            url_builder=url_builder,
        )
        complete_scrape_run(
            conn,
            scrape_run_id=scrape_run_id,
            success=True,
            totals=page_stats,
            raw_summary={
                "branches_processed": len(page_stats["branch_vehicle_counts"]),
                "parts_processed": page_stats["parts_processed"],
            },
        )
        return scrape_run_id
    except Exception as exc:
        fail_scrape_run(
            conn,
            scrape_run_id=scrape_run_id,
            totals=_empty_totals(),
            error_message=str(exc),
            raw_summary=None,
        )
        raise


# Create the parent scrape_run row with enough config to reproduce it.
def start_scrape_run(conn: sqlite3.Connection,url_builder=None,source: str = "kenny") -> int:
    config_json = url_builder.ToDict() if url_builder is not None else None
    scrape_run_id = create_scrape_run(conn, source=source, config_json=config_json)
    conn.commit()
    return scrape_run_id


# Persist one page of cars while keeping branch/run progress up to date.
def ingest_scrape_page(conn: sqlite3.Connection,scrape_run_id: int,cars: list[Car],url_builder=None,branch_records: dict[int, dict] | None = None,) -> dict:
    page_stats = _empty_totals()
    branch_groups = _group_cars_by_branch(cars)

    try:
        conn.execute("BEGIN")

        for branch, branch_cars in branch_groups.items():
            branch_record = None
            if branch_records is not None:
                branch_record = branch_records.get(branch.id)

            if branch_record is not None:
                canonical_branch_id = branch_record["branch_id"]
                scrape_run_branch_id = branch_record["scrape_run_branch_id"]
            else:
                canonical_branch_id = upsert_branch(conn, branch)
                scrape_run_branch_id = create_scrape_run_branch(
                    conn,
                    scrape_run_id=scrape_run_id,
                    branch_id=canonical_branch_id,
                    search_url=_build_branch_search_url(url_builder, branch),
                )
            branch_progress = get_scrape_run_branch_progress(conn, scrape_run_branch_id)

            try:
                branch_new_vehicles = 0

                for car in branch_cars:
                    vehicle_id, is_new_vehicle = upsert_vehicle(conn, car, canonical_branch_id)
                    if is_new_vehicle:
                        branch_new_vehicles += 1

                    snapshot_id = insert_vehicle_snapshot(
                        conn,
                        scrape_run_id=scrape_run_id,
                        scrape_run_branch_id=scrape_run_branch_id,
                        vehicle_id=vehicle_id,
                        car=car,
                        branch_id=canonical_branch_id,
                    )
                    insert_vehicle_images(conn, vehicle_id, snapshot_id, car)

                    for part in car.parts:
                        part_definition_id = upsert_part_definition(conn, part)
                        upsert_vehicle_part(conn, vehicle_id, part_definition_id, part)
                        page_stats["parts_processed"] += 1

                page_stats["vehicles_found"] += len(branch_cars)
                page_stats["new_vehicles_found"] += branch_new_vehicles
                page_stats["updated_vehicles_found"] += len(branch_cars) - branch_new_vehicles
                page_stats["branch_vehicle_counts"][scrape_run_branch_id] = (
                    branch_progress["vehicles_found"] + len(branch_cars)
                )

                update_scrape_run_branch_progress(
                    conn,
                    scrape_run_branch_id=scrape_run_branch_id,
                    vehicles_found=page_stats["branch_vehicle_counts"][scrape_run_branch_id],
                )
            except Exception:
                raise

        conn.commit()
        return page_stats
    except Exception:
        conn.rollback()
        raise


# Ensure branch metadata and branch-level scrape tracking rows exist.
def prepare_scrape_run_branch(conn: sqlite3.Connection,scrape_run_id: int,branch: Branch,url_builder=None,) -> dict:
    canonical_branch_id = upsert_branch(conn, branch)
    scrape_run_branch_id = create_scrape_run_branch(
        conn,
        scrape_run_id=scrape_run_id,
        branch_id=canonical_branch_id,
        search_url=_build_branch_search_url(url_builder, branch),
    )
    conn.commit()
    return {
        "branch_id": canonical_branch_id,
        "scrape_run_branch_id": scrape_run_branch_id,
    }


# Mark the scrape and branch records successful with final counters.
def complete_scrape_run(conn: sqlite3.Connection,scrape_run_id: int,success: bool,totals: dict,raw_summary=None,) -> None:
    finish_scrape_run(
        conn,
        scrape_run_id=scrape_run_id,
        success=success,
        vehicles_found=totals["vehicles_found"],
        new_vehicles_found=totals["new_vehicles_found"],
        updated_vehicles_found=totals["updated_vehicles_found"],
        error_message=None,
        raw_summary=raw_summary,
    )
    conn.commit()


# Mark the scrape failed while preserving partial progress counters.
def fail_scrape_run(conn: sqlite3.Connection,scrape_run_id: int,totals: dict,error_message: str,raw_summary=None,) -> None:
    try:
        finish_scrape_run(
            conn,
            scrape_run_id=scrape_run_id,
            success=False,
            vehicles_found=totals["vehicles_found"],
            new_vehicles_found=totals["new_vehicles_found"],
            updated_vehicles_found=totals["updated_vehicles_found"],
            error_message=error_message,
            raw_summary=raw_summary,
        )
        conn.commit()
    except sqlite3.Error:
        conn.rollback()


# Best-effort reconstruction of the URL used for a specific branch.
def _build_branch_search_url(url_builder, branch: Branch) -> str | None:
    if url_builder is None:
        return None

    try:
        branch_builder = copy.deepcopy(url_builder)
        if hasattr(branch_builder, "params") and isinstance(branch_builder.params, dict):
            branch_builder.params = {
                key: value
                for key, value in branch_builder.params.items()
                if not key.startswith("branch[")
            }
        if hasattr(branch_builder, "number_of_branches"):
            branch_builder.number_of_branches = 0
        if hasattr(branch_builder, "AddBranch"):
            branch_builder.AddBranch(branch.id)
        if hasattr(branch_builder, "BuildUrl"):
            return branch_builder.BuildUrl()
    except Exception:
        pass

    if hasattr(url_builder, "BuildUrl"):
        try:
            return url_builder.BuildUrl()
        except Exception:
            return None

    return None


# Group cars by parsed branch and fail fast if a branch is missing.
def _group_cars_by_branch(cars: list[Car]) -> OrderedDict[Branch, list[Car]]:
    grouped: OrderedDict[Branch, list[Car]] = OrderedDict()

    for car in cars:
        branch = car.details.branch
        if branch is None:
            raise ValueError(
                f"Cannot ingest vehicle without a parsed branch: {car.more_details.url!r}"
            )
        grouped.setdefault(branch, []).append(car)

    return grouped


# Return the standard counters used across scrape summaries.
def _empty_totals() -> dict:
    return {
        "vehicles_found": 0,
        "new_vehicles_found": 0,
        "updated_vehicles_found": 0,
        "parts_processed": 0,
        "branch_vehicle_counts": {},
    }
