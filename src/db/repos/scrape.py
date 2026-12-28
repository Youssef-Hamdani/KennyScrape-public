"""Scrape-run and vehicle identity repository functions."""

from ._shared import *

def create_scrape_run(conn: sqlite3.Connection, source: str = "kenny", config_json=None) -> int:
    cur = conn.execute(
        """
        INSERT INTO scrape_runs (source, config_json, success)
        VALUES (?, ?, 0)
        """,
        (source, _json_or_none(config_json)),
    )
    scrape_run_id = cur.lastrowid
    assert scrape_run_id is not None
    return scrape_run_id

def finish_scrape_run(
    conn: sqlite3.Connection,
    scrape_run_id: int,
    success: bool,
    vehicles_found: int,
    new_vehicles_found: int = 0,
    updated_vehicles_found: int = 0,
    error_message: str | None = None,
    raw_summary=None,
) -> None:
    conn.execute(
        """
        UPDATE scrape_runs
        SET finished_at = CURRENT_TIMESTAMP,
            success = ?,
            vehicles_found = ?,
            new_vehicles_found = ?,
            updated_vehicles_found = ?,
            error_message = ?,
            raw_summary = ?
        WHERE id = ?
        """,
        (
            1 if success else 0,
            vehicles_found,
            new_vehicles_found,
            updated_vehicles_found,
            error_message,
            _json_or_none(raw_summary),
            scrape_run_id,
        ),
    )

def upsert_branch(conn: sqlite3.Connection, branch: Branch) -> int:
    source_branch_id = str(branch.id)

    row = conn.execute(
        """
        SELECT id
        FROM branches
        WHERE source_branch_id = ?
        """,
        (source_branch_id,),
    ).fetchone()
    if row is not None:
        conn.execute(
            """
            UPDATE branches
            SET name = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (branch.name, row["id"]),
        )
        return row["id"]

    # Older databases may have been seeded by name before source_branch_id existed.
    row = conn.execute(
        """
        SELECT id
        FROM branches
        WHERE name = ?
        """,
        (branch.name,),
    ).fetchone()
    if row is not None:
        conn.execute(
            """
            UPDATE branches
            SET source_branch_id = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (source_branch_id, row["id"]),
        )
        return row["id"]

    cur = conn.execute(
        """
        INSERT INTO branches (source_branch_id, name)
        VALUES (?, ?)
        """,
        (source_branch_id, branch.name),
    )
    branch_id = cur.lastrowid
    assert branch_id is not None
    return branch_id

def create_scrape_run_branch(
    conn: sqlite3.Connection,
    scrape_run_id: int,
    branch_id: int,
    search_url: str | None = None,
) -> int:
    existing_row = conn.execute(
        """
        SELECT id
        FROM scrape_run_branches
        WHERE scrape_run_id = ?
          AND branch_id = ?
        """,
        (scrape_run_id, branch_id),
    ).fetchone()
    if existing_row is not None:
        conn.execute(
            """
            UPDATE scrape_run_branches
            SET search_url = COALESCE(search_url, ?)
            WHERE id = ?
            """,
            (search_url, existing_row["id"]),
        )
        return existing_row["id"]

    cur = conn.execute(
        """
        INSERT INTO scrape_run_branches (scrape_run_id, branch_id, search_url, success)
        VALUES (?, ?, ?, 0)
        """,
        (scrape_run_id, branch_id, search_url),
    )
    scrape_run_branch_id = cur.lastrowid
    assert scrape_run_branch_id is not None
    return scrape_run_branch_id

def finish_scrape_run_branch(
    conn: sqlite3.Connection,
    scrape_run_branch_id: int,
    success: bool,
    vehicles_found: int,
    error_message: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE scrape_run_branches
        SET finished_at = CURRENT_TIMESTAMP,
            success = ?,
            vehicles_found = ?,
            error_message = ?
        WHERE id = ?
        """,
        (1 if success else 0, vehicles_found, error_message, scrape_run_branch_id),
    )

def update_scrape_run_branch_progress(conn: sqlite3.Connection, scrape_run_branch_id: int, vehicles_found: int) -> None:
    conn.execute(
        """
        UPDATE scrape_run_branches
        SET vehicles_found = ?
        WHERE id = ?
        """,
        (vehicles_found, scrape_run_branch_id),
    )

def get_scrape_run_branch_progress(conn: sqlite3.Connection, scrape_run_branch_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT id, vehicles_found
        FROM scrape_run_branches
        WHERE id = ?
        """,
        (scrape_run_branch_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown scrape_run_branch_id: {scrape_run_branch_id}")
    return row

def find_vehicle_id_by_url(conn: sqlite3.Connection, vehicle_url: str | None) -> int | None:
    normalized_vehicle_url = _normalize_text(vehicle_url)
    if normalized_vehicle_url is None:
        return None

    row = conn.execute(
        """
        SELECT id
        FROM vehicles
        WHERE vehicle_url = ?
        """,
        (normalized_vehicle_url,),
    ).fetchone()
    if row is None:
        return None
    return row["id"]

def touch_vehicle_last_seen(conn: sqlite3.Connection, vehicle_id: int) -> None:
    conn.execute(
        """
        UPDATE vehicles
        SET last_seen_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (vehicle_id,),
    )

def already_seen(
    conn: sqlite3.Connection,
    *,
    vin: str | None = None,
    vehicle_url: str | None = None,
    kenny_vehicle_id: str | None = None,
    vehicle_fingerprint: str | None = None,
) -> bool:
    normalized_vin = _normalize_text(vin)
    if normalized_vin is not None:
        normalized_vin = normalized_vin.upper()

    normalized_vehicle_url = _normalize_text(vehicle_url)
    normalized_kenny_vehicle_id = _normalize_text(kenny_vehicle_id)
    normalized_fingerprint = _normalize_text(vehicle_fingerprint)

    predicates: list[str] = []
    parameters: list[str] = []

    if normalized_vin is not None:
        predicates.append("vin = ?")
        parameters.append(normalized_vin)
    if normalized_vehicle_url is not None:
        predicates.append("vehicle_url = ?")
        parameters.append(normalized_vehicle_url)
    if normalized_kenny_vehicle_id is not None:
        predicates.append("kenny_vehicle_id = ?")
        parameters.append(normalized_kenny_vehicle_id)
    if normalized_fingerprint is not None:
        predicates.append("research_fingerprint = ?")
        parameters.append(normalized_fingerprint)

    if not predicates:
        return False

    row = conn.execute(
        f"""
        SELECT 1
        FROM vehicles
        WHERE {" OR ".join(predicates)}
        LIMIT 1
        """,
        tuple(parameters),
    ).fetchone()
    return row is not None

def same_base_vehicle(
    conn: sqlite3.Connection,
    base_vehicle_signature: str | None,
    *,
    exclude_vehicle_id: int | None = None,
) -> bool:
    normalized_signature = _normalize_text(base_vehicle_signature)
    if normalized_signature is None:
        return False

    query = """
        SELECT 1
        FROM vehicles
        WHERE base_vehicle_signature = ?
    """
    parameters: list[object] = [normalized_signature]
    if exclude_vehicle_id is not None:
        query += " AND id != ?"
        parameters.append(exclude_vehicle_id)
    query += " LIMIT 1"

    row = conn.execute(query, tuple(parameters)).fetchone()
    return row is not None

def last_researched_at(
    conn: sqlite3.Connection,
    *,
    vehicle_fingerprint: str | None = None,
    base_vehicle_signature: str | None = None,
) -> str | None:
    normalized_fingerprint = _normalize_text(vehicle_fingerprint)
    if normalized_fingerprint is not None:
        row = conn.execute(
            """
            SELECT MAX(last_researched_at) AS last_researched_at
            FROM vehicles
            WHERE research_fingerprint = ?
            """,
            (normalized_fingerprint,),
        ).fetchone()
        return row["last_researched_at"] if row is not None else None

    normalized_signature = _normalize_text(base_vehicle_signature)
    if normalized_signature is None:
        return None

    row = conn.execute(
        """
        SELECT MAX(last_researched_at) AS last_researched_at
        FROM vehicles
        WHERE base_vehicle_signature = ?
        """,
        (normalized_signature,),
    ).fetchone()
    return row["last_researched_at"] if row is not None else None

def build_base_vehicle_signature(car: Car) -> str | None:
    year_or_generation = _normalize_key_fragment(car.more_details.generation)
    if year_or_generation is None and car.details.year is not None:
        year_or_generation = str(car.details.year)

    return _compose_signature(
        _normalize_key_fragment(car.details.brand),
        _normalize_key_fragment(car.details.model),
        year_or_generation,
        _normalize_key_fragment(car.more_details.platform)
        or _normalize_key_fragment(car.more_details.body_type)
        or _normalize_key_fragment(car.more_details.style),
    )

def build_vehicle_fingerprint(car: Car) -> str | None:
    return _compose_signature(
        _normalize_key_fragment(car.details.brand),
        _normalize_key_fragment(car.details.model),
        _normalize_key_fragment(car.more_details.trim),
        _normalize_key_fragment(car.more_details.generation)
        or (str(car.details.year) if car.details.year is not None else None),
        _normalize_key_fragment(car.more_details.platform)
        or _normalize_key_fragment(car.more_details.body_type)
        or _normalize_key_fragment(car.more_details.style),
    )

__all__ = [
    'create_scrape_run',
    'finish_scrape_run',
    'upsert_branch',
    'create_scrape_run_branch',
    'finish_scrape_run_branch',
    'update_scrape_run_branch_progress',
    'get_scrape_run_branch_progress',
    'find_vehicle_id_by_url',
    'touch_vehicle_last_seen',
    'already_seen',
    'same_base_vehicle',
    'last_researched_at',
    'build_base_vehicle_signature',
    'build_vehicle_fingerprint'
]
