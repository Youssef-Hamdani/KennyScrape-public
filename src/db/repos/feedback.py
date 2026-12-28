"""Field feedback and failure-memory repository functions."""

from ._shared import *
from .inventory import get_vehicle_part_by_name

def create_field_feedback(conn: sqlite3.Connection, feedback: dict) -> int:
    cur = conn.execute(
        """
        INSERT INTO field_feedback (
            opportunity_id,
            vehicle_id,
            vehicle_part_id,
            part_fingerprint,
            vehicle_fingerprint,
            branch_id,
            part_name,
            source,
            checked_at,
            outcome,
            pull_difficulty,
            time_to_find_minutes,
            time_to_pull_minutes,
            tools_needed_json,
            condition_notes,
            operator_notes,
            photos_json,
            agent_assumption_json,
            human_feedback_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE(?, 'operator'), COALESCE(?, CURRENT_TIMESTAMP), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            feedback.get("opportunity_id"),
            feedback["vehicle_id"],
            feedback.get("vehicle_part_id"),
            _normalize_text(feedback.get("part_fingerprint")),
            _normalize_text(feedback.get("vehicle_fingerprint")),
            feedback.get("branch_id"),
            _normalize_text(feedback.get("part_name")),
            _normalize_feedback_memory_source(feedback.get("source")),
            _normalize_text(feedback.get("checked_at")),
            _normalize_text(feedback["outcome"]),
            feedback.get("pull_difficulty"),
            feedback.get("time_to_find_minutes"),
            feedback.get("time_to_pull_minutes"),
            _json_or_none(feedback.get("tools_needed_json")),
            _normalize_text(feedback.get("condition_notes")),
            _normalize_text(feedback.get("operator_notes")),
            _json_or_none(feedback.get("photos_json")),
            _json_or_none(feedback.get("agent_assumption_json")),
            _json_or_none(feedback.get("human_feedback_json")),
        ),
    )
    feedback_id = cur.lastrowid
    assert feedback_id is not None
    return feedback_id

def create_opportunity_failure(conn: sqlite3.Connection, failure: dict) -> int:
    cur = conn.execute(
        """
        INSERT INTO opportunity_failures (
            opportunity_id,
            vehicle_id,
            vehicle_part_id,
            part_fingerprint,
            vehicle_fingerprint,
            branch_id,
            source,
            failure_type,
            wrong_assumption,
            actual_result,
            avoid_next_time_rule,
            severity
        )
        VALUES (?, ?, ?, ?, ?, ?, COALESCE(?, 'operator'), ?, ?, ?, ?, COALESCE(?, 5))
        """,
        (
            failure.get("opportunity_id"),
            failure.get("vehicle_id"),
            failure.get("vehicle_part_id"),
            _normalize_text(failure.get("part_fingerprint")),
            _normalize_text(failure.get("vehicle_fingerprint")),
            failure.get("branch_id"),
            _normalize_feedback_memory_source(failure.get("source")),
            _normalize_text(failure["failure_type"]),
            _normalize_text(failure.get("wrong_assumption")),
            _normalize_text(failure["actual_result"]),
            _normalize_text(failure.get("avoid_next_time_rule")),
            failure.get("severity"),
        ),
    )
    failure_id = cur.lastrowid
    assert failure_id is not None
    return failure_id

def get_field_feedback_for_part(
    conn: sqlite3.Connection,
    part_fingerprint: str | None = None,
    vehicle_part_id: int | None = None,
    part_name: str | None = None,
    make: str | None = None,
    model: str | None = None,
    include_test_data: bool = False,
    limit: int = 10,
) -> list[dict]:
    query = """
        SELECT
            ff.id,
            ff.opportunity_id,
            ff.vehicle_id,
            ff.vehicle_part_id,
            ff.part_fingerprint,
            ff.vehicle_fingerprint,
            ff.branch_id,
            ff.part_name,
            ff.source,
            ff.checked_at,
            ff.outcome,
            ff.pull_difficulty,
            ff.time_to_find_minutes,
            ff.time_to_pull_minutes,
            ff.tools_needed_json,
            ff.condition_notes,
            ff.operator_notes,
            ff.photos_json,
            ff.agent_assumption_json,
            ff.human_feedback_json,
            ff.created_at,
            v.make,
            v.model
        FROM field_feedback ff
        JOIN vehicles v ON v.id = ff.vehicle_id
    """
    where_clause, parameters = _build_part_lookup_filters(
        part_fingerprint=part_fingerprint,
        vehicle_part_id=vehicle_part_id,
        part_name=part_name,
        part_name_expression="ff.part_name",
    )
    normalized_make = _normalize_text(make)
    if normalized_make is not None:
        where_clause = _append_where_clause(where_clause, "LOWER(v.make) = LOWER(?)")
        parameters.append(normalized_make)

    normalized_model = _normalize_text(model)
    if normalized_model is not None:
        where_clause = _append_where_clause(where_clause, "LOWER(v.model) = LOWER(?)")
        parameters.append(normalized_model)

    if not include_test_data:
        where_clause = _append_where_clause(
            where_clause,
            "ff.source NOT IN ('seed', 'test', 'agent_simulated')",
        )

    if where_clause:
        query += f" WHERE {where_clause}"
    query += " ORDER BY ff.checked_at DESC, ff.id DESC LIMIT ?"
    rows = conn.execute(query, (*parameters, _safe_limit(limit))).fetchall()
    return [dict(row) for row in rows]

def get_failure_memory_for_part(
    conn: sqlite3.Connection,
    part_fingerprint: str | None = None,
    vehicle_part_id: int | None = None,
    part_name: str | None = None,
    include_test_data: bool = False,
    limit: int = 10,
) -> list[dict]:
    query = """
        SELECT
            of.id,
            of.opportunity_id,
            of.vehicle_id,
            of.vehicle_part_id,
            of.part_fingerprint,
            of.vehicle_fingerprint,
            of.branch_id,
            of.source,
            of.failure_type,
            of.wrong_assumption,
            of.actual_result,
            of.avoid_next_time_rule,
            of.severity,
            of.created_at,
            pd.name_en AS linked_part_name
        FROM opportunity_failures of
        LEFT JOIN vehicle_parts vp ON vp.id = of.vehicle_part_id
        LEFT JOIN part_definitions pd ON pd.id = vp.part_id
    """
    where_clause, parameters = _build_part_lookup_filters(
        part_fingerprint=part_fingerprint,
        vehicle_part_id=vehicle_part_id,
        part_name=part_name,
        part_name_expression="pd.name_en",
        part_fingerprint_expression="of.part_fingerprint",
        vehicle_part_id_expression="of.vehicle_part_id",
    )
    if not include_test_data:
        where_clause = _append_where_clause(
            where_clause,
            "of.source NOT IN ('seed', 'test', 'agent_simulated')",
        )
    if where_clause:
        query += f" WHERE {where_clause}"
    query += " ORDER BY of.created_at DESC, of.id DESC LIMIT ?"
    rows = conn.execute(query, (*parameters, _safe_limit(limit))).fetchall()
    return [dict(row) for row in rows]

def get_depletion_signals_for_part(
    conn: sqlite3.Connection,
    part_fingerprint: str | None = None,
    part_name: str | None = None,
    vehicle_id: int | None = None,
    include_test_data: bool = False,
    limit: int = 10,
) -> list[dict]:
    query = """
        SELECT
            ff.part_fingerprint,
            ff.part_name,
            ff.vehicle_id,
            MIN(ff.checked_at) AS first_checked_at,
            MAX(ff.checked_at) AS last_checked_at,
            SUM(CASE WHEN ff.outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) AS missing_count,
            SUM(CASE WHEN ff.outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) AS found_count,
            CASE
                WHEN SUM(CASE WHEN ff.outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END)
                     > SUM(CASE WHEN ff.outcome IN ('found', 'pulled') THEN 1 ELSE 0 END)
                THEN 'high'
                WHEN SUM(CASE WHEN ff.outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) > 0
                THEN 'medium'
                ELSE 'low'
            END AS depletion_signal
        FROM field_feedback ff
    """
    predicates: list[str] = []
    parameters: list[object] = []

    normalized_part_fingerprint = _normalize_text(part_fingerprint)
    if normalized_part_fingerprint is not None:
        predicates.append("part_fingerprint = ?")
        parameters.append(normalized_part_fingerprint)

    normalized_part_name = _normalize_text(part_name)
    if normalized_part_name is not None:
        predicates.append("LOWER(part_name) = LOWER(?)")
        parameters.append(normalized_part_name)

    if vehicle_id is not None:
        predicates.append("ff.vehicle_id = ?")
        parameters.append(vehicle_id)

    if not include_test_data:
        predicates.append("ff.source NOT IN ('seed', 'test', 'agent_simulated')")

    if predicates:
        query += f" WHERE {' AND '.join(predicates)}"
    query += """
        GROUP BY
            ff.part_fingerprint,
            ff.part_name,
            ff.vehicle_id
        ORDER BY last_checked_at DESC, ff.vehicle_id DESC
        LIMIT ?
    """
    rows = conn.execute(query, (*parameters, _safe_limit(limit))).fetchall()
    return [dict(row) for row in rows]

def create_manual_vehicle_part_check(
    conn: sqlite3.Connection,
    vehicle_id: int,
    *,
    part_name: str,
    notes: str | None = None,
    present: bool | None = None,
    state: str = "unknown",
    oem: str | None = None,
    side: str | None = None,
    color: str | None = None,
    trim: str | None = None,
    physically_there: bool = True,
) -> dict:
    resolved = get_vehicle_part_by_name(conn, vehicle_id, part_name)
    if resolved is None:
        return {"ok": False, "reason": "unknown_part"}

    normalized_state = (_normalize_text(state) or "unknown").lower()
    if normalized_state not in ALLOWED_MANUAL_CHECK_STATES:
        normalized_state = "unknown"
    effective_present = present if physically_there else None
    effective_state = normalized_state if physically_there else "unknown"
    outcome = normalized_state
    if not physically_there:
        outcome = "unknown"
    elif outcome == "unknown" and effective_present is True:
        outcome = "found"
    elif outcome == "unknown" and effective_present is False:
        outcome = "missing"

    feedback_id = create_field_feedback(
        conn,
        {
            "vehicle_id": vehicle_id,
            "vehicle_part_id": resolved["vehicle_part_id"],
            "part_name": resolved["part_name"],
            "outcome": outcome,
            "operator_notes": notes,
            "human_feedback_json": {
                "submitted_from": MANUAL_CHECK_MARKER,
                "physically_there": physically_there,
                "entry_mode": "physical_inspection" if physically_there else "remote_research",
                "present": effective_present,
                "state": effective_state,
                "oem": _normalize_text(oem),
                "side": _normalize_text(side),
                "color": _normalize_text(color),
                "trim": _normalize_text(trim),
            },
            "source": "operator",
        },
    )
    return {
        "ok": True,
        "feedback_id": feedback_id,
        "vehicle_part_id": int(resolved["vehicle_part_id"]),
        "part_name": resolved["part_name"],
        "outcome": outcome,
    }

def list_manual_vehicle_part_checks(conn: sqlite3.Connection, vehicle_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, vehicle_part_id, part_name, operator_notes, outcome,
               human_feedback_json, opportunity_id, checked_at
        FROM field_feedback
        WHERE vehicle_id = ? AND human_feedback_json LIKE ?
        ORDER BY id DESC
        """,
        (vehicle_id, f"%{MANUAL_CHECK_MARKER}%"),
    ).fetchall()
    checks = []
    for row in rows:
        human_feedback = _json_loads(row["human_feedback_json"], {})
        if not isinstance(human_feedback, dict):
            human_feedback = {}
        checks.append(
            {
                "feedback_id": row["id"],
                "vehicle_part_id": row["vehicle_part_id"],
                "part_name": row["part_name"],
                "notes": row["operator_notes"],
                "state": human_feedback.get("state") or row["outcome"],
                "physically_there": human_feedback.get("physically_there", True),
                "entry_mode": human_feedback.get("entry_mode") or "physical_inspection",
                "present": human_feedback.get("present"),
                "outcome": row["outcome"],
                "oem": human_feedback.get("oem"),
                "researched": row["opportunity_id"] is not None,
                "opportunity_id": row["opportunity_id"],
                "checked_at": row["checked_at"],
            }
        )
    return checks

def link_feedback_to_opportunity(conn: sqlite3.Connection, feedback_id: int, opportunity_id: int) -> None:
    conn.execute(
        "UPDATE field_feedback SET opportunity_id = ? WHERE id = ?",
        (opportunity_id, feedback_id),
    )

def get_feedback_notes_for_opportunity(
    conn: sqlite3.Connection,
    opportunity_id: int,
    vehicle_part_id: int | None = None,
    limit: int = 8,
) -> list[dict]:
    row = conn.execute(
        """
        SELECT
            outcome,
            operator_notes,
            condition_notes,
            human_feedback_json,
            checked_at
        FROM field_feedback
        WHERE opportunity_id = ?
           OR (? IS NOT NULL AND vehicle_part_id = ?)
        ORDER BY id DESC
        LIMIT ?
        """,
        (opportunity_id, vehicle_part_id, vehicle_part_id, _safe_limit(limit)),
    ).fetchall()
    return [dict(item) for item in row]

__all__ = [
    'create_field_feedback',
    'create_opportunity_failure',
    'get_field_feedback_for_part',
    'get_failure_memory_for_part',
    'get_depletion_signals_for_part',
    'create_manual_vehicle_part_check',
    'list_manual_vehicle_part_checks',
    'link_feedback_to_opportunity',
    'get_feedback_notes_for_opportunity'
]
