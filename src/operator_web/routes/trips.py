"""Route registration helpers extracted from operator_web.app."""

from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for

from db.repositories import (
    add_opportunity_to_trip,
    cancel_operator_trip,
    complete_operator_trip,
    create_operator_trip,
    get_active_operator_trip,
    get_operator_trip_summary,
    get_vehicle_operator_opportunities,
    update_trip_item_status,
)

from operator_web.support import (
    ALLOWED_TRIP_ITEM_STATUSES,
    _is_high_chance_pull,
    _open_database,
    _optional_float,
    _optional_int,
    _optional_text,
    _present_opportunity_card,
    _present_trip_summary,
    _required_text,
)


def register_trip_routes(app):
    @app.route("/trip/<int:trip_id>")
    def trip(trip_id: int):
        with _open_database(app) as conn:
            trip_summary = get_operator_trip_summary(conn, trip_id)
        if trip_summary is None:
            abort(404)
        presented_trip = _present_trip_summary(trip_summary)
        return render_template(
            "trip.html",
            app_name=app.config["APP_NAME"],
            trip=presented_trip,
            trip_item_statuses=ALLOWED_TRIP_ITEM_STATUSES,
        )

    @app.post("/trip/start")
    def trip_start():
        branch_id = _optional_int(request.form.get("branch_id"))
        notes = _optional_text(request.form.get("notes"))
        entry_fee = _optional_float(request.form.get("entry_fee"))
        gas_cost = _optional_float(request.form.get("gas_cost"))
        with _open_database(app, write=True) as conn:
            existing_trip = get_active_operator_trip(conn, branch_id=branch_id)
            if existing_trip is not None:
                flash("Active trip already exists for this branch.", "success")
                return redirect(url_for("trip", trip_id=existing_trip["id"]))
            trip_id = create_operator_trip(
                conn,
                branch_id=branch_id,
                entry_fee=entry_fee,
                gas_cost=gas_cost,
                notes=notes,
            )
        flash("Trip started.", "success")
        return redirect(url_for("trip", trip_id=trip_id))

    @app.post("/trip/<int:trip_id>/complete")
    def trip_complete(trip_id: int):
        notes = _optional_text(request.form.get("notes"))
        with _open_database(app, write=True) as conn:
            complete_operator_trip(conn, trip_id, notes=notes)
        flash("Trip completed.", "success")
        return redirect(url_for("trip", trip_id=trip_id))

    @app.post("/trip/<int:trip_id>/cancel")
    def trip_cancel(trip_id: int):
        notes = _optional_text(request.form.get("notes"))
        with _open_database(app, write=True) as conn:
            cancel_operator_trip(conn, trip_id, notes=notes)
        flash("Trip cancelled.", "success")
        return redirect(url_for("trip", trip_id=trip_id))

    @app.post("/trip/<int:trip_id>/add-opportunity/<int:opportunity_id>")
    def trip_add_opportunity(trip_id: int, opportunity_id: int):
        next_url = _optional_text(request.form.get("next"))
        with _open_database(app, write=True) as conn:
            add_opportunity_to_trip(conn, trip_id, opportunity_id)
        flash("Opportunity added to trip.", "success")
        return redirect(next_url or url_for("trip", trip_id=trip_id))

    @app.post("/trip/<int:trip_id>/add-vehicle/<int:vehicle_id>")
    def trip_add_vehicle(trip_id: int, vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        with _open_database(app, write=True) as conn:
            opportunity_rows = get_vehicle_operator_opportunities(conn, vehicle_id)
            opportunities = [_present_opportunity_card(row) for row in opportunity_rows]
            high_chance = [opp for opp in opportunities if _is_high_chance_pull(opp)]
            for opportunity in high_chance:
                add_opportunity_to_trip(conn, trip_id, int(opportunity["opportunity_id"]))
        flash(f"Added {len(high_chance)} high chance pull(s) to trip.", "success")
        return redirect(next_url or url_for("trip", trip_id=trip_id))

    @app.post("/trip/<int:trip_id>/item/<int:opportunity_id>/status")
    def trip_item_status(trip_id: int, opportunity_id: int):
        status = _required_text(request.form.get("status"))
        if status not in ALLOWED_TRIP_ITEM_STATUSES:
            abort(400)
        next_url = _optional_text(request.form.get("next"))
        with _open_database(app, write=True) as conn:
            update_trip_item_status(conn, trip_id, opportunity_id, status)
        flash(f"Trip item marked {status}.", "success")
        return redirect(next_url or url_for("trip", trip_id=trip_id))

