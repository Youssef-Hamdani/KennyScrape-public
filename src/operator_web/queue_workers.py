"""Background queue workers for operator market research."""

from __future__ import annotations

import threading

from flask import Flask

from agent.research.discovery import research_discovery_opportunity
from agent.research.manual import research_vehicle_part
from db.repositories import (
    claim_next_market_research_queue_item,
    update_market_research_queue_item_status,
)
from operator_web.db_helpers import _open_database
from operator_web.utils import (
    _json_loads,
    _optional_int,
    _quick_trip_item_actions,
    _required_text,
    _to_float_or_none,
)

def _start_market_research_queue_worker(app: Flask) -> bool:
    queue_state = app.extensions["market_research_queue"]
    lock = queue_state["lock"]
    with lock:
        if queue_state["running"]:
            return False
        queue_state["running"] = True

    worker = threading.Thread(
        target=_run_market_research_queue_worker,
        args=(app,),
        name="market-research-queue-worker",
        daemon=True,
    )
    worker.start()
    return True


# Process queued market research items until the queue is empty.
def _run_market_research_queue_worker(app: Flask) -> None:
    queue_state = app.extensions["market_research_queue"]
    try:
        while True:
            with _open_database(app, write=True) as conn:
                queue_item = claim_next_market_research_queue_item(conn)
            if queue_item is None:
                break

            try:
                with _open_database(app, write=True) as conn:
                    result = _process_market_research_queue_item(app, conn, queue_item)
                    if result.get("ok"):
                        result_opportunity_id = _optional_int(result.get("opportunity_id")) or _optional_int(
                            queue_item.get("opportunity_id")
                        )
                        update_market_research_queue_item_status(
                            conn,
                            int(queue_item["id"]),
                            status="completed",
                            result_opportunity_id=result_opportunity_id,
                            result_evidence_status=result.get("evidence_status"),
                            result_message=result.get("message"),
                            error_message=None,
                        )
                    else:
                        update_market_research_queue_item_status(
                            conn,
                            int(queue_item["id"]),
                            status="failed",
                            result_opportunity_id=_optional_int(queue_item.get("opportunity_id")),
                            result_message=result.get("message"),
                            error_message=result.get("reason") or result.get("message"),
                        )
            except Exception as error:  # noqa: BLE001 - worker should capture and continue
                with _open_database(app, write=True) as conn:
                    update_market_research_queue_item_status(
                        conn,
                        int(queue_item["id"]),
                        status="failed",
                        result_opportunity_id=_optional_int(queue_item.get("opportunity_id")),
                        result_message="Market research failed.",
                        error_message=str(error),
                    )
    finally:
        lock = queue_state["lock"]
        with lock:
            queue_state["running"] = False


# Dispatch one queue item to the processor for its request kind.
def _process_market_research_queue_item(app: Flask, conn, queue_item: dict) -> dict:
    request_kind = _required_text(queue_item.get("request_kind"))
    processor = app.config["MARKET_QUEUE_PROCESSORS"].get(request_kind)
    if processor is None:
        return {
            "ok": False,
            "reason": "unknown_request_kind",
            "message": f"Unsupported queue request kind: {request_kind}",
        }
    return processor(conn, queue_item)


# Research an existing discovery opportunity from the queue.
def _run_discovery_opportunity_market_research(conn, queue_item: dict) -> dict:
    opportunity_id = _optional_int(queue_item.get("opportunity_id"))
    if opportunity_id is None:
        return {
            "ok": False,
            "reason": "missing_opportunity_id",
            "message": "Discovery queue item was missing opportunity_id.",
        }
    result = research_discovery_opportunity(conn, opportunity_id, max_searches=1)
    if "opportunity_id" not in result:
        result = {**result, "opportunity_id": opportunity_id}
    return result


# Research a queued vehicle part and return queue status metadata.
def _run_vehicle_part_market_research(conn, queue_item: dict) -> dict:
    vehicle_id = _optional_int(queue_item.get("vehicle_id"))
    vehicle_part_id = _optional_int(queue_item.get("vehicle_part_id"))
    if vehicle_id is None or vehicle_part_id is None:
        return {
            "ok": False,
            "reason": "missing_vehicle_context",
            "message": "Candidate queue item was missing vehicle or part context.",
        }
    return research_vehicle_part(
        conn,
        vehicle_id,
        vehicle_part_id,
        max_searches=1,
    )

def _present_trip_summary(trip_summary: dict) -> dict:
    presented_items = []
    for item in trip_summary.get("items", []):
        scoring_trace = _json_loads(item.get("scoring_trace_json"), {})
        presented_items.append(
            {
                **item,
                "score": _to_float_or_none(item.get("score")),
                "confidence": _to_float_or_none(item.get("confidence")),
                "urgency_score": _to_float_or_none(item.get("urgency_score")),
                "estimated_net_profit": _to_float_or_none(item.get("estimated_net_profit")),
                "estimated_resale": _to_float_or_none(scoring_trace.get("estimated_resale")),
                "quick_trip_actions": _quick_trip_item_actions(item.get("trip_item_status")),
            }
        )

    return {
        **trip_summary,
        "entry_fee": _to_float_or_none(trip_summary.get("entry_fee")),
        "gas_cost": _to_float_or_none(trip_summary.get("gas_cost")),
        "estimated_total_net": _to_float_or_none(trip_summary.get("estimated_total_net")),
        "estimated_total_resale": _to_float_or_none(trip_summary.get("estimated_total_resale")),
        "trip_items": presented_items,
    }


__all__ = [name for name in globals() if not name.startswith("__")]
