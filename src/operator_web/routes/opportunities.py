"""Route registration helpers extracted from operator_web.app."""

from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for

from agent.research.discovery import research_discovery_opportunity
from db.repositories import (
    create_field_feedback,
    create_opportunity_failure,
    get_active_operator_trip,
    get_catalog_part_intelligence,
    get_operator_trip_summary,
    set_opportunity_scoring_trace,
    update_opportunity_operator_status,
    update_trip_item_status,
)

from operator_web.support import (
    ALLOWED_FAILURE_TYPES,
    ALLOWED_FEEDBACK_OUTCOMES,
    ALLOWED_OPERATOR_STATUSES,
    _bool_query_param,
    _derive_operator_status_from_feedback,
    _derive_trip_item_status_from_feedback,
    _json_loads,
    _load_opportunity_or_404,
    _open_database,
    _optional_float,
    _optional_int,
    _optional_text,
    _present_trip_summary,
    _required_text,
)


def register_opportunity_routes(app, *, lookup_and_store_part):
    @app.route("/opportunity/<int:opportunity_id>")
    def opportunity(opportunity_id: int):
        include_test_data = _bool_query_param(request.args.get("include_test_data"))
        detail = _load_opportunity_or_404(app, opportunity_id, include_test_data=include_test_data)
        with _open_database(app) as conn:
            active_trip = get_active_operator_trip(conn, branch_id=detail.get("branch_id"))
            active_trip_summary = None
            if active_trip is not None:
                active_trip_summary = get_operator_trip_summary(conn, active_trip["id"])
            catalog_intel = get_catalog_part_intelligence(
                conn, vehicle_id=detail.get("vehicle_id"), part_name=detail.get("part_name")
            )
        trip_item = None
        if active_trip_summary is not None:
            for item in active_trip_summary.get("items", []):
                if int(item["opportunity_id"]) == int(opportunity_id):
                    trip_item = item
                    break
        return render_template(
            "opportunity.html",
            app_name=app.config["APP_NAME"],
            opportunity=detail,
            feedback_outcomes=ALLOWED_FEEDBACK_OUTCOMES,
            failure_types=ALLOWED_FAILURE_TYPES,
            operator_statuses=ALLOWED_OPERATOR_STATUSES,
            active_trip=active_trip,
            active_trip_item=trip_item,
            catalog_intel=catalog_intel,
        )

    # Operator-triggered, budget-capped: exactly one sold-comps search for one
    # discovery target. Never auto-runs and never loops over targets.
    @app.post("/opportunity/<int:opportunity_id>/research-market")
    def opportunity_research_market(opportunity_id: int):
        next_url = _optional_text(request.form.get("next"))
        with _open_database(app, write=True) as conn:
            result = research_discovery_opportunity(conn, opportunity_id, max_searches=1)
        if not result.get("ok"):
            flash(
                result.get("message") or "This opportunity can't be market-researched.",
                "success",
            )
        else:
            flash(
                f"{result['message']} (sold-comps searches used: {result['searches_used']})",
                "success",
            )
        return redirect(next_url or url_for("opportunity", opportunity_id=opportunity_id))

    # Opt-in RockAuto CATALOG fetch (prior data, not market proof). This calls
    # RockAuto (cache-first, rate-limited) - NOT SoldComps. No SoldComps spent.
    @app.post("/opportunity/<int:opportunity_id>/fetch-rockauto")
    def opportunity_fetch_rockauto(opportunity_id: int):
        detail = _load_opportunity_or_404(app, opportunity_id)
        engine = _optional_text(request.form.get("engine"))
        category = _optional_text(request.form.get("category"))
        part = _optional_text(request.form.get("part")) or detail.get("part_name")
        with _open_database(app, write=True) as conn:
            result = lookup_and_store_part(
                conn,
                make=detail.get("make"),
                year=detail.get("year"),
                model=detail.get("model"),
                engine=engine,
                category=category,
                part=part,
                vehicle_id=detail.get("vehicle_id"),
                vehicle_fingerprint=detail.get("vehicle_fingerprint"),
                allow_network=True,
            )
        if result.get("found"):
            flash(
                f"Stored {result['stored']} RockAuto catalog listing(s) for {result['part_name']}: "
                f"brands {result['brands']} (no SoldComps spent; RockAuto requests: {result['searches_used']}).",
                "success",
            )
        else:
            flash(
                "No RockAuto catalog listings found - check engine/category/part "
                f"(RockAuto requests: {result['searches_used']}).",
                "success",
            )
        return redirect(url_for("opportunity", opportunity_id=opportunity_id))


    @app.post("/opportunity/<int:opportunity_id>/status")
    def opportunity_status(opportunity_id: int):
        detail = _load_opportunity_or_404(app, opportunity_id)
        status = _required_text(request.form.get("operator_status"))
        if status not in ALLOWED_OPERATOR_STATUSES:
            abort(400)
        notes = _optional_text(request.form.get("operator_notes"))
        next_url = _optional_text(request.form.get("next"))

        with _open_database(app, write=True) as conn:
            update_opportunity_operator_status(
                conn,
                opportunity_id=detail["opportunity_id"],
                status=status,
                notes=notes,
            )

        flash(f"Operator status updated to {status}.", "success")
        return redirect(next_url or url_for("opportunity", opportunity_id=opportunity_id))

    @app.post("/opportunity/<int:opportunity_id>/feedback")
    def opportunity_feedback(opportunity_id: int):
        detail = _load_opportunity_or_404(app, opportunity_id)
        outcome = _required_text(request.form.get("outcome"))
        if outcome not in ALLOWED_FEEDBACK_OUTCOMES:
            abort(400)

        failure_type = _optional_text(request.form.get("failure_type"))
        if failure_type == "none":
            failure_type = None
        if failure_type is not None and failure_type not in ALLOWED_FAILURE_TYPES:
            abort(400)

        notes = _optional_text(request.form.get("notes"))
        feedback_payload = {
            "opportunity_id": detail["opportunity_id"],
            "vehicle_id": detail["vehicle_id"],
            "vehicle_part_id": detail["vehicle_part_id"],
            "part_fingerprint": detail["part_fingerprint"],
            "vehicle_fingerprint": detail["vehicle_fingerprint"],
            "branch_id": detail["branch_id"],
            "part_name": detail["part_name"],
            "outcome": outcome,
            "pull_difficulty": _optional_int(request.form.get("pull_difficulty")),
            "time_to_find_minutes": _optional_float(request.form.get("time_to_find_minutes")),
            "time_to_pull_minutes": _optional_float(request.form.get("time_to_pull_minutes")),
            "operator_notes": notes,
            "human_feedback_json": {
                "submitted_from": "operator_web",
                "failure_type": failure_type,
            },
            "source": "operator",
        }

        with _open_database(app, write=True) as conn:
            create_field_feedback(conn, feedback_payload)
            if failure_type is not None:
                create_opportunity_failure(
                    conn,
                    {
                        "opportunity_id": detail["opportunity_id"],
                        "vehicle_id": detail["vehicle_id"],
                        "vehicle_part_id": detail["vehicle_part_id"],
                        "part_fingerprint": detail["part_fingerprint"],
                        "vehicle_fingerprint": detail["vehicle_fingerprint"],
                        "branch_id": detail["branch_id"],
                        "failure_type": failure_type,
                        "actual_result": notes or f"Outcome recorded as {outcome}.",
                        "wrong_assumption": detail["scoring_reason"],
                        "source": "operator",
                    },
                )
            active_trip = get_active_operator_trip(conn, branch_id=detail.get("branch_id"))
            if active_trip is not None:
                derived_trip_item_status = _derive_trip_item_status_from_feedback(outcome=outcome)
                if derived_trip_item_status is not None:
                    try:
                        update_trip_item_status(
                            conn,
                            trip_id=active_trip["id"],
                            opportunity_id=detail["opportunity_id"],
                            status=derived_trip_item_status,
                        )
                    except ValueError:
                        pass
            derived_operator_status = _derive_operator_status_from_feedback(
                outcome=outcome,
                current_status=detail.get("operator_status"),
            )
            if derived_operator_status is not None:
                update_opportunity_operator_status(
                    conn,
                    opportunity_id=detail["opportunity_id"],
                    status=derived_operator_status,
                    notes=notes,
                )

            detail_scoring_trace = _json_loads(detail.get("scoring_trace_json"), {})
            detail_is_discovery = (
                bool(detail_scoring_trace.get("is_discovery"))
                or detail.get("opportunity_type") == "discovery"
            )
            if detail_is_discovery and outcome in {"found", "pulled"}:
                updated_trace = dict(detail_scoring_trace)
                updated_trace["research_recommended"] = True
                updated_trace["market_researched"] = False
                set_opportunity_scoring_trace(conn, detail["opportunity_id"], updated_trace)

        flash("Feedback saved.", "success")
        return redirect(url_for("opportunity", opportunity_id=opportunity_id))

