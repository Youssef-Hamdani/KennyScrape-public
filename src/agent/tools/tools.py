"""Agent tool functions for vehicle lookup, market lookup, and memory writes."""

import json
from contextlib import contextmanager
from pathlib import Path
from statistics import mean, median

from db.connection import get_connection, initialize_database
from db.repositories import (
    create_field_feedback,
    create_opportunity_failure,
    get_depletion_signals_for_part as repo_get_depletion_signals_for_part,
    get_failure_memory_for_part as repo_get_failure_memory_for_part,
    get_field_feedback_for_part as repo_get_field_feedback_for_part,
)


SOURCE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = SOURCE_ROOT / "db" / "base.db"
DEFAULT_SCHEMA_PATH = SOURCE_ROOT / "db" / "schema.sql"
ALLOWED_OPPORTUNITY_SOURCES = {"manual", "ubuyfirst", "ebay", "marketplace", "ai", "historical", "inferred"}
ALLOWED_OPPORTUNITY_DATA_ORIGINS = {
    "pipeline",
    "operator",
    "seed",
    "test",
    "smoke",
    "demo",
    "agent_simulated",
}
ALLOWED_OPPORTUNITY_STATUSES = {
    "candidate",
    "skipped",
    "attempted",
    "pulled",
    "sold",
    "failed",
    "expired",
}
ALLOWED_FEEDBACK_OUTCOMES = {
    "found",
    "missing",
    "damaged",
    "pulled",
    "skipped",
    "not_worth_pull",
    "sold_already",
    "unknown",
}
ALLOWED_FAILURE_TYPES = {
    "market_false_positive",
    "part_missing",
    "damaged",
    "vin_locked",
    "too_hard_to_remove",
    "shipping_too_expensive",
    "wrong_part_match",
    "low_real_demand",
    "price_wrong",
    "missing_module",
    "unknown",
}


# Open the project database, initialize schema, and commit/rollback writes.
@contextmanager
def _open_database(write: bool = False):
    conn = get_connection(DEFAULT_DB_PATH)
    try:
        initialize_database(conn, DEFAULT_SCHEMA_PATH)
        yield conn
        if write:
            conn.commit()
    except Exception:
        if write:
            conn.rollback()
        raise
    finally:
        conn.close()


# Return vehicle metadata plus all scraped parts for triage/market agents.
def get_vehicle_parts(vehicle_id: int) -> dict:
    with _open_database() as conn:
        vehicle_row = conn.execute(
            """
            SELECT
                v.id AS vehicle_id,
                v.year,
                v.make,
                v.model,
                v.trim,
                b.name AS branch,
                v.date_added AS date_listed
            FROM vehicles v
            LEFT JOIN branches b ON b.id = v.branch_id
            WHERE v.id = ?
            """,
            (vehicle_id,),
        ).fetchone()
        if vehicle_row is None:
            raise ValueError(f"Unknown vehicle_id: {vehicle_id}")

        part_rows = conn.execute(
            """
            SELECT
                vp.id AS vehicle_part_id,
                pd.name_en AS part_name,
                vp.kenny_price AS yard_price,
                vp.core_price
            FROM vehicle_parts vp
            JOIN part_definitions pd ON pd.id = vp.part_id
            WHERE vp.vehicle_id = ?
            ORDER BY pd.name_en, vp.id
            """,
            (vehicle_id,),
        ).fetchall()

    return {
        "vehicle_id": vehicle_row["vehicle_id"],
        "year": vehicle_row["year"],
        "make": vehicle_row["make"],
        "model": vehicle_row["model"],
        "trim": vehicle_row["trim"],
        "branch": vehicle_row["branch"],
        "date_listed": vehicle_row["date_listed"],
        "parts": [
            {
                "vehicle_part_id": part_row["vehicle_part_id"],
                "part_name": part_row["part_name"],
                "yard_price": _to_float(part_row["yard_price"], default=0.0),
                "core_price": _nullable_price(part_row["core_price"]),
            }
            for part_row in part_rows
        ],
    }


# Run an ad hoc sold-comps search and summarize prices for an agent.
def search_market(query: str) -> dict:
    normalized_query = _normalize_text(query)
    if normalized_query is None:
        raise ValueError("query must not be empty.")

    try:
        from clients.Ebay.sold_comps import SoldCompsClient
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "search_market requires the optional 'requests' dependency used by clients.Ebay.sold_comps."
        ) from error

    sold_result = SoldCompsClient().search_sold_listings(normalized_query)
    sold_prices = [item.sold_price for item in sold_result.items if item.sold_price is not None]
    sample_titles = [item.title for item in sold_result.items if item.title][:5]

    return {
        "query": normalized_query,
        "sold_count": len(sold_prices),
        "median_sold_price": _safe_statistic(median, sold_prices),
        "average_sold_price": _safe_statistic(mean, sold_prices),
        "min_sold_price": min(sold_prices) if sold_prices else 0.0,
        "max_sold_price": max(sold_prices) if sold_prices else 0.0,
        "sample_titles": sample_titles,
        "sold_items": [
            {
                "title": item.title,
                "sold_price": item.sold_price,
                "total_price": item.total_price,
                "url": item.url,
                "sold_date": item.sold_date,
                "condition": item.condition,
            }
            for item in sold_result.items
            if item.sold_price is not None
        ],
        "source": "sold_comps_api:v1",
    }


# Build a query for one stored vehicle part and run sold-comps search.
def search_market_for_vehicle_part(vehicle_part_id: int) -> dict:
    with _open_database() as conn:
        context_row = conn.execute(
            """
            SELECT
                vp.id AS vehicle_part_id,
                pd.name_en AS part_name,
                v.year,
                v.make,
                v.model,
                v.trim
            FROM vehicle_parts vp
            JOIN part_definitions pd ON pd.id = vp.part_id
            JOIN vehicles v ON v.id = vp.vehicle_id
            WHERE vp.id = ?
            """,
            (vehicle_part_id,),
        ).fetchone()
        if context_row is None:
            raise ValueError(f"Unknown vehicle_part_id: {vehicle_part_id}")

    return search_market(_build_market_lookup_query(context_row))


# Return historical seen/pulled/sold counts for similar local parts.
def get_known_part_history(part_name: str, make: str | None = None, model: str | None = None) -> dict:
    normalized_part_name = _normalize_text(part_name)
    if normalized_part_name is None:
        raise ValueError("part_name must not be empty.")

    with _open_database() as conn:
        filters, parameters = _build_part_history_filters(normalized_part_name, make, model)

        times_seen = conn.execute(
            f"""
            SELECT COUNT(*) AS count
            FROM vehicle_parts vp
            JOIN part_definitions pd ON pd.id = vp.part_id
            JOIN vehicles v ON v.id = vp.vehicle_id
            WHERE {filters}
            """,
            parameters,
        ).fetchone()["count"]

        times_pulled = conn.execute(
            f"""
            SELECT COUNT(*) AS count
            FROM part_pull_attempts ppa
            JOIN vehicle_parts vp ON vp.id = ppa.vehicle_part_id
            JOIN part_definitions pd ON pd.id = vp.part_id
            JOIN vehicles v ON v.id = vp.vehicle_id
            WHERE {filters}
              AND ppa.success = 1
            """,
            parameters,
        ).fetchone()["count"]

        sales_row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS times_sold,
                AVG(s.net_profit) AS average_profit
            FROM sales s
            JOIN harvested_parts hp ON hp.id = s.harvested_part_id
            JOIN vehicle_parts vp ON vp.id = hp.vehicle_part_id
            JOIN part_definitions pd ON pd.id = vp.part_id
            JOIN vehicles v ON v.id = vp.vehicle_id
            WHERE {filters}
              AND s.returned = 0
            """,
            parameters,
        ).fetchone()

    if not times_seen and not times_pulled and not sales_row["times_sold"]:
        return {
            "times_seen": 0,
            "times_pulled": 0,
            "times_sold": 0,
            "average_profit": 0,
        }

    return {
        "times_seen": times_seen,
        "times_pulled": times_pulled,
        "times_sold": sales_row["times_sold"],
        "average_profit": _to_float(sales_row["average_profit"], default=0.0),
    }


# Persist an agent-generated opportunity after validating its vehicle part.
def save_opportunity(opportunity: dict) -> dict:
    vehicle_part_id = opportunity.get("vehicle_part_id")
    if not isinstance(vehicle_part_id, int):
        raise ValueError("opportunity must include an integer vehicle_part_id.")

    with _open_database(write=True) as conn:
        context_row = conn.execute(
            """
            SELECT
                vp.id AS vehicle_part_id,
                v.id AS vehicle_id,
                pd.name_en AS part_name
            FROM vehicle_parts vp
            JOIN vehicles v ON v.id = vp.vehicle_id
            JOIN part_definitions pd ON pd.id = vp.part_id
            WHERE vp.id = ?
            """,
            (vehicle_part_id,),
        ).fetchone()
        if context_row is None:
            raise ValueError(f"Unknown vehicle_part_id: {vehicle_part_id}")

        inferred_vehicle_id = context_row["vehicle_id"]
        provided_vehicle_id = opportunity.get("vehicle_id")
        if provided_vehicle_id is not None and provided_vehicle_id != inferred_vehicle_id:
            raise ValueError(
                f"vehicle_id {provided_vehicle_id} does not match vehicle_part_id {vehicle_part_id}."
            )

        source = _normalize_source(opportunity.get("source"))
        data_origin = _normalize_data_origin(opportunity.get("data_origin"))
        status = _normalize_status(opportunity.get("status"))
        reason = _normalize_text(opportunity.get("reason")) or _normalize_text(opportunity.get("reasoning"))
        part_name = _normalize_text(opportunity.get("part_name")) or context_row["part_name"]
        market_summary_json = _json_or_none(
            opportunity.get("market_summary_json", opportunity.get("market_summary"))
        )

        cur = conn.execute(
            """
            INSERT INTO opportunities (
                vehicle_part_id,
                vehicle_id,
                price_estimate_id,
                agent_run_id,
                part_name,
                score,
                reason,
                market_summary_json,
                triage_trace_json,
                market_trace_json,
                scoring_trace_json,
                opportunity_lane,
                opportunity_type,
                evidence_status,
                what_to_verify_in_yard,
                data_to_collect,
                source,
                data_origin,
                status,
                estimated_net_profit,
                confidence,
                urgency_score,
                reasoning
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vehicle_part_id,
                inferred_vehicle_id,
                _to_int(opportunity.get("price_estimate_id")),
                _to_int(opportunity.get("agent_run_id")),
                part_name,
                _to_float_or_none(opportunity.get("score")),
                reason,
                market_summary_json,
                _json_or_none(opportunity.get("triage_trace_json")),
                _json_or_none(opportunity.get("market_trace_json")),
                _json_or_none(opportunity.get("scoring_trace_json")),
                _normalize_text(opportunity.get("opportunity_lane")),
                _normalize_text(opportunity.get("opportunity_type")),
                _normalize_text(opportunity.get("evidence_status")),
                _json_or_none(opportunity.get("what_to_verify_in_yard")),
                _json_or_none(opportunity.get("data_to_collect")),
                source,
                data_origin,
                status,
                _to_float_or_none(opportunity.get("estimated_net_profit")),
                _bounded_float(opportunity.get("confidence")),
                _bounded_float(opportunity.get("urgency_score")),
                reason,
            ),
        )
        opportunity_id = cur.lastrowid
        saved_row = conn.execute(
            """
            SELECT
                id,
                vehicle_id,
                vehicle_part_id,
                part_name,
                score,
                reason,
                market_summary_json,
                triage_trace_json,
                market_trace_json,
                scoring_trace_json,
                opportunity_lane,
                opportunity_type,
                evidence_status,
                what_to_verify_in_yard,
                data_to_collect,
                created_at
            FROM opportunities
            WHERE id = ?
            """,
            (opportunity_id,),
        ).fetchone()

    return {
        "id": saved_row["id"],
        "vehicle_id": saved_row["vehicle_id"],
        "vehicle_part_id": saved_row["vehicle_part_id"],
        "part_name": saved_row["part_name"],
        "score": _to_float_or_none(saved_row["score"]),
        "reason": saved_row["reason"],
        "market_summary_json": _json_or_none(saved_row["market_summary_json"]),
        "triage_trace_json": _json_or_none(saved_row["triage_trace_json"]),
        "market_trace_json": _json_or_none(saved_row["market_trace_json"]),
        "scoring_trace_json": _json_or_none(saved_row["scoring_trace_json"]),
        "opportunity_lane": saved_row["opportunity_lane"],
        "opportunity_type": saved_row["opportunity_type"],
        "evidence_status": saved_row["evidence_status"],
        "what_to_verify_in_yard": _json_or_none(saved_row["what_to_verify_in_yard"]),
        "data_to_collect": _json_or_none(saved_row["data_to_collect"]),
        "created_at": saved_row["created_at"],
    }


# Fetch previous field feedback for similar parts and summarize it.
def get_previous_experiences(
    part_fingerprint: str | None = None,
    vehicle_part_id: int | None = None,
    part_name: str | None = None,
    make: str | None = None,
    model: str | None = None,
    include_test_data: bool = False,
    limit: int = 8,
) -> dict:
    normalized_part_fingerprint = _normalize_text(part_fingerprint)
    normalized_part_name = _normalize_text(part_name)
    normalized_make = _normalize_text(make)
    normalized_model = _normalize_text(model)

    with _open_database() as conn:
        feedback_rows = repo_get_field_feedback_for_part(
            conn,
            part_fingerprint=normalized_part_fingerprint,
            vehicle_part_id=_to_int(vehicle_part_id) if vehicle_part_id is not None else None,
            part_name=normalized_part_name,
            make=normalized_make,
            model=normalized_model,
            include_test_data=include_test_data,
            limit=limit,
        )
        summary_row = None
        if normalized_part_fingerprint is not None or (
            normalized_part_name is not None and normalized_make is None and normalized_model is None
        ):
            summary_row = _get_part_experience_summary(
                conn,
                part_fingerprint=normalized_part_fingerprint,
                part_name=normalized_part_name,
                include_test_data=include_test_data,
            )

    normalized_rows = [_normalize_feedback_row(row) for row in feedback_rows]
    aggregate_summary = _normalize_experience_summary(summary_row, normalized_rows)

    return {
        "matching_feedback": normalized_rows,
        "aggregate_summary": aggregate_summary,
        "interpretation": _build_experience_interpretation(aggregate_summary),
    }


# Fetch repeated failure records that should reduce opportunity confidence.
def get_failure_memory(
    part_fingerprint: str | None = None,
    vehicle_part_id: int | None = None,
    part_name: str | None = None,
    include_test_data: bool = False,
    limit: int = 8,
) -> dict:
    with _open_database() as conn:
        failure_rows = repo_get_failure_memory_for_part(
            conn,
            part_fingerprint=_normalize_text(part_fingerprint),
            vehicle_part_id=_to_int(vehicle_part_id) if vehicle_part_id is not None else None,
            part_name=_normalize_text(part_name),
            include_test_data=include_test_data,
            limit=limit,
        )
        summary_row = _get_failure_memory_summary(
            conn,
            part_fingerprint=_normalize_text(part_fingerprint),
            part_name=_normalize_text(part_name),
            include_test_data=include_test_data,
        )

    normalized_rows = [dict(row) for row in failure_rows]
    aggregate_summary = _normalize_failure_summary(summary_row, normalized_rows)

    return {
        "matching_failures": normalized_rows,
        "aggregate_summary": aggregate_summary,
        "warning": _build_failure_warning(aggregate_summary),
    }


# Fetch signals that similar parts are often missing or already picked.
def get_depletion_signals(
    part_fingerprint: str | None = None,
    part_name: str | None = None,
    vehicle_id: int | None = None,
    include_test_data: bool = False,
    limit: int = 8,
) -> dict:
    normalized_part_fingerprint = _normalize_text(part_fingerprint)
    normalized_part_name = _normalize_text(part_name)

    with _open_database() as conn:
        depletion_rows = repo_get_depletion_signals_for_part(
            conn,
            part_fingerprint=normalized_part_fingerprint,
            part_name=normalized_part_name,
            vehicle_id=_to_int(vehicle_id) if vehicle_id is not None else None,
            include_test_data=include_test_data,
            limit=limit,
        )
        summary_row = _get_part_depletion_summary(
            conn,
            part_fingerprint=normalized_part_fingerprint,
            part_name=normalized_part_name,
            include_test_data=include_test_data,
        )

    normalized_rows = [dict(row) for row in depletion_rows]
    return {
        "matching_depletion_signals": normalized_rows,
        "aggregate_summary": _normalize_depletion_summary(summary_row, normalized_rows),
        "depletion_interpretation": _build_depletion_interpretation(
            normalized_rows,
            _normalize_depletion_summary(summary_row, normalized_rows),
        ),
    }


# Write operator field feedback into memory for future scoring.
def record_field_feedback(feedback: dict) -> dict:
    outcome = _normalize_feedback_outcome(feedback.get("outcome"))

    with _open_database(write=True) as conn:
        feedback_id = create_field_feedback(
            conn,
            {
                **feedback,
                "outcome": outcome,
            },
        )

    return {
        "field_feedback_id": feedback_id,
        "vehicle_id": _to_int(feedback.get("vehicle_id")),
        "vehicle_part_id": _to_int(feedback.get("vehicle_part_id")),
        "part_name": _normalize_text(feedback.get("part_name")),
        "outcome": outcome,
        "source": _normalize_memory_source(feedback.get("source")),
    }


# Write a failed opportunity attempt into memory for future scoring.
def record_opportunity_failure(failure: dict) -> dict:
    failure_type = _normalize_failure_type(failure.get("failure_type"))

    with _open_database(write=True) as conn:
        failure_id = create_opportunity_failure(
            conn,
            {
                **failure,
                "failure_type": failure_type,
            },
        )

    return {
        "opportunity_failure_id": failure_id,
        "vehicle_id": _to_int(failure.get("vehicle_id")),
        "vehicle_part_id": _to_int(failure.get("vehicle_part_id")),
        "part_fingerprint": _normalize_text(failure.get("part_fingerprint")),
        "failure_type": failure_type,
        "source": _normalize_memory_source(failure.get("source")),
    }


# Register the standard tool set with a ToolExecutor for agent runs.
def RegisterExampleTools(tool_executor) -> None:
    from agent.core.executor import ToolCallContext

    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_vehicle_parts",
            function_pointer=_tool_get_vehicle_parts,
            expected_arguments={"vehicle_id": int},
            description="Return one vehicle and its available parts from the local KennyScrape database.",
            example_usage={"vehicle_id": 478},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="search_market",
            function_pointer=_tool_search_market,
            expected_arguments={"query": str},
            description="Run a sold market lookup for a free-text part query.",
            example_usage={"query": "2012 Honda Civic alternator"},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="search_market_for_vehicle_part",
            function_pointer=_tool_search_market_for_vehicle_part,
            expected_arguments={"vehicle_part_id": int},
            description="Run a sold market lookup for a known vehicle_part_id using the existing vehicle context.",
            example_usage={"vehicle_part_id": 280586},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_known_part_history",
            function_pointer=_tool_get_known_part_history,
            expected_arguments={"part_name": str, "make": str, "model": str},
            description="Return local historical performance for a part name, with optional make/model filters.",
            example_usage={"part_name": "Alternator", "make": "Honda", "model": "Civic"},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="save_opportunity",
            function_pointer=_tool_save_opportunity,
            expected_arguments={"opportunity": dict},
            description="Persist a candidate opportunity for a known vehicle part.",
            example_usage={
                "opportunity": {
                    "vehicle_part_id": 280586,
                    "score": 0.82,
                    "reason": "Healthy spread between yard price and market comps.",
                }
            },
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_previous_experiences",
            function_pointer=_tool_get_previous_experiences,
            expected_arguments={
                "part_fingerprint": str,
                "vehicle_part_id": int,
                "part_name": str,
                "make": str,
                "model": str,
                "include_test_data": bool,
                "limit": int,
            },
            description="Return compact real-world yard feedback and a concise availability-risk interpretation.",
            example_usage={"part_name": "Alternator", "make": "Honda", "model": "Civic", "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_failure_memory",
            function_pointer=_tool_get_failure_memory,
            expected_arguments={
                "part_fingerprint": str,
                "vehicle_part_id": int,
                "part_name": str,
                "include_test_data": bool,
                "limit": int,
            },
            description="Return past opportunity failures for a part and a concise warning string.",
            example_usage={"part_name": "Instrument Cluster", "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="get_depletion_signals",
            function_pointer=_tool_get_depletion_signals,
            expected_arguments={
                "part_fingerprint": str,
                "part_name": str,
                "vehicle_id": int,
                "include_test_data": bool,
                "limit": int,
            },
            description="Return compact depletion rows and a low/medium/high/unknown interpretation.",
            example_usage={"part_name": "Headlight", "vehicle_id": 478, "limit": 5},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="record_field_feedback",
            function_pointer=_tool_record_field_feedback,
            expected_arguments={"feedback": dict},
            description="Write one validated real-world yard feedback row into field_feedback.",
            example_usage={"feedback": {"vehicle_id": 478, "part_name": "Alternator", "outcome": "found"}},
            expected_return_type=dict,
        )
    )
    tool_executor.RegisterTool(
        ToolCallContext(
            name="record_opportunity_failure",
            function_pointer=_tool_record_opportunity_failure,
            expected_arguments={"failure": dict},
            description="Write one validated opportunity failure row into opportunity_failures.",
            example_usage={
                "failure": {
                    "vehicle_id": 478,
                    "part_name": "Alternator",
                    "failure_type": "too_hard_to_remove",
                    "actual_result": "Access required more disassembly than expected.",
                }
            },
            expected_return_type=dict,
        )
    )


def _build_part_history_filters(part_name: str, make: str | None, model: str | None) -> tuple[str, tuple]:
    clauses = ["LOWER(pd.name_en) = LOWER(?)"]
    parameters: list[str] = [part_name]

    normalized_make = _normalize_text(make)
    if normalized_make is not None:
        clauses.append("LOWER(v.make) = LOWER(?)")
        parameters.append(normalized_make)

    normalized_model = _normalize_text(model)
    if normalized_model is not None:
        clauses.append("LOWER(v.model) = LOWER(?)")
        parameters.append(normalized_model)

    return " AND ".join(clauses), tuple(parameters)


def _build_market_lookup_query(context_row) -> str:
    parts = [
        _title_case(context_row["year"]),
        _title_case(context_row["make"]),
        _title_case(context_row["model"]),
        _title_case(context_row["trim"]),
        _title_case(context_row["part_name"]),
    ]
    return " ".join(part for part in parts if part)


def _nullable_price(value) -> float | None:
    if value is None:
        return None
    price = float(value)
    return None if price == 0 else price


def _safe_statistic(function_pointer, values: list[float]) -> float:
    if not values:
        return 0.0
    return float(function_pointer(values))


def _normalize_source(value) -> str:
    normalized_source = _normalize_text(value)
    if normalized_source is not None:
        normalized_source = normalized_source.lower()
    if normalized_source not in ALLOWED_OPPORTUNITY_SOURCES:
        return "ai"
    return normalized_source


def _normalize_data_origin(value) -> str:
    normalized = _normalize_text(value)
    if normalized is None:
        return "pipeline"
    normalized = normalized.lower()
    if normalized not in ALLOWED_OPPORTUNITY_DATA_ORIGINS:
        raise ValueError(
            f"Invalid opportunity data_origin {value!r}. "
            f"Allowed values: {sorted(ALLOWED_OPPORTUNITY_DATA_ORIGINS)}"
        )
    return normalized


def _normalize_status(value) -> str:
    normalized_status = _normalize_text(value)
    if normalized_status is not None:
        normalized_status = normalized_status.lower()
    if normalized_status not in ALLOWED_OPPORTUNITY_STATUSES:
        return "candidate"
    return normalized_status


def _bounded_float(value) -> float | None:
    normalized_value = _to_float_or_none(value)
    if normalized_value is None:
        return None
    if 0.0 <= normalized_value <= 1.0:
        return normalized_value
    return None


def _normalize_text(value) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _title_case(value) -> str | None:
    normalized = _normalize_text(value)
    if normalized is None:
        return None
    return normalized.replace("_", " ").title()


def _json_or_none(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=True, sort_keys=True)


def _json_loads_or_value(value):
    normalized = _normalize_text(value)
    if normalized is None:
        return None
    try:
        return json.loads(normalized)
    except json.JSONDecodeError:
        return normalized


def _to_int(value) -> int | None:
    if value is None:
        return None
    return int(value)


def _to_float(value, default: float = 0.0) -> float:
    if value is None:
        return default
    return float(value)


def _to_float_or_none(value) -> float | None:
    if value is None:
        return None
    return float(value)


def _normalize_feedback_outcome(value) -> str:
    normalized_outcome = _normalize_text(value)
    if normalized_outcome is not None:
        normalized_outcome = normalized_outcome.lower()
    if normalized_outcome not in ALLOWED_FEEDBACK_OUTCOMES:
        raise ValueError(
            f"Invalid feedback outcome {value!r}. Allowed values: {sorted(ALLOWED_FEEDBACK_OUTCOMES)}"
        )
    return normalized_outcome


def _normalize_failure_type(value) -> str:
    normalized_failure_type = _normalize_text(value)
    if normalized_failure_type is not None:
        normalized_failure_type = normalized_failure_type.lower()
    if normalized_failure_type not in ALLOWED_FAILURE_TYPES:
        raise ValueError(
            f"Invalid failure_type {value!r}. Allowed values: {sorted(ALLOWED_FAILURE_TYPES)}"
        )
    return normalized_failure_type


def _normalize_feedback_row(row: dict) -> dict:
    normalized_row = dict(row)
    normalized_row["tools_needed_json"] = _json_loads_or_value(normalized_row.get("tools_needed_json"))
    normalized_row["photos_json"] = _json_loads_or_value(normalized_row.get("photos_json"))
    normalized_row["agent_assumption_json"] = _json_loads_or_value(normalized_row.get("agent_assumption_json"))
    normalized_row["human_feedback_json"] = _json_loads_or_value(normalized_row.get("human_feedback_json"))
    return normalized_row


def _get_part_experience_summary(conn, *, part_fingerprint: str | None, part_name: str | None, include_test_data: bool):
    if part_fingerprint is not None:
        if include_test_data:
            return conn.execute(
                """
                SELECT *
                FROM part_experience_summary
                WHERE part_fingerprint = ?
                ORDER BY last_checked_at DESC
                LIMIT 1
                """,
                (part_fingerprint,),
            ).fetchone()
        return conn.execute(
            """
            SELECT
                part_fingerprint,
                part_name,
                COUNT(id) AS times_checked,
                SUM(CASE WHEN outcome = 'found' THEN 1 ELSE 0 END) AS times_found,
                SUM(CASE WHEN outcome = 'missing' THEN 1 ELSE 0 END) AS times_missing,
                SUM(CASE WHEN outcome = 'pulled' THEN 1 ELSE 0 END) AS times_pulled,
                SUM(CASE WHEN outcome = 'damaged' THEN 1 ELSE 0 END) AS times_damaged,
                AVG(pull_difficulty) AS avg_pull_difficulty,
                AVG(time_to_pull_minutes) AS avg_time_to_pull_minutes,
                MAX(checked_at) AS last_checked_at
            FROM field_feedback
            WHERE part_fingerprint = ?
              AND source NOT IN ('seed', 'test', 'agent_simulated')
            GROUP BY part_fingerprint, part_name
            ORDER BY last_checked_at DESC
            LIMIT 1
            """,
            (part_fingerprint,),
        ).fetchone()

    if part_name is not None:
        if include_test_data:
            return conn.execute(
                """
                SELECT *
                FROM part_experience_summary
                WHERE LOWER(part_name) = LOWER(?)
                ORDER BY last_checked_at DESC
                LIMIT 1
                """,
                (part_name,),
            ).fetchone()
        return conn.execute(
            """
            SELECT
                part_fingerprint,
                part_name,
                COUNT(id) AS times_checked,
                SUM(CASE WHEN outcome = 'found' THEN 1 ELSE 0 END) AS times_found,
                SUM(CASE WHEN outcome = 'missing' THEN 1 ELSE 0 END) AS times_missing,
                SUM(CASE WHEN outcome = 'pulled' THEN 1 ELSE 0 END) AS times_pulled,
                SUM(CASE WHEN outcome = 'damaged' THEN 1 ELSE 0 END) AS times_damaged,
                AVG(pull_difficulty) AS avg_pull_difficulty,
                AVG(time_to_pull_minutes) AS avg_time_to_pull_minutes,
                MAX(checked_at) AS last_checked_at
            FROM field_feedback
            WHERE LOWER(part_name) = LOWER(?)
              AND source NOT IN ('seed', 'test', 'agent_simulated')
            GROUP BY part_fingerprint, part_name
            ORDER BY last_checked_at DESC
            LIMIT 1
            """,
            (part_name,),
        ).fetchone()

    return None


def _normalize_experience_summary(summary_row, feedback_rows: list[dict]) -> dict | None:
    if summary_row is not None:
        return {
            "part_fingerprint": summary_row["part_fingerprint"],
            "part_name": summary_row["part_name"],
            "times_checked": int(summary_row["times_checked"] or 0),
            "times_found": int(summary_row["times_found"] or 0),
            "times_missing": int(summary_row["times_missing"] or 0),
            "times_pulled": int(summary_row["times_pulled"] or 0),
            "times_damaged": int(summary_row["times_damaged"] or 0),
            "avg_pull_difficulty": _to_float_or_none(summary_row["avg_pull_difficulty"]),
            "avg_time_to_pull_minutes": _to_float_or_none(summary_row["avg_time_to_pull_minutes"]),
            "last_checked_at": summary_row["last_checked_at"],
        }

    if not feedback_rows:
        return None

    pull_difficulties = [row["pull_difficulty"] for row in feedback_rows if row.get("pull_difficulty") is not None]
    pull_times = [
        row["time_to_pull_minutes"]
        for row in feedback_rows
        if row.get("time_to_pull_minutes") is not None
    ]
    return {
        "part_fingerprint": feedback_rows[0].get("part_fingerprint"),
        "part_name": feedback_rows[0].get("part_name"),
        "times_checked": len(feedback_rows),
        "times_found": sum(1 for row in feedback_rows if row.get("outcome") == "found"),
        "times_missing": sum(1 for row in feedback_rows if row.get("outcome") == "missing"),
        "times_pulled": sum(1 for row in feedback_rows if row.get("outcome") == "pulled"),
        "times_damaged": sum(1 for row in feedback_rows if row.get("outcome") == "damaged"),
        "avg_pull_difficulty": _safe_statistic(mean, [float(value) for value in pull_difficulties]),
        "avg_time_to_pull_minutes": _safe_statistic(mean, [float(value) for value in pull_times]),
        "last_checked_at": feedback_rows[0].get("checked_at"),
    }


def _build_experience_interpretation(summary: dict | None) -> str:
    if summary is None:
        return "No previous yard experience found."

    found_like = int(summary.get("times_found", 0)) + int(summary.get("times_pulled", 0))
    risk_hits = int(summary.get("times_missing", 0)) + int(summary.get("times_damaged", 0))
    if risk_hits > found_like:
        risk_level = "high"
    elif risk_hits > 0:
        risk_level = "medium"
    else:
        risk_level = "low"

    return (
        f"Seen {int(summary.get('times_checked', 0))} similar cases. "
        f"Found {int(summary.get('times_found', 0))}, "
        f"missing {int(summary.get('times_missing', 0))}, "
        f"damaged {int(summary.get('times_damaged', 0))}. "
        f"Treat availability risk as {risk_level}."
    )


def _get_failure_memory_summary(conn, *, part_fingerprint: str | None, part_name: str | None, include_test_data: bool):
    if part_fingerprint is not None:
        if include_test_data:
            return conn.execute(
                """
                SELECT *
                FROM failure_memory_summary
                WHERE part_fingerprint = ?
                LIMIT 1
                """,
                (part_fingerprint,),
            ).fetchone()
        return conn.execute(
            """
            SELECT
                part_fingerprint,
                COUNT(id) AS failure_count,
                MAX(severity) AS max_severity,
                GROUP_CONCAT(DISTINCT failure_type) AS common_failure_types,
                MAX(created_at) AS latest_failure_at
            FROM opportunity_failures
            WHERE part_fingerprint = ?
              AND source NOT IN ('seed', 'test', 'agent_simulated')
            GROUP BY part_fingerprint
            LIMIT 1
            """,
            (part_fingerprint,),
        ).fetchone()

    if part_name is not None:
        return conn.execute(
            """
            SELECT
                of.part_fingerprint,
                COUNT(of.id) AS failure_count,
                MAX(of.severity) AS max_severity,
                GROUP_CONCAT(DISTINCT of.failure_type) AS common_failure_types,
                MAX(of.created_at) AS latest_failure_at
            FROM opportunity_failures of
            LEFT JOIN vehicle_parts vp ON vp.id = of.vehicle_part_id
            LEFT JOIN part_definitions pd ON pd.id = vp.part_id
            WHERE LOWER(pd.name_en) = LOWER(?)
              AND (
                ? = 1
                OR of.source NOT IN ('seed', 'test', 'agent_simulated')
              )
            GROUP BY of.part_fingerprint
            ORDER BY latest_failure_at DESC
            LIMIT 1
            """,
            (part_name, 1 if include_test_data else 0),
        ).fetchone()
    return None


def _get_part_depletion_summary(conn, *, part_fingerprint: str | None, part_name: str | None, include_test_data: bool):
    if part_fingerprint is not None:
        if include_test_data:
            return conn.execute(
                """
                SELECT *
                FROM part_depletion_summary
                WHERE part_fingerprint = ?
                ORDER BY last_checked_at DESC
                LIMIT 1
                """,
                (part_fingerprint,),
            ).fetchone()
        return conn.execute(
            """
            SELECT
                part_fingerprint,
                part_name,
                COUNT(DISTINCT vehicle_id) AS vehicles_checked,
                SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) AS total_found_count,
                SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) AS total_missing_count,
                SUM(CASE WHEN outcome = 'damaged' THEN 1 ELSE 0 END) AS total_damaged_count,
                SUM(CASE WHEN outcome = 'pulled' THEN 1 ELSE 0 END) AS total_pulled_count,
                MIN(checked_at) AS first_checked_at,
                MAX(checked_at) AS last_checked_at,
                CASE
                    WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END)
                         > SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END)
                    THEN 'high'
                    WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) > 0
                    THEN 'medium'
                    WHEN SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) > 0
                    THEN 'low'
                    ELSE 'unknown'
                END AS depletion_signal
            FROM field_feedback
            WHERE part_fingerprint = ?
              AND source NOT IN ('seed', 'test', 'agent_simulated')
            GROUP BY part_fingerprint, part_name
            ORDER BY last_checked_at DESC
            LIMIT 1
            """,
            (part_fingerprint,),
        ).fetchone()

    if part_name is not None:
        if include_test_data:
            return conn.execute(
                """
                SELECT *
                FROM part_depletion_summary
                WHERE LOWER(part_name) = LOWER(?)
                ORDER BY last_checked_at DESC
                LIMIT 1
                """,
                (part_name,),
            ).fetchone()
        return conn.execute(
            """
            SELECT
                part_fingerprint,
                part_name,
                COUNT(DISTINCT vehicle_id) AS vehicles_checked,
                SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) AS total_found_count,
                SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) AS total_missing_count,
                SUM(CASE WHEN outcome = 'damaged' THEN 1 ELSE 0 END) AS total_damaged_count,
                SUM(CASE WHEN outcome = 'pulled' THEN 1 ELSE 0 END) AS total_pulled_count,
                MIN(checked_at) AS first_checked_at,
                MAX(checked_at) AS last_checked_at,
                CASE
                    WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END)
                         > SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END)
                    THEN 'high'
                    WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) > 0
                    THEN 'medium'
                    WHEN SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) > 0
                    THEN 'low'
                    ELSE 'unknown'
                END AS depletion_signal
            FROM field_feedback
            WHERE LOWER(part_name) = LOWER(?)
              AND source NOT IN ('seed', 'test', 'agent_simulated')
            GROUP BY part_fingerprint, part_name
            ORDER BY last_checked_at DESC
            LIMIT 1
            """,
            (part_name,),
        ).fetchone()

    return None


def _normalize_failure_summary(summary_row, failure_rows: list[dict]) -> dict | None:
    if summary_row is not None:
        return {
            "part_fingerprint": summary_row["part_fingerprint"],
            "failure_count": int(summary_row["failure_count"] or 0),
            "max_severity": int(summary_row["max_severity"] or 0),
            "common_failure_types": _split_csv(summary_row["common_failure_types"]),
            "latest_failure_at": summary_row["latest_failure_at"],
        }

    if not failure_rows:
        return None

    failure_types = [row["failure_type"] for row in failure_rows if row.get("failure_type")]
    return {
        "part_fingerprint": failure_rows[0].get("part_fingerprint"),
        "failure_count": len(failure_rows),
        "max_severity": max(int(row.get("severity") or 0) for row in failure_rows),
        "common_failure_types": _dedupe_preserve_order(failure_types),
        "latest_failure_at": failure_rows[0].get("created_at"),
    }


def _build_failure_warning(summary: dict | None) -> str:
    if summary is None:
        return "No recorded failure memory for this part."

    failure_types = summary.get("common_failure_types") or []
    if not failure_types:
        return "Recorded failures exist, but no repeated pattern has been identified yet."

    prefix = "Repeated failures" if int(summary.get("failure_count", 0)) > 1 else "Recorded failure"
    return f"{prefix}: {', '.join(failure_types)}."


def _normalize_depletion_summary(summary_row, rows: list[dict]) -> dict | None:
    if summary_row is not None:
        return {
            "part_fingerprint": summary_row["part_fingerprint"],
            "part_name": summary_row["part_name"],
            "vehicles_checked": int(summary_row["vehicles_checked"] or 0),
            "total_found_count": int(summary_row["total_found_count"] or 0),
            "total_missing_count": int(summary_row["total_missing_count"] or 0),
            "total_damaged_count": int(summary_row["total_damaged_count"] or 0),
            "total_pulled_count": int(summary_row["total_pulled_count"] or 0),
            "first_checked_at": summary_row["first_checked_at"],
            "last_checked_at": summary_row["last_checked_at"],
            "depletion_signal": str(summary_row["depletion_signal"] or "unknown").lower(),
        }

    if not rows:
        return None

    return {
        "part_fingerprint": rows[0].get("part_fingerprint"),
        "part_name": rows[0].get("part_name"),
        "vehicles_checked": len({row.get("vehicle_id") for row in rows if row.get("vehicle_id") is not None}),
        "total_found_count": sum(int(row.get("found_count") or 0) for row in rows),
        "total_missing_count": sum(int(row.get("missing_count") or 0) for row in rows),
        "total_damaged_count": 0,
        "total_pulled_count": 0,
        "first_checked_at": min((row.get("first_checked_at") for row in rows if row.get("first_checked_at")), default=None),
        "last_checked_at": max((row.get("last_checked_at") for row in rows if row.get("last_checked_at")), default=None),
        "depletion_signal": "unknown",
    }


def _build_depletion_interpretation(rows: list[dict], summary: dict | None = None) -> str:
    if summary is not None:
        return str(summary.get("depletion_signal") or "unknown").lower()

    if not rows:
        return "unknown"

    signals = [str(row.get("depletion_signal") or "").lower() for row in rows]
    if "high" in signals:
        return "high"
    if "medium" in signals:
        return "medium"
    if "low" in signals:
        return "low"
    return "unknown"


def _split_csv(value) -> list[str]:
    normalized = _normalize_text(value)
    if normalized is None:
        return []
    return [item.strip() for item in normalized.split(",") if item.strip()]


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        normalized = _normalize_text(value)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    return deduped


def _normalize_memory_source(value) -> str:
    normalized_source = _normalize_text(value)
    if normalized_source is None:
        return "operator"
    normalized_source = normalized_source.lower()
    if normalized_source in {"operator", "seed", "test", "import", "agent_simulated"}:
        return normalized_source
    return "operator"


def _tool_get_vehicle_parts(vehicle_id: int) -> dict:
    return _tool_success(get_vehicle_parts(vehicle_id))


def _tool_search_market(query: str) -> dict:
    return _tool_success(search_market(query))


def _tool_search_market_for_vehicle_part(vehicle_part_id: int) -> dict:
    return _tool_success(search_market_for_vehicle_part(vehicle_part_id))


def _tool_get_known_part_history(part_name: str, make: str, model: str) -> dict:
    return _tool_success(
        get_known_part_history(
            part_name=part_name,
            make=_normalize_text(make),
            model=_normalize_text(model),
        )
    )


def _tool_save_opportunity(opportunity: dict) -> dict:
    return _tool_success(save_opportunity(opportunity))


def _tool_get_previous_experiences(
    part_fingerprint: str = None,
    vehicle_part_id: int = None,
    part_name: str = None,
    make: str = None,
    model: str = None,
    include_test_data: bool = False,
    limit: int = 8,
) -> dict:
    return _tool_success(
        get_previous_experiences(
            part_fingerprint=part_fingerprint,
            vehicle_part_id=vehicle_part_id,
            part_name=part_name,
            make=make,
            model=model,
            include_test_data=include_test_data,
            limit=limit,
        )
    )


def _tool_get_failure_memory(
    part_fingerprint: str = None,
    vehicle_part_id: int = None,
    part_name: str = None,
    include_test_data: bool = False,
    limit: int = 8,
) -> dict:
    return _tool_success(
        get_failure_memory(
            part_fingerprint=part_fingerprint,
            vehicle_part_id=vehicle_part_id,
            part_name=part_name,
            include_test_data=include_test_data,
            limit=limit,
        )
    )


def _tool_get_depletion_signals(
    part_fingerprint: str = None,
    part_name: str = None,
    vehicle_id: int = None,
    include_test_data: bool = False,
    limit: int = 8,
) -> dict:
    return _tool_success(
        get_depletion_signals(
            part_fingerprint=part_fingerprint,
            part_name=part_name,
            vehicle_id=vehicle_id,
            include_test_data=include_test_data,
            limit=limit,
        )
    )


def _tool_record_field_feedback(feedback: dict) -> dict:
    return _tool_success(record_field_feedback(feedback))


def _tool_record_opportunity_failure(failure: dict) -> dict:
    return _tool_success(record_opportunity_failure(failure))


def _tool_success(result: dict) -> dict:
    return {
        "execution_success": True,
        "result": result,
        "metadata": {},
    }
