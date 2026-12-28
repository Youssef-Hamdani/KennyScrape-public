"""Market research queue repository functions."""

from ._shared import *

def enqueue_market_research_item(
    conn: sqlite3.Connection,
    *,
    vehicle_id: int,
    vehicle_part_id: int,
    part_name: str,
    request_kind: str,
    opportunity_id: int | None = None,
) -> dict:
    normalized_request_kind = _normalize_market_research_request_kind(request_kind)
    normalized_part_name = _normalize_text(part_name)
    if normalized_part_name is None:
        raise ValueError("part_name must not be empty.")

    existing_row = conn.execute(
        """
        SELECT
            id,
            vehicle_id,
            opportunity_id,
            vehicle_part_id,
            part_name,
            request_kind,
            status,
            result_opportunity_id,
            result_evidence_status,
            result_message,
            error_message,
            created_at,
            started_at,
            finished_at
        FROM market_research_queue_items
        WHERE vehicle_id = ?
          AND vehicle_part_id = ?
          AND request_kind = ?
          AND COALESCE(opportunity_id, 0) = COALESCE(?, 0)
          AND status IN ('queued', 'researching')
        ORDER BY id DESC
        LIMIT 1
        """,
        (vehicle_id, vehicle_part_id, normalized_request_kind, opportunity_id),
    ).fetchone()
    if existing_row is not None:
        return {**dict(existing_row), "created": False}

    cur = conn.execute(
        """
        INSERT INTO market_research_queue_items (
            vehicle_id,
            opportunity_id,
            vehicle_part_id,
            part_name,
            request_kind,
            status
        )
        VALUES (?, ?, ?, ?, ?, 'queued')
        """,
        (
            vehicle_id,
            opportunity_id,
            vehicle_part_id,
            normalized_part_name,
            normalized_request_kind,
        ),
    )
    queue_item_id = cur.lastrowid
    assert queue_item_id is not None
    created_row = conn.execute(
        """
        SELECT
            id,
            vehicle_id,
            opportunity_id,
            vehicle_part_id,
            part_name,
            request_kind,
            status,
            result_opportunity_id,
            result_evidence_status,
            result_message,
            error_message,
            created_at,
            started_at,
            finished_at
        FROM market_research_queue_items
        WHERE id = ?
        LIMIT 1
        """,
        (queue_item_id,),
    ).fetchone()
    assert created_row is not None
    return {**dict(created_row), "created": True}

def list_market_research_queue_items(
    conn: sqlite3.Connection,
    *,
    vehicle_id: int,
    include_finished: bool = True,
    limit: int = 30,
) -> list[dict]:
    query = """
        SELECT
            mrqi.id,
            mrqi.vehicle_id,
            mrqi.opportunity_id,
            mrqi.vehicle_part_id,
            mrqi.part_name,
            mrqi.request_kind,
            mrqi.status,
            mrqi.result_opportunity_id,
            mrqi.result_evidence_status,
            mrqi.result_message,
            mrqi.error_message,
            mrqi.created_at,
            mrqi.started_at,
            mrqi.finished_at,
            o.reason AS result_reason
        FROM market_research_queue_items mrqi
        LEFT JOIN opportunities o ON o.id = mrqi.result_opportunity_id
        WHERE mrqi.vehicle_id = ?
    """
    parameters: list[object] = [vehicle_id]
    if not include_finished:
        query += " AND mrqi.status IN ('queued', 'researching')"
    query += """
        ORDER BY
            CASE mrqi.status
                WHEN 'researching' THEN 0
                WHEN 'queued' THEN 1
                WHEN 'completed' THEN 2
                ELSE 3
            END,
            mrqi.id DESC
        LIMIT ?
    """
    parameters.append(_safe_limit(limit))
    rows = conn.execute(query, tuple(parameters)).fetchall()
    return [dict(row) for row in rows]

def claim_next_market_research_queue_item(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        """
        SELECT
            id,
            vehicle_id,
            opportunity_id,
            vehicle_part_id,
            part_name,
            request_kind,
            status,
            result_opportunity_id,
            result_evidence_status,
            result_message,
            error_message,
            created_at,
            started_at,
            finished_at
        FROM market_research_queue_items
        WHERE status = 'queued'
        ORDER BY id ASC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None

    queue_item_id = int(row["id"])
    cur = conn.execute(
        """
        UPDATE market_research_queue_items
        SET status = 'researching',
            started_at = CURRENT_TIMESTAMP,
            error_message = NULL
        WHERE id = ?
          AND status = 'queued'
        """,
        (queue_item_id,),
    )
    if cur.rowcount == 0:
        return None

    claimed_row = conn.execute(
        """
        SELECT
            id,
            vehicle_id,
            opportunity_id,
            vehicle_part_id,
            part_name,
            request_kind,
            status,
            result_opportunity_id,
            result_evidence_status,
            result_message,
            error_message,
            created_at,
            started_at,
            finished_at
        FROM market_research_queue_items
        WHERE id = ?
        LIMIT 1
        """,
        (queue_item_id,),
    ).fetchone()
    if claimed_row is None:
        return None
    return dict(claimed_row)

def update_market_research_queue_item_status(
    conn: sqlite3.Connection,
    queue_item_id: int,
    *,
    status: str,
    result_opportunity_id: int | None = None,
    result_evidence_status: str | None = None,
    result_message: str | None = None,
    error_message: str | None = None,
) -> None:
    normalized_status = _normalize_market_research_queue_status(status)
    cur = conn.execute(
        """
        UPDATE market_research_queue_items
        SET status = ?,
            result_opportunity_id = COALESCE(?, result_opportunity_id),
            result_evidence_status = COALESCE(?, result_evidence_status),
            result_message = COALESCE(?, result_message),
            error_message = ?,
            finished_at = CASE
                WHEN ? IN ('completed', 'failed') THEN CURRENT_TIMESTAMP
                ELSE finished_at
            END
        WHERE id = ?
        """,
        (
            normalized_status,
            result_opportunity_id,
            _normalize_text(result_evidence_status),
            _normalize_text(result_message),
            _normalize_text(error_message),
            normalized_status,
            queue_item_id,
        ),
    )
    if cur.rowcount == 0:
        raise ValueError(f"Unknown queue_item_id: {queue_item_id}")

def count_market_research_queue_items(conn: sqlite3.Connection, *, vehicle_id: int) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT
            status,
            COUNT(*) AS item_count
        FROM market_research_queue_items
        WHERE vehicle_id = ?
        GROUP BY status
        """,
        (vehicle_id,),
    ).fetchall()
    counts = {status: 0 for status in _ALLOWED_MARKET_RESEARCH_QUEUE_STATUSES}
    for row in rows:
        status = row["status"]
        if status in counts:
            counts[status] = int(row["item_count"] or 0)
    return counts

__all__ = [
    'enqueue_market_research_item',
    'list_market_research_queue_items',
    'claim_next_market_research_queue_item',
    'update_market_research_queue_item_status',
    'count_market_research_queue_items'
]
