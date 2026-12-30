"""SQLite connection setup and runtime migrations for local project databases."""

import sqlite3
from pathlib import Path


# Create a SQLite connection with the project defaults enabled.
def get_connection(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Create base tables/views/triggers, then apply lightweight migrations.
def initialize_database(conn: sqlite3.Connection, schema_path: str | Path) -> None:
    schema_sql = Path(schema_path).read_text(encoding="utf-8")
    # Upgrade old databases first. A new or half-created one has nothing to upgrade yet.
    if _table_exists(conn, "branches") and _table_exists(conn, "vehicles"):
        _apply_runtime_migrations(conn)
    conn.executescript(schema_sql)
    _apply_runtime_migrations(conn)
    conn.commit()


# Patch older local databases forward without requiring manual rebuilds.
def _apply_runtime_migrations(conn: sqlite3.Connection) -> None:
    # Older local databases may predate these Sprint 1 ingestion columns.
    if _table_exists(conn, "branches") and not _column_exists(conn, "branches", "source_branch_id"):
        conn.execute("ALTER TABLE branches ADD COLUMN source_branch_id TEXT")

    if _table_exists(conn, "scrape_runs") and not _column_exists(conn, "scrape_runs", "config_json"):
        conn.execute("ALTER TABLE scrape_runs ADD COLUMN config_json TEXT")

    if _table_exists(conn, "scrape_run_branches") and not _column_exists(conn, "scrape_run_branches", "search_url"):
        conn.execute("ALTER TABLE scrape_run_branches ADD COLUMN search_url TEXT")

    vehicle_columns = {
        "trim": "TEXT",
        "generation": "TEXT",
        "platform": "TEXT",
        "vin_decoded_at": "TEXT",
        "last_researched_at": "TEXT",
        "research_fingerprint": "TEXT",
        "base_vehicle_signature": "TEXT",
    }
    if _table_exists(conn, "vehicles"):
        for column_name, column_type in vehicle_columns.items():
            if not _column_exists(conn, "vehicles", column_name):
                conn.execute(f"ALTER TABLE vehicles ADD COLUMN {column_name} {column_type}")

    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_branches_source_branch_id
        ON branches(source_branch_id)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_vehicles_research_fingerprint
        ON vehicles(research_fingerprint)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_vehicles_base_vehicle_signature
        ON vehicles(base_vehicle_signature)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_vehicles_last_researched_at
        ON vehicles(last_researched_at)
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_part_definitions_unique_uncategorized_name
        ON part_definitions(name_en)
        WHERE category_id IS NULL
        """
    )

    opportunity_columns = {
        "vehicle_id": "INTEGER",
        "part_name": "TEXT",
        "score": "REAL",
        "reason": "TEXT",
        "market_summary_json": "TEXT",
        "triage_trace_json": "TEXT",
        "market_trace_json": "TEXT",
        "scoring_trace_json": "TEXT",
        "opportunity_lane": "TEXT",
        "opportunity_type": "TEXT",
        "evidence_status": "TEXT",
        "what_to_verify_in_yard": "TEXT",
        "data_to_collect": "TEXT",
    }
    if _table_exists(conn, "opportunities"):
        for column_name, column_type in opportunity_columns.items():
            if not _column_exists(conn, "opportunities", column_name):
                conn.execute(f"ALTER TABLE opportunities ADD COLUMN {column_name} {column_type}")
        if not _column_exists(conn, "opportunities", "operator_status"):
            conn.execute("ALTER TABLE opportunities ADD COLUMN operator_status TEXT DEFAULT 'open'")
        if not _column_exists(conn, "opportunities", "operator_status_updated_at"):
            conn.execute("ALTER TABLE opportunities ADD COLUMN operator_status_updated_at TEXT")
        if not _column_exists(conn, "opportunities", "operator_notes"):
            conn.execute("ALTER TABLE opportunities ADD COLUMN operator_notes TEXT")
        if not _column_exists(conn, "opportunities", "data_origin"):
            # Older rows predate test/real separation; treat them as real pipeline data.
            conn.execute(
                "ALTER TABLE opportunities ADD COLUMN data_origin TEXT NOT NULL DEFAULT 'pipeline'"
            )
        conn.execute(
            """
            UPDATE opportunities
            SET operator_status = COALESCE(operator_status, 'open')
            WHERE operator_status IS NULL
            """
        )
        conn.execute(
            """
            UPDATE opportunities
            SET data_origin = COALESCE(data_origin, 'pipeline')
            WHERE data_origin IS NULL
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_opportunities_data_origin
            ON opportunities(data_origin)
            """
        )

    if _table_exists(conn, "catalog_part_intelligence"):
        for column_name in ("part_grade", "image_url"):
            if not _column_exists(conn, "catalog_part_intelligence", column_name):
                conn.execute(f"ALTER TABLE catalog_part_intelligence ADD COLUMN {column_name} TEXT")

    if _table_exists(conn, "field_feedback") and not _column_exists(conn, "field_feedback", "source"):
        conn.execute("ALTER TABLE field_feedback ADD COLUMN source TEXT DEFAULT 'operator'")

    if _table_exists(conn, "opportunity_failures") and not _column_exists(conn, "opportunity_failures", "source"):
        conn.execute("ALTER TABLE opportunity_failures ADD COLUMN source TEXT DEFAULT 'operator'")

    if not _table_exists(conn, "operator_trips"):
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS operator_trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                branch_id INTEGER,
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                entry_fee REAL,
                gas_cost REAL,
                notes TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (branch_id) REFERENCES branches(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_operator_trips_branch_id
            ON operator_trips(branch_id);
            CREATE INDEX IF NOT EXISTS idx_operator_trips_status
            ON operator_trips(status);
            """
        )

    if not _table_exists(conn, "operator_trip_items"):
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS operator_trip_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id INTEGER NOT NULL,
                opportunity_id INTEGER NOT NULL,
                vehicle_id INTEGER,
                vehicle_part_id INTEGER,
                status TEXT NOT NULL DEFAULT 'planned',
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT,
                FOREIGN KEY (trip_id) REFERENCES operator_trips(id) ON DELETE CASCADE,
                FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE CASCADE,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
                FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL,
                UNIQUE (trip_id, opportunity_id)
            );
            CREATE INDEX IF NOT EXISTS idx_operator_trip_items_trip_id
            ON operator_trip_items(trip_id);
            CREATE INDEX IF NOT EXISTS idx_operator_trip_items_opportunity_id
            ON operator_trip_items(opportunity_id);
            """
        )

    if not _table_exists(conn, "market_research_queue_items"):
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS market_research_queue_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                opportunity_id INTEGER,
                vehicle_part_id INTEGER NOT NULL,
                part_name TEXT NOT NULL,
                request_kind TEXT NOT NULL
                    CHECK (request_kind IN ('discovery_opportunity', 'vehicle_part')),
                status TEXT NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'researching', 'completed', 'failed')),
                result_opportunity_id INTEGER,
                result_evidence_status TEXT,
                result_message TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                started_at TEXT,
                finished_at TEXT,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,
                FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE CASCADE,
                FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE CASCADE,
                FOREIGN KEY (result_opportunity_id) REFERENCES opportunities(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_vehicle_id
            ON market_research_queue_items(vehicle_id);
            CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_status
            ON market_research_queue_items(status);
            CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_opportunity_id
            ON market_research_queue_items(opportunity_id);
            CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_vehicle_part_id
            ON market_research_queue_items(vehicle_part_id);
            """
        )


# Return whether a SQLite table already contains a named column.
def _column_exists(conn: sqlite3.Connection, table_name: str, column_name: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(row["name"] == column_name for row in rows)


# Return whether a table exists before migration code touches it.
def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table'
          AND name = ?
        """,
        (table_name,),
    ).fetchone()
    return row is not None
