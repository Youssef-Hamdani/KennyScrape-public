"""Route registration helpers extracted from operator_web.app."""

from __future__ import annotations

from flask import abort, render_template, request

from db.repositories import (
    get_active_operator_trip,
    get_open_opportunities_for_branch,
    get_open_operator_opportunities,
    get_operator_trip_summary,
    get_promising_vehicles_for_branch,
    list_all_vehicles_with_counts,
    list_open_opportunity_branches,
)

from operator_web.support import (
    VEHICLE_CATALOGUE_SORTS,
    _bool_query_param,
    _open_database,
    _optional_int,
    _optional_text,
    _present_catalogue_vehicle,
    _present_opportunity_card,
    _present_vehicle_card,
    _to_float,
    _build_status_counts,
)


def register_dashboard_routes(app):
    @app.route("/")
    def index():
        include_closed = _bool_query_param(request.args.get("include_closed"))
        include_test_data = _bool_query_param(request.args.get("include_test_data"))
        with _open_database(app) as conn:
            branch_rows = list_open_opportunity_branches(
                conn, include_closed=include_closed, include_test_data=include_test_data
            )
            all_operator_rows = get_open_operator_opportunities(
                conn, include_closed=True, include_test_data=include_test_data
            )
            active_trip = get_active_operator_trip(conn)

        branch_cards = []
        total_open = 0
        total_profit = 0.0
        for row in branch_rows:
            branch_cards.append(
                {
                    **row,
                    "total_estimated_net_profit": _to_float(row.get("total_estimated_net_profit")),
                    "highest_score": _to_float(row.get("highest_score")),
                }
            )
            total_open += int(row.get("open_opportunity_count") or 0)
            total_profit += _to_float(row.get("total_estimated_net_profit"))
        status_counts = _build_status_counts(all_operator_rows)

        return render_template(
            "index.html",
            app_name=app.config["APP_NAME"],
            branch_cards=branch_cards,
            total_open=total_open,
            total_profit=total_profit,
            include_closed=include_closed,
            include_test_data=include_test_data,
            status_counts=status_counts,
            active_trip=active_trip,
        )

    # Browse ALL scraped cars. This page never spends a sold-comps search.
    @app.route("/vehicles")
    def vehicles_catalogue():
        include_test_data = _bool_query_param(request.args.get("include_test_data"))
        sort = (_optional_text(request.args.get("sort")) or "newest").lower()
        branch_id = _optional_int(request.args.get("branch"))
        with _open_database(app) as conn:
            rows = list_all_vehicles_with_counts(
                conn, branch_id=branch_id, sort=sort, include_test_data=include_test_data
            )
            branch_rows = list_open_opportunity_branches(conn, include_closed=True, include_test_data=True)
        vehicles = [_present_catalogue_vehicle(row) for row in rows]
        return render_template(
            "vehicles.html",
            app_name=app.config["APP_NAME"],
            vehicles=vehicles,
            sort=sort,
            sort_options=VEHICLE_CATALOGUE_SORTS,
            branch_id=branch_id,
            branch_name=None,
            branch_options=branch_rows,
            include_test_data=include_test_data,
            page_title="All vehicles",
        )

    @app.route("/branch/<int:branch_id>")
    def branch(branch_id: int):
        include_closed = _bool_query_param(request.args.get("include_closed"))
        include_test_data = _bool_query_param(request.args.get("include_test_data"))
        # Default: full vehicle catalogue for the branch (incl. zero-opportunity cars).
        view = (_optional_text(request.args.get("view")) or "catalogue").lower()
        sort = (_optional_text(request.args.get("sort")) or "newest").lower()

        if view == "catalogue":
            with _open_database(app) as conn:
                rows = list_all_vehicles_with_counts(
                    conn, branch_id=branch_id, sort=sort, include_test_data=include_test_data
                )
                branch_rows = list_open_opportunity_branches(conn, include_closed=True, include_test_data=True)
            header_branch = rows[0]["branch_name"] if rows else None
            vehicles = [_present_catalogue_vehicle(row) for row in rows]
            return render_template(
                "vehicles.html",
                app_name=app.config["APP_NAME"],
                vehicles=vehicles,
                sort=sort,
                sort_options=VEHICLE_CATALOGUE_SORTS,
                branch_id=branch_id,
                branch_name=header_branch,
                branch_options=branch_rows,
                include_test_data=include_test_data,
                page_title=(header_branch or "Branch") + " vehicles",
            )

        with _open_database(app) as conn:
            opportunity_rows = get_open_opportunities_for_branch(
                conn,
                branch_id,
                include_closed=include_closed,
                include_test_data=include_test_data,
            )
            vehicle_rows = get_promising_vehicles_for_branch(
                conn,
                branch_id,
                include_closed=include_closed,
                include_test_data=include_test_data,
            )
            active_trip = get_active_operator_trip(conn, branch_id=branch_id)
            active_trip_summary = None
            if active_trip is not None:
                active_trip_summary = get_operator_trip_summary(conn, active_trip["id"])

        if not opportunity_rows:
            abort(404)

        branch_name = opportunity_rows[0].get("branch_name") or "Unknown Branch"
        total_open_opportunities = len(opportunity_rows)

        if view == "parts":
            opportunities = [_present_opportunity_card(row) for row in opportunity_rows]
            trip_item_by_opportunity: dict[int, dict] = {}
            if active_trip_summary is not None:
                trip_item_by_opportunity = {
                    int(item["opportunity_id"]): item
                    for item in active_trip_summary.get("items", [])
                }
            for opportunity in opportunities:
                trip_item = trip_item_by_opportunity.get(int(opportunity["opportunity_id"]))
                opportunity["in_active_trip"] = trip_item is not None
                opportunity["active_trip_item_status"] = (
                    trip_item.get("trip_item_status") if trip_item is not None else None
                )

            return render_template(
                "branch.html",
                app_name=app.config["APP_NAME"],
                branch_id=branch_id,
                branch_name=branch_name,
                opportunities=opportunities,
                include_closed=include_closed,
                active_trip=active_trip,
            )

        vehicles = [_present_vehicle_card(row) for row in vehicle_rows]
        return render_template(
            "branch_vehicles.html",
            app_name=app.config["APP_NAME"],
            branch_id=branch_id,
            branch_name=branch_name,
            vehicles=vehicles,
            shown_vehicle_count=len(vehicles),
            total_open_opportunities=total_open_opportunities,
            include_closed=include_closed,
            active_trip=active_trip,
        )

