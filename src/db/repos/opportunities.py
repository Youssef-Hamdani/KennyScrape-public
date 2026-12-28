"""Opportunity listing and operator board repository functions."""

from ._shared import *

def list_open_opportunity_branches(
    conn: sqlite3.Connection,
    *,
    include_closed: bool = False,
    include_test_data: bool = False,
) -> list[dict]:
    operator_status_filter = _build_operator_status_filter(include_closed=include_closed)
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    rows = conn.execute(
        f"""
        SELECT
            b.id AS branch_id,
            COALESCE(b.name, 'Unknown Branch') AS branch_name,
            COUNT(o.id) AS open_opportunity_count,
            SUM(COALESCE(o.estimated_net_profit, 0)) AS total_estimated_net_profit,
            MAX(COALESCE(o.score, 0)) AS highest_score,
            SUM(CASE WHEN COALESCE(o.operator_status, 'open') = 'open' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN COALESCE(o.operator_status, 'open') = 'planned' THEN 1 ELSE 0 END) AS planned_count,
            SUM(CASE WHEN COALESCE(o.operator_status, 'open') = 'checked' THEN 1 ELSE 0 END) AS checked_count,
            SUM(CASE WHEN COALESCE(o.operator_status, 'open') = 'pulled' THEN 1 ELSE 0 END) AS pulled_count,
            SUM(CASE WHEN COALESCE(o.operator_status, 'open') = 'skipped' THEN 1 ELSE 0 END) AS skipped_count,
            SUM(CASE WHEN COALESCE(o.operator_status, 'open') = 'closed' THEN 1 ELSE 0 END) AS closed_count
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE o.status IN ('candidate', 'attempted')
          AND {operator_status_filter}
          AND {data_origin_filter}
        GROUP BY b.id, b.name
        ORDER BY highest_score DESC, total_estimated_net_profit DESC, branch_name ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]

def get_open_opportunities_for_branch(
    conn: sqlite3.Connection,
    branch_id: int,
    *,
    include_closed: bool = False,
    include_test_data: bool = False,
) -> list[dict]:
    operator_status_filter = _build_operator_status_filter(include_closed=include_closed)
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    rows = conn.execute(
        f"""
        SELECT
            o.id AS opportunity_id,
            o.vehicle_id,
            o.vehicle_part_id,
            o.part_name,
            o.score,
            o.reason,
            o.market_summary_json,
            o.triage_trace_json,
            o.market_trace_json,
            o.scoring_trace_json,
            o.opportunity_lane,
            o.opportunity_type,
            o.evidence_status,
            o.estimated_net_profit,
            o.confidence,
            o.urgency_score,
            COALESCE(o.operator_status, 'open') AS operator_status,
            o.operator_status_updated_at,
            o.operator_notes,
            o.created_at,
            o.status,
            vp.kenny_price,
            vp.core_price,
            vp.actual_position,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.research_fingerprint AS vehicle_fingerprint,
            v.vehicle_url,
            v.branch_id,
            b.name AS branch_name
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE o.status IN ('candidate', 'attempted')
          AND {operator_status_filter}
          AND {data_origin_filter}
          AND v.branch_id = ?
        ORDER BY
            COALESCE(o.urgency_score, 0) DESC,
            COALESCE(o.score, 0) DESC,
            COALESCE(o.confidence, 0) DESC,
            o.id DESC
        """,
        (branch_id,),
    ).fetchall()
    return [dict(row) for row in rows]

def get_promising_vehicles_for_branch(
    conn: sqlite3.Connection,
    branch_id: int,
    limit: int = 10,
    include_closed: bool = False,
    include_test_data: bool = False,
) -> list[dict]:
    operator_status_filter = _build_operator_status_filter(include_closed=include_closed)
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    rows = conn.execute(
        f"""
        SELECT
            o.id AS opportunity_id,
            v.id AS vehicle_id,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.branch_id,
            v.vehicle_url,
            b.name AS branch_name,
            (
                SELECT vi.image_url
                FROM vehicle_images vi
                WHERE vi.vehicle_id = v.id
                ORDER BY CASE WHEN vi.image_type = 'listing' THEN 0 ELSE 1 END, vi.id
                LIMIT 1
            ) AS image_url,
            o.score,
            o.urgency_score,
            o.confidence,
            o.estimated_net_profit,
            o.opportunity_lane,
            o.evidence_status,
            COALESCE(o.operator_status, 'open') AS operator_status,
            o.market_summary_json,
            o.scoring_trace_json
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE o.status IN ('candidate', 'attempted')
          AND {operator_status_filter}
          AND {data_origin_filter}
          AND v.branch_id = ?
        """,
        (branch_id,),
    ).fetchall()

    vehicles: dict[int, dict] = {}
    order: list[int] = []
    for row in rows:
        vehicle_id = row["vehicle_id"]
        vehicle = vehicles.get(vehicle_id)
        if vehicle is None:
            vehicle = {
                "vehicle_id": vehicle_id,
                "year": row["year"],
                "make": row["make"],
                "model": row["model"],
                "trim": row["trim"],
                "branch_id": row["branch_id"],
                "branch_name": row["branch_name"],
                "image_url": row["image_url"],
                "vehicle_url": row["vehicle_url"],
                "source_url": row["vehicle_url"],
                "opportunity_count": 0,
                "exploit_count": 0,
                "explore_count": 0,
                "estimated_total_net": 0.0,
                "estimated_total_resale": 0.0,
                "best_final_score": None,
                "best_urgency": None,
                "best_confidence": None,
                "has_contradiction": False,
                "memory_risk_level": None,
                "operator_statuses": {
                    status: 0 for status in sorted(_ALLOWED_OPERATOR_STATUSES)
                },
            }
            vehicles[vehicle_id] = vehicle
            order.append(vehicle_id)

        vehicle["opportunity_count"] += 1
        lane = _normalize_text(row["opportunity_lane"])
        if lane == "exploit":
            vehicle["exploit_count"] += 1
        elif lane == "explore":
            vehicle["explore_count"] += 1

        vehicle["estimated_total_net"] += float(row["estimated_net_profit"] or 0.0)
        vehicle["estimated_total_resale"] += _opportunity_estimated_resale(row)

        vehicle["best_final_score"] = _max_optional(vehicle["best_final_score"], row["score"])
        vehicle["best_urgency"] = _max_optional(vehicle["best_urgency"], row["urgency_score"])
        vehicle["best_confidence"] = _max_optional(vehicle["best_confidence"], row["confidence"])

        scoring_trace = _json_loads(row["scoring_trace_json"], {})
        contradiction = _json_loads(scoring_trace.get("market_memory_contradiction"), {})
        if contradiction.get("has_contradiction"):
            vehicle["has_contradiction"] = True
        memory_context = _json_loads(scoring_trace.get("memory_context_json"), {})
        vehicle["memory_risk_level"] = _riskier_memory_level(
            vehicle["memory_risk_level"], memory_context.get("memory_risk_level")
        )

        status = row["operator_status"]
        if status in vehicle["operator_statuses"]:
            vehicle["operator_statuses"][status] += 1

    grouped = [vehicles[vehicle_id] for vehicle_id in order]
    grouped.sort(
        key=lambda vehicle: (
            vehicle["best_urgency"] if vehicle["best_urgency"] is not None else -1.0,
            vehicle["best_final_score"] if vehicle["best_final_score"] is not None else -1.0,
            vehicle["estimated_total_net"],
        ),
        reverse=True,
    )
    return grouped[: _safe_limit(limit)]

def list_all_vehicles_with_counts(
    conn: sqlite3.Connection,
    *,
    branch_id: int | None = None,
    sort: str = "newest",
    limit: int | None = None,
    include_test_data: bool = False,
) -> list[dict]:
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    order_by = _VEHICLE_CATALOGUE_SORTS.get(sort, _VEHICLE_CATALOGUE_SORTS["newest"])

    parameters: list[object] = []
    branch_clause = ""
    if branch_id is not None:
        branch_clause = "WHERE v.branch_id = ?"
        parameters.append(branch_id)

    limit_clause = ""
    if limit is not None:
        limit_clause = "LIMIT ?"
        parameters.append(_safe_limit(limit))

    rows = conn.execute(
        f"""
        SELECT
            v.id AS vehicle_id,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.branch_id,
            v.date_added,
            v.first_seen_at,
            COALESCE(b.name, 'Unknown Branch') AS branch_name,
            (
                SELECT vi.image_url FROM vehicle_images vi
                WHERE vi.vehicle_id = v.id
                ORDER BY CASE WHEN vi.image_type = 'listing' THEN 0 ELSE 1 END, vi.id
                LIMIT 1
            ) AS image_url,
            v.vehicle_url,
            (SELECT COUNT(*) FROM vehicles v2 WHERE v2.make = v.make AND v2.model = v.model) AS mm_commonness,
            COUNT(o.id) AS opportunity_count,
            SUM(CASE WHEN o.opportunity_type IN ('validated', 'experiment') THEN 1 ELSE 0 END) AS researched_count,
            SUM(CASE WHEN o.opportunity_type = 'discovery' THEN 1 ELSE 0 END) AS discovery_count
        FROM vehicles v
        LEFT JOIN branches b ON b.id = v.branch_id
        LEFT JOIN opportunities o
            ON o.vehicle_id = v.id
            AND o.status IN ('candidate', 'attempted')
            AND {data_origin_filter}
        {branch_clause}
        GROUP BY v.id
        ORDER BY {order_by}
        {limit_clause}
        """,
        tuple(parameters),
    ).fetchall()
    return [dict(row) for row in rows]

def get_opportunity_id_for_vehicle_part(conn: sqlite3.Connection, vehicle_id: int, vehicle_part_id: int) -> int | None:
    row = conn.execute(
        """
        SELECT id FROM opportunities
        WHERE vehicle_id = ? AND vehicle_part_id = ?
          AND status IN ('candidate', 'attempted')
        ORDER BY id DESC
        LIMIT 1
        """,
        (vehicle_id, vehicle_part_id),
    ).fetchone()
    return int(row["id"]) if row is not None else None

def get_vehicle_operator_opportunities(
    conn: sqlite3.Connection,
    vehicle_id: int,
    include_closed: bool = False,
    include_test_data: bool = False,
) -> list[dict]:
    operator_status_filter = _build_operator_status_filter(include_closed=include_closed)
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    rows = conn.execute(
        f"""
        SELECT
            o.id AS opportunity_id,
            o.vehicle_id,
            o.vehicle_part_id,
            o.part_name,
            o.score,
            o.reason,
            o.reasoning,
            o.market_summary_json,
            o.triage_trace_json,
            o.market_trace_json,
            o.scoring_trace_json,
            o.opportunity_lane,
            o.opportunity_type,
            o.evidence_status,
            o.what_to_verify_in_yard,
            o.data_to_collect,
            o.estimated_net_profit,
            o.confidence,
            o.urgency_score,
            COALESCE(o.operator_status, 'open') AS operator_status,
            o.operator_status_updated_at,
            o.operator_notes,
            o.status,
            o.created_at,
            vp.kenny_price,
            vp.core_price,
            vp.actual_position,
            pd.name_en AS canonical_part_name,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.research_fingerprint AS vehicle_fingerprint,
            v.vehicle_url,
            v.date_added,
            v.branch_id,
            b.name AS branch_name
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN part_definitions pd ON pd.id = vp.part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE o.status IN ('candidate', 'attempted')
          AND {operator_status_filter}
          AND {data_origin_filter}
          AND v.id = ?
        ORDER BY
            CASE o.opportunity_lane
                WHEN 'exploit' THEN 0
                WHEN 'explore' THEN 1
                ELSE 2
            END,
            COALESCE(o.urgency_score, 0) DESC,
            COALESCE(o.score, 0) DESC,
            COALESCE(o.estimated_net_profit, 0) DESC,
            o.id DESC
        """,
        (vehicle_id,),
    ).fetchall()
    return [dict(row) for row in rows]

def get_opportunity_detail(conn: sqlite3.Connection, opportunity_id: int) -> dict | None:
    return get_operator_opportunity_by_id(conn, opportunity_id)

def update_opportunity_operator_status(
    conn: sqlite3.Connection,
    opportunity_id: int,
    status: str,
    notes: str | None = None,
) -> None:
    normalized_status = _normalize_operator_status(status)
    normalized_notes = _normalize_text(notes)
    cur = conn.execute(
        """
        UPDATE opportunities
        SET operator_status = ?,
            operator_status_updated_at = CURRENT_TIMESTAMP,
            operator_notes = COALESCE(?, operator_notes)
        WHERE id = ?
        """,
        (normalized_status, normalized_notes, opportunity_id),
    )
    if cur.rowcount == 0:
        raise ValueError(f"Unknown opportunity_id: {opportunity_id}")

def get_open_operator_opportunities(
    conn: sqlite3.Connection,
    include_closed: bool = False,
    include_test_data: bool = False,
) -> list[dict]:
    operator_status_filter = _build_operator_status_filter(include_closed=include_closed)
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    rows = conn.execute(
        f"""
        SELECT
            o.id AS opportunity_id,
            o.vehicle_id,
            o.vehicle_part_id,
            o.part_name,
            o.score,
            o.reason,
            o.reasoning,
            o.market_summary_json,
            o.triage_trace_json,
            o.market_trace_json,
            o.scoring_trace_json,
            o.opportunity_lane,
            o.opportunity_type,
            o.evidence_status,
            o.what_to_verify_in_yard,
            o.data_to_collect,
            o.estimated_net_profit,
            o.confidence,
            o.urgency_score,
            COALESCE(o.operator_status, 'open') AS operator_status,
            o.operator_status_updated_at,
            o.operator_notes,
            o.status,
            o.created_at,
            vp.kenny_price,
            vp.core_price,
            vp.actual_position,
            pd.name_en AS canonical_part_name,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.research_fingerprint AS vehicle_fingerprint,
            v.vehicle_url,
            v.date_added,
            v.branch_id,
            b.name AS branch_name
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN part_definitions pd ON pd.id = vp.part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE o.status IN ('candidate', 'attempted')
          AND {operator_status_filter}
          AND {data_origin_filter}
        ORDER BY
            COALESCE(o.urgency_score, 0) DESC,
            COALESCE(o.score, 0) DESC,
            COALESCE(o.confidence, 0) DESC,
            o.id DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]

def get_operator_opportunity_by_id(
    conn: sqlite3.Connection,
    opportunity_id: int,
    include_test_data: bool = True,
) -> dict | None:
    data_origin_filter = _build_data_origin_filter(include_test_data=include_test_data)
    row = conn.execute(
        f"""
        SELECT
            o.id AS opportunity_id,
            o.vehicle_id,
            o.vehicle_part_id,
            o.part_name,
            o.score,
            o.reason,
            o.reasoning,
            o.market_summary_json,
            o.triage_trace_json,
            o.market_trace_json,
            o.scoring_trace_json,
            o.opportunity_lane,
            o.opportunity_type,
            o.evidence_status,
            o.what_to_verify_in_yard,
            o.data_to_collect,
            o.estimated_net_profit,
            o.confidence,
            o.urgency_score,
            COALESCE(o.operator_status, 'open') AS operator_status,
            o.operator_status_updated_at,
            o.operator_notes,
            o.status,
            o.created_at,
            vp.kenny_price,
            vp.core_price,
            vp.actual_position,
            pd.name_en AS canonical_part_name,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.research_fingerprint AS vehicle_fingerprint,
            v.vehicle_url,
            v.date_added,
            v.branch_id,
            b.name AS branch_name
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN part_definitions pd ON pd.id = vp.part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        LEFT JOIN branches b ON b.id = v.branch_id
        WHERE o.id = ?
          AND {data_origin_filter}
        LIMIT 1
        """,
        (opportunity_id,),
    ).fetchone()
    if row is None:
        return None
    return dict(row)

def get_opportunity_research_context(conn: sqlite3.Connection, opportunity_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            o.id AS opportunity_id,
            o.vehicle_id,
            o.vehicle_part_id,
            o.part_name,
            o.score,
            o.confidence,
            o.urgency_score,
            o.estimated_net_profit,
            o.opportunity_lane,
            o.opportunity_type,
            o.evidence_status,
            o.market_summary_json,
            o.market_trace_json,
            o.scoring_trace_json,
            o.triage_trace_json,
            o.reason,
            COALESCE(o.operator_status, 'open') AS operator_status,
            vp.kenny_price,
            vp.core_price,
            pd.name_en AS canonical_part_name,
            v.year,
            v.make,
            v.model,
            v.trim,
            v.research_fingerprint AS vehicle_fingerprint
        FROM opportunities o
        JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
        JOIN part_definitions pd ON pd.id = vp.part_id
        JOIN vehicles v ON v.id = vp.vehicle_id
        WHERE o.id = ?
        LIMIT 1
        """,
        (opportunity_id,),
    ).fetchone()
    if row is None:
        return None
    return dict(row)

def update_opportunity_market_research(
    conn: sqlite3.Connection,
    opportunity_id: int,
    *,
    score,
    confidence,
    urgency_score,
    estimated_net_profit,
    evidence_status: str | None,
    opportunity_type: str | None,
    opportunity_lane: str | None,
    market_summary_json,
    market_trace_json,
    scoring_trace_json,
    reason: str | None,
) -> None:
    cur = conn.execute(
        """
        UPDATE opportunities
        SET score = ?,
            confidence = ?,
            urgency_score = ?,
            estimated_net_profit = ?,
            evidence_status = ?,
            opportunity_type = ?,
            opportunity_lane = ?,
            market_summary_json = ?,
            market_trace_json = ?,
            scoring_trace_json = ?,
            reason = COALESCE(?, reason),
            reasoning = COALESCE(?, reasoning)
        WHERE id = ?
        """,
        (
            score,
            confidence,
            urgency_score,
            estimated_net_profit,
            _normalize_text(evidence_status),
            _normalize_text(opportunity_type),
            _normalize_text(opportunity_lane),
            _json_or_none(market_summary_json),
            _json_or_none(market_trace_json),
            _json_or_none(scoring_trace_json),
            _normalize_text(reason),
            _normalize_text(reason),
            opportunity_id,
        ),
    )
    if cur.rowcount == 0:
        raise ValueError(f"Unknown opportunity_id: {opportunity_id}")

def create_opportunity_row(conn: sqlite3.Connection, payload: dict) -> int:
    cur = conn.execute(
        """
        INSERT INTO opportunities (
            vehicle_part_id, vehicle_id, part_name, score, reason,
            market_summary_json, triage_trace_json, market_trace_json, scoring_trace_json,
            opportunity_lane, opportunity_type, evidence_status,
            what_to_verify_in_yard, data_to_collect,
            source, data_origin, status,
            estimated_net_profit, confidence, urgency_score, reasoning
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload["vehicle_part_id"],
            payload.get("vehicle_id"),
            _normalize_text(payload.get("part_name")),
            payload.get("score"),
            _normalize_text(payload.get("reason")),
            _json_or_none(payload.get("market_summary_json")),
            _json_or_none(payload.get("triage_trace_json")),
            _json_or_none(payload.get("market_trace_json")),
            _json_or_none(payload.get("scoring_trace_json")),
            _normalize_text(payload.get("opportunity_lane")),
            _normalize_text(payload.get("opportunity_type")),
            _normalize_text(payload.get("evidence_status")),
            _json_or_none(payload.get("what_to_verify_in_yard")),
            _json_or_none(payload.get("data_to_collect")),
            _normalize_text(payload.get("source")) or "inferred",
            _normalize_text(payload.get("data_origin")) or "pipeline",
            _normalize_text(payload.get("status")) or "candidate",
            payload.get("estimated_net_profit"),
            payload.get("confidence"),
            payload.get("urgency_score"),
            _normalize_text(payload.get("reason")),
        ),
    )
    opportunity_id = cur.lastrowid
    assert opportunity_id is not None
    return int(opportunity_id)

def set_opportunity_scoring_trace(conn: sqlite3.Connection, opportunity_id: int, scoring_trace_json) -> None:
    cur = conn.execute(
        "UPDATE opportunities SET scoring_trace_json = ? WHERE id = ?",
        (_json_or_none(scoring_trace_json), opportunity_id),
    )
    if cur.rowcount == 0:
        raise ValueError(f"Unknown opportunity_id: {opportunity_id}")

__all__ = [
    'list_open_opportunity_branches',
    'get_open_opportunities_for_branch',
    'get_promising_vehicles_for_branch',
    'list_all_vehicles_with_counts',
    'get_opportunity_id_for_vehicle_part',
    'get_vehicle_operator_opportunities',
    'get_opportunity_detail',
    'update_opportunity_operator_status',
    'get_open_operator_opportunities',
    'get_operator_opportunity_by_id',
    'get_opportunity_research_context',
    'update_opportunity_market_research',
    'create_opportunity_row',
    'set_opportunity_scoring_trace'
]
