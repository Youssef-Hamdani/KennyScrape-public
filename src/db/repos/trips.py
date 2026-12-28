"""Operator trip repository functions."""

from ._shared import *

def create_operator_trip(
    conn: sqlite3.Connection,
    branch_id: int | None = None,
    entry_fee: float | None = None,
    gas_cost: float | None = None,
    notes: str | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO operator_trips (
            branch_id,
            entry_fee,
            gas_cost,
            notes
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            branch_id,
            entry_fee,
            gas_cost,
            _normalize_text(notes),
        ),
    )
    trip_id = cur.lastrowid
    assert trip_id is not None
    return int(trip_id)

def complete_operator_trip(conn: sqlite3.Connection, trip_id: int, notes: str | None = None) -> None:
    _update_operator_trip_status(conn, trip_id, status="completed", notes=notes)

def cancel_operator_trip(conn: sqlite3.Connection, trip_id: int, notes: str | None = None) -> None:
    _update_operator_trip_status(conn, trip_id, status="cancelled", notes=notes)

def add_opportunity_to_trip(conn: sqlite3.Connection, trip_id: int, opportunity_id: int) -> None:
    opportunity_row = conn.execute(
        """
        SELECT
            o.id AS opportunity_id,
            o.vehicle_id,
            o.vehicle_part_id,
            COALESCE(o.operator_status, 'open') AS operator_status
        FROM opportunities o
        WHERE o.id = ?
        LIMIT 1
        """,
        (opportunity_id,),
    ).fetchone()
    if opportunity_row is None:
        raise ValueError(f"Unknown opportunity_id: {opportunity_id}")

    conn.execute(
        """
        INSERT INTO operator_trip_items (
            trip_id,
            opportunity_id,
            vehicle_id,
            vehicle_part_id,
            status
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(trip_id, opportunity_id) DO UPDATE SET
            vehicle_id = excluded.vehicle_id,
            vehicle_part_id = excluded.vehicle_part_id,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            trip_id,
            opportunity_id,
            opportunity_row["vehicle_id"],
            opportunity_row["vehicle_part_id"],
            _derive_trip_item_status_from_operator_status(opportunity_row["operator_status"]),
        ),
    )

def update_trip_item_status(conn: sqlite3.Connection, trip_id: int, opportunity_id: int, status: str) -> None:
    normalized_status = _normalize_trip_item_status(status)
    cur = conn.execute(
        """
        UPDATE operator_trip_items
        SET status = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE trip_id = ?
          AND opportunity_id = ?
        """,
        (normalized_status, trip_id, opportunity_id),
    )
    if cur.rowcount == 0:
        raise ValueError(
            f"Trip item not found for trip_id={trip_id}, opportunity_id={opportunity_id}"
        )

def get_active_operator_trip(conn: sqlite3.Connection, branch_id: int | None = None) -> dict | None:
    query = """
        SELECT
            ot.id,
            ot.branch_id,
            ot.started_at,
            ot.ended_at,
            ot.status,
            ot.entry_fee,
            ot.gas_cost,
            ot.notes,
            ot.created_at,
            b.name AS branch_name,
            COUNT(oti.id) AS item_count
        FROM operator_trips ot
        LEFT JOIN branches b ON b.id = ot.branch_id
        LEFT JOIN operator_trip_items oti ON oti.trip_id = ot.id
        WHERE ot.status = 'active'
    """
    parameters: list[object] = []
    if branch_id is not None:
        query += " AND ot.branch_id = ?"
        parameters.append(branch_id)
    query += """
        GROUP BY ot.id, ot.branch_id, ot.started_at, ot.ended_at, ot.status, ot.entry_fee, ot.gas_cost, ot.notes, ot.created_at, b.name
        ORDER BY ot.started_at DESC, ot.id DESC
        LIMIT 1
    """
    row = conn.execute(query, tuple(parameters)).fetchone()
    if row is None:
        return None
    return dict(row)

def get_operator_trip_summary(conn: sqlite3.Connection, trip_id: int) -> dict | None:
    trip_row = conn.execute(
        """
        SELECT
            ot.id,
            ot.branch_id,
            ot.started_at,
            ot.ended_at,
            ot.status,
            ot.entry_fee,
            ot.gas_cost,
            ot.notes,
            ot.created_at,
            b.name AS branch_name
        FROM operator_trips ot
        LEFT JOIN branches b ON b.id = ot.branch_id
        WHERE ot.id = ?
        LIMIT 1
        """,
        (trip_id,),
    ).fetchone()
    if trip_row is None:
        return None

    item_rows = conn.execute(
        """
        SELECT
            oti.id AS trip_item_id,
            oti.trip_id,
            oti.opportunity_id,
            oti.vehicle_id,
            oti.vehicle_part_id,
            oti.status AS trip_item_status,
            oti.added_at,
            oti.updated_at,
            o.part_name,
            o.score,
            o.estimated_net_profit,
            o.confidence,
            o.urgency_score,
            o.scoring_trace_json,
            COALESCE(o.operator_status, 'open') AS operator_status,
            v.year,
            v.make,
            v.model,
            v.trim,
            b.name AS branch_name
        FROM operator_trip_items oti
        JOIN opportunities o ON o.id = oti.opportunity_id
        LEFT JOIN vehicles v ON v.id = COALESCE(oti.vehicle_id, o.vehicle_id)
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE oti.trip_id = ?
        ORDER BY
            COALESCE(o.urgency_score, 0) DESC,
            COALESCE(o.score, 0) DESC,
            oti.id DESC
        """,
        (trip_id,),
    ).fetchall()

    items = [dict(row) for row in item_rows]
    status_counts = {status: 0 for status in ["planned", "checked", "pulled", "skipped", "closed"]}
    estimated_total_net = 0.0
    estimated_total_resale = 0.0
    for item in items:
        item_status = item.get("trip_item_status") or "planned"
        if item_status in status_counts:
            status_counts[item_status] += 1
        estimated_total_net += float(item.get("estimated_net_profit") or 0.0)
        scoring_trace = _json_loads(item.get("scoring_trace_json"), {})
        estimated_total_resale += float(scoring_trace.get("estimated_resale") or 0.0)

    return {
        **dict(trip_row),
        "items": items,
        "status_counts": status_counts,
        "estimated_total_net": estimated_total_net,
        "estimated_total_resale": estimated_total_resale,
    }

def list_operator_trips(conn: sqlite3.Connection, status: str | None = None, limit: int = 20) -> list[dict]:
    query = """
        SELECT
            ot.id,
            ot.branch_id,
            ot.started_at,
            ot.ended_at,
            ot.status,
            ot.entry_fee,
            ot.gas_cost,
            ot.notes,
            ot.created_at,
            b.name AS branch_name,
            COUNT(oti.id) AS item_count
        FROM operator_trips ot
        LEFT JOIN branches b ON b.id = ot.branch_id
        LEFT JOIN operator_trip_items oti ON oti.trip_id = ot.id
    """
    parameters: list[object] = []
    normalized_status = _normalize_trip_status_or_none(status)
    if normalized_status is not None:
        query += " WHERE ot.status = ?"
        parameters.append(normalized_status)
    query += """
        GROUP BY ot.id, ot.branch_id, ot.started_at, ot.ended_at, ot.status, ot.entry_fee, ot.gas_cost, ot.notes, ot.created_at, b.name
        ORDER BY ot.started_at DESC, ot.id DESC
        LIMIT ?
    """
    rows = conn.execute(query, (*parameters, _safe_limit(limit))).fetchall()
    return [dict(row) for row in rows]

__all__ = [
    'create_operator_trip',
    'complete_operator_trip',
    'cancel_operator_trip',
    'add_opportunity_to_trip',
    'update_trip_item_status',
    'get_active_operator_trip',
    'get_operator_trip_summary',
    'list_operator_trips'
]
