"""Inventory, vehicle, image, and part repository functions."""

from ._shared import *
from .scrape import build_base_vehicle_signature, build_vehicle_fingerprint

def upsert_vehicle(conn: sqlite3.Connection, car: Car, branch_id: int) -> tuple[int, bool]:
    vin = _normalize_text(car.more_details.vin)
    if vin is not None:
        vin = vin.upper()

    vehicle_url = _normalize_text(car.more_details.url)
    kenny_vehicle_id = _extract_kenny_vehicle_key(vehicle_url)
    research_fingerprint = build_vehicle_fingerprint(car)
    base_vehicle_signature = build_base_vehicle_signature(car)
    has_vin_decode = 1 if _normalize_text(car.more_details.vin_decoder_source) else 0

    existing_by_vin = None
    existing_by_kenny_id = None

    if vin is not None:
        existing_by_vin = conn.execute(
            """
            SELECT id
            FROM vehicles
            WHERE vin = ?
            """,
            (vin,),
        ).fetchone()

    if kenny_vehicle_id is not None:
        existing_by_kenny_id = conn.execute(
            """
            SELECT id
            FROM vehicles
            WHERE kenny_vehicle_id = ?
            """,
            (kenny_vehicle_id,),
        ).fetchone()

    if (
        existing_by_vin is not None
        and existing_by_kenny_id is not None
        and existing_by_vin["id"] != existing_by_kenny_id["id"]
    ):
        raise ValueError(
            "Vehicle dedupe conflict: VIN and Kenny vehicle ID resolve to different rows "
            f"for URL {vehicle_url!r}."
        )

    existing_id = None
    if existing_by_vin is not None:
        existing_id = existing_by_vin["id"]
    elif existing_by_kenny_id is not None:
        existing_id = existing_by_kenny_id["id"]

    vehicle_values = (
        branch_id,
        vin,
        car.details.year,
        _normalize_text(car.details.brand),
        _normalize_text(car.details.model),
        _normalize_text(car.more_details.trim),
        _normalize_text(car.more_details.generation),
        _normalize_text(car.more_details.platform),
        kenny_vehicle_id,
        vehicle_url,
        _date_or_none(car.details.date_listed),
        _normalize_text(car.more_details.color),
        _normalize_text(car.more_details.engine_size),
        _normalize_text(car.more_details.driveline),
        _normalize_text(car.more_details.style),
        _normalize_text(car.more_details.body_type),
        _normalize_text(car.more_details.stock_number),
        research_fingerprint,
        base_vehicle_signature,
        has_vin_decode,
    )

    if existing_id is not None:
        conn.execute(
            """
            UPDATE vehicles
            SET branch_id = ?,
                vin = COALESCE(?, vin),
                year = ?,
                make = ?,
                model = ?,
                trim = COALESCE(?, trim),
                generation = COALESCE(?, generation),
                platform = COALESCE(?, platform),
                kenny_vehicle_id = COALESCE(?, kenny_vehicle_id),
                vehicle_url = ?,
                date_added = ?,
                last_seen_at = CURRENT_TIMESTAMP,
                inventory_status = 'available',
                exterior_colour = ?,
                engine_size = ?,
                driveline = ?,
                style = ?,
                body_type = ?,
                stock_number = ?,
                research_fingerprint = COALESCE(?, research_fingerprint),
                base_vehicle_signature = COALESCE(?, base_vehicle_signature),
                vin_decoded_at = CASE
                    WHEN ? = 1 THEN COALESCE(vin_decoded_at, CURRENT_TIMESTAMP)
                    ELSE vin_decoded_at
                END,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (*vehicle_values, existing_id),
        )
        return existing_id, False

    insert_vehicle_values = (
        branch_id,
        vin,
        car.details.year,
        _normalize_text(car.details.brand),
        _normalize_text(car.details.model),
        _normalize_text(car.more_details.trim),
        _normalize_text(car.more_details.generation),
        _normalize_text(car.more_details.platform),
        kenny_vehicle_id,
        vehicle_url,
        _date_or_none(car.details.date_listed),
        has_vin_decode,
        _normalize_text(car.more_details.color),
        _normalize_text(car.more_details.engine_size),
        _normalize_text(car.more_details.driveline),
        _normalize_text(car.more_details.style),
        _normalize_text(car.more_details.body_type),
        _normalize_text(car.more_details.stock_number),
        research_fingerprint,
        base_vehicle_signature,
    )

    cur = conn.execute(
        """
        INSERT INTO vehicles (
            branch_id,
            vin,
            year,
            make,
            model,
            trim,
            generation,
            platform,
            kenny_vehicle_id,
            vehicle_url,
            date_added,
            last_seen_at,
            vin_decoded_at,
            inventory_status,
            exterior_colour,
            engine_size,
            driveline,
            style,
            body_type,
            stock_number,
            research_fingerprint,
            base_vehicle_signature
        )
        VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP,
            CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE NULL END,
            'available', ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        insert_vehicle_values,
    )
    vehicle_id = cur.lastrowid
    assert vehicle_id is not None
    return vehicle_id, True

def insert_vehicle_snapshot(
    conn: sqlite3.Connection,
    scrape_run_id: int,
    scrape_run_branch_id: int,
    vehicle_id: int,
    car: Car,
    branch_id: int,
) -> int:
    existing_row = conn.execute(
        """
        SELECT id
        FROM vehicle_snapshots
        WHERE scrape_run_branch_id = ?
          AND vehicle_id = ?
        """,
        (scrape_run_branch_id, vehicle_id),
    ).fetchone()
    if existing_row is not None:
        return existing_row["id"]

    raw_payload = {
        "scrape_run_id": scrape_run_id,
        "branch_id": branch_id,
        "car": _serialize_car(car),
    }
    cur = conn.execute(
        """
        INSERT INTO vehicle_snapshots (
            scrape_run_branch_id,
            vehicle_id,
            source_url,
            is_available,
            is_new_tagged,
            raw_make,
            raw_model,
            raw_year,
            raw_branch,
            raw_vin,
            raw_payload
        )
        VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scrape_run_branch_id,
            vehicle_id,
            _normalize_text(car.more_details.url),
            1 if car.details.is_new else 0,
            _normalize_text(car.details.brand),
            _normalize_text(car.details.model),
            str(car.details.year) if car.details.year is not None else None,
            car.details.branch.name if car.details.branch is not None else None,
            _normalize_text(car.more_details.vin),
            json.dumps(raw_payload, ensure_ascii=True),
        ),
    )
    snapshot_id = cur.lastrowid
    assert snapshot_id is not None
    return snapshot_id

def insert_vehicle_images(conn: sqlite3.Connection, vehicle_id: int, snapshot_id: int, car: Car) -> None:
    del snapshot_id

    seen_urls: set[str] = set()
    ordered_images: list[tuple[str, str]] = []

    if _normalize_text(car.details.image_url):
        ordered_images.append((car.details.image_url, "listing"))

    for photo_url in car.more_details.photos or []:
        if _normalize_text(photo_url):
            ordered_images.append((photo_url, "detail"))

    for image_url, image_type in ordered_images:
        normalized_url = image_url.strip()
        if normalized_url in seen_urls:
            continue
        seen_urls.add(normalized_url)
        conn.execute(
            """
            INSERT INTO vehicle_images (vehicle_id, image_url, image_type)
            VALUES (?, ?, ?)
            ON CONFLICT(vehicle_id, image_url) DO UPDATE SET
                image_type = COALESCE(vehicle_images.image_type, excluded.image_type),
                captured_at = CURRENT_TIMESTAMP
            """,
            (vehicle_id, normalized_url, image_type),
        )

def upsert_vehicle_option(
    conn: sqlite3.Connection,
    vehicle_id: int,
    option_name: str,
    option_value: str | None,
    *,
    confidence: float | None = None,
    source: str | None = None,
) -> None:
    normalized_option_name = _normalize_text(option_name)
    if normalized_option_name is None:
        raise ValueError("option_name must not be empty.")

    conn.execute(
        """
        INSERT INTO vehicle_options (
            vehicle_id,
            option_name,
            option_value,
            confidence,
            source
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(vehicle_id, option_name, option_value) DO UPDATE SET
            confidence = COALESCE(excluded.confidence, vehicle_options.confidence),
            source = COALESCE(excluded.source, vehicle_options.source)
        """,
        (
            vehicle_id,
            normalized_option_name,
            _normalize_text(option_value),
            confidence,
            _normalize_text(source),
        ),
    )

def upsert_part_definition(conn: sqlite3.Connection, part_price: PartPrice) -> int:
    part_name = _normalize_text(part_price.part_name)
    if part_name is None:
        raise ValueError("Cannot upsert a part definition without an English part name.")

    category_name = infer_part_category_name(part_name)
    category_id = _get_part_category_id(conn, category_name)
    default_position_hint = infer_default_position_hint(part_name)
    default_relevance = infer_default_relevance(part_name)
    default_ignore_reason = infer_default_ignore_reason(part_name)

    row = None
    if category_id is not None:
        row = conn.execute(
            """
            SELECT id, category_id
            FROM part_definitions
            WHERE name_en = ?
              AND category_id = ?
            """,
            (part_name, category_id),
        ).fetchone()

    if row is None:
        row = conn.execute(
            """
            SELECT id, category_id
            FROM part_definitions
            WHERE name_en = ?
              AND category_id IS NULL
            """,
            (part_name,),
        ).fetchone()

    if row is None:
        row = conn.execute(
            """
            SELECT id, category_id
            FROM part_definitions
            WHERE name_en = ?
            ORDER BY id
            LIMIT 1
            """,
            (part_name,),
        ).fetchone()

    if row is not None:
        conn.execute(
            """
            UPDATE part_definitions
            SET category_id = COALESCE(category_id, ?),
                name_fr = COALESCE(name_fr, ?),
                default_position_hint = COALESCE(NULLIF(default_position_hint, 'unknown'), ?),
                default_relevance = CASE
                    WHEN default_relevance = ?
                    THEN ?
                    ELSE default_relevance
                END,
                default_ignore_reason = CASE
                    WHEN ? IS NOT NULL AND default_ignore_reason IS NULL
                    THEN ?
                    ELSE default_ignore_reason
                END,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                category_id,
                _normalize_text(part_price.french_equivalent),
                default_position_hint,
                RELEVANCE_UNKNOWN,
                default_relevance,
                default_ignore_reason,
                default_ignore_reason,
                row["id"],
            ),
        )
        return row["id"]

    cur = conn.execute(
        """
        INSERT INTO part_definitions (
            category_id,
            name_en,
            name_fr,
            default_position_hint,
            default_relevance,
            default_ignore_reason
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            category_id,
            part_name,
            _normalize_text(part_price.french_equivalent),
            default_position_hint,
            default_relevance,
            default_ignore_reason,
        ),
    )
    part_definition_id = cur.lastrowid
    assert part_definition_id is not None
    return part_definition_id

def infer_position(part_name: str) -> str:
    return infer_default_position_hint(part_name)

def upsert_vehicle_part(conn: sqlite3.Connection, vehicle_id: int, part_definition_id: int, part_price: PartPrice) -> int:
    core_price = part_price.core_price if part_price.core_price is not None else 0.0

    row = conn.execute(
        """
        SELECT id
        FROM vehicle_parts
        WHERE vehicle_id = ?
          AND part_id = ?
        """,
        (vehicle_id, part_definition_id  ),
    ).fetchone()
    if row is not None:
        conn.execute(
            """
            UPDATE vehicle_parts
            SET kenny_price = ?,
                core_price = ?,
                currency = 'CAD',
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (part_price.price, core_price, row["id"]),
        )
        return row["id"]

    cur = conn.execute(
        """
        INSERT INTO vehicle_parts (
            vehicle_id,
            part_id,
            kenny_price,
            core_price,
            currency
        )
        VALUES (?, ?, ?, ?, 'CAD')
        """,
        (vehicle_id, part_definition_id , part_price.price, core_price),
    )
    vehicle_part_id = cur.lastrowid
    assert vehicle_part_id is not None
    return vehicle_part_id

def mark_vehicle_researched(conn: sqlite3.Connection, vehicle_id: int, researched_at: str | None = None) -> None:
    if researched_at is None:
        conn.execute(
            """
            UPDATE vehicles
            SET last_researched_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (vehicle_id,),
        )
        return

    conn.execute(
        """
        UPDATE vehicles
        SET last_researched_at = ?
        WHERE id = ?
        """,
        (researched_at, vehicle_id),
    )

def get_vehicle_part_market_context(
    conn: sqlite3.Connection,
    vehicle_part_id: int | None = None,
    vehicle_vin: str | None = None,
    vehicle_url: str | None = None,
) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT
            vp.id AS vehicle_part_id,
            vp.kenny_price,
            vp.core_price,
            vp.currency AS part_currency,
            pd.id AS part_id,
            pd.name_en AS part_name,
            v.id AS vehicle_id,
            v.vin,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.generation,
            v.platform
        FROM vehicle_parts vp
        JOIN part_definitions pd ON pd.id = vp.part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        WHERE vp.id = ? OR v.vin = ? OR v.vehicle_url = ?
        """,
        (vehicle_part_id, vehicle_vin, vehicle_url),
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown vehicle_part_id: {vehicle_part_id}")
    return row

def get_vehicle_header(conn: sqlite3.Connection, vehicle_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            v.id AS vehicle_id,
            v.year, v.make, v.model, v.trim,
            v.branch_id, v.date_added, v.first_seen_at, v.vehicle_url,
            COALESCE(b.name, 'Unknown Branch') AS branch_name,
            (
                SELECT vi.image_url FROM vehicle_images vi
                WHERE vi.vehicle_id = v.id
                ORDER BY CASE WHEN vi.image_type = 'listing' THEN 0 ELSE 1 END, vi.id
                LIMIT 1
            ) AS image_url
        FROM vehicles v
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE v.id = ?
        """,
        (vehicle_id,),
    ).fetchone()
    return dict(row) if row is not None else None

def list_part_catalog(conn: sqlite3.Connection, search: str | None = None, limit: int = 600) -> list[dict]:
    query = """
        SELECT pd.id AS part_id, pd.name_en AS part_name, pc.name AS category
        FROM part_definitions pd
        LEFT JOIN part_categories pc ON pc.id = pd.category_id
    """
    parameters: list[object] = []
    normalized_search = _normalize_text(search)
    if normalized_search is not None:
        query += " WHERE LOWER(pd.name_en) LIKE ?"
        parameters.append(f"%{normalized_search.lower()}%")
    query += " ORDER BY pd.name_en LIMIT ?"
    parameters.append(_safe_limit(limit))
    rows = conn.execute(query, tuple(parameters)).fetchall()
    return [dict(row) for row in rows]

def get_vehicle_part_by_name(conn: sqlite3.Connection, vehicle_id: int, part_name: str) -> dict | None:
    normalized = _normalize_text(part_name)
    if normalized is None:
        return None
    row = conn.execute(
        """
        SELECT vp.id AS vehicle_part_id, pd.name_en AS part_name,
               vp.kenny_price AS yard_price, vp.core_price
        FROM vehicle_parts vp
        JOIN part_definitions pd ON pd.id = vp.part_id
        WHERE vp.vehicle_id = ?
          AND LOWER(pd.name_en) = LOWER(?)
        ORDER BY vp.id
        LIMIT 1
        """,
        (vehicle_id, normalized),
    ).fetchone()
    return dict(row) if row is not None else None

def get_vehicle_part_context(conn: sqlite3.Connection, vehicle_part_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            vp.id AS vehicle_part_id,
            pd.name_en AS part_name,
            vp.kenny_price AS yard_price,
            vp.core_price,
            v.id AS vehicle_id,
            v.year, v.make, v.model, v.trim,
            v.research_fingerprint AS vehicle_fingerprint,
            v.branch_id
        FROM vehicle_parts vp
        JOIN part_definitions pd ON pd.id = vp.part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        WHERE vp.id = ?
        LIMIT 1
        """,
        (vehicle_part_id,),
    ).fetchone()
    return dict(row) if row is not None else None

def get_vehicle_primary_image(conn: sqlite3.Connection, vehicle_id: int) -> str | None:
    row = conn.execute(
        """
        SELECT vi.image_url
        FROM vehicle_images vi
        WHERE vi.vehicle_id = ?
        ORDER BY CASE WHEN vi.image_type = 'listing' THEN 0 ELSE 1 END, vi.id
        LIMIT 1
        """,
        (vehicle_id,),
    ).fetchone()
    if row is None:
        return None
    return row["image_url"]

__all__ = [
    'upsert_vehicle',
    'insert_vehicle_snapshot',
    'insert_vehicle_images',
    'upsert_vehicle_option',
    'upsert_part_definition',
    'infer_position',
    'upsert_vehicle_part',
    'mark_vehicle_researched',
    'get_vehicle_part_market_context',
    'get_vehicle_header',
    'list_part_catalog',
    'get_vehicle_part_by_name',
    'get_vehicle_part_context',
    'get_vehicle_primary_image'
]
