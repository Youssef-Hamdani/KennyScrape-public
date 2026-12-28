"""Route registration helpers extracted from operator_web.app."""

from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for

from agent.opportunities.candidate_ideas import build_candidate_ideas
from agent.opportunities.discovery import build_discovery_candidates
from agent.research.manual import research_manual_vehicle_part_check, research_vehicle_part
from agent.tools.tools import get_vehicle_parts
from db.repositories import (
    count_market_research_queue_items,
    create_field_feedback,
    create_manual_vehicle_part_check,
    enqueue_market_research_item,
    get_active_operator_trip,
    get_catalog_part_intelligence,
    get_operator_trip_summary,
    get_vehicle_header,
    get_vehicle_operator_opportunities,
    get_vehicle_part_by_name,
    list_manual_vehicle_part_checks,
    list_market_research_queue_items,
    list_part_catalog,
)
from pipelines.opportunity_pipeline import OpportunityPipeline

from operator_web.support import (
    ALLOWED_FIELD_NOTE_OUTCOMES,
    ALLOWED_MANUAL_CHECK_STATES,
    DATA_TO_COLLECT_CHECKLIST,
    _bool_query_param,
    _is_high_chance_pull,
    _open_database,
    _optional_int,
    _optional_text,
    _present_candidate_idea,
    _present_market_research_queue_item,
    _present_opportunity_card,
    _present_vehicle_overview,
    _run_market_research_queue_worker,
    _start_market_research_queue_worker,
    _required_text,
)


def register_vehicle_routes(app):
    @app.route("/vehicle/<int:vehicle_id>")
    def vehicle(vehicle_id: int):
        include_closed = _bool_query_param(request.args.get("include_closed"))
        include_test_data = _bool_query_param(request.args.get("include_test_data"))
        with _open_database(app) as conn:
            header = get_vehicle_header(conn, vehicle_id)
            if header is None:
                abort(404)
            opportunity_rows = get_vehicle_operator_opportunities(
                conn,
                vehicle_id,
                include_closed=include_closed,
                include_test_data=include_test_data,
            )
            branch_id = header.get("branch_id")
            active_trip = get_active_operator_trip(conn, branch_id=branch_id)
            active_trip_summary = None
            if active_trip is not None:
                active_trip_summary = get_operator_trip_summary(conn, active_trip["id"])
            part_catalog = list_part_catalog(conn)
            manual_checks = list_manual_vehicle_part_checks(conn, vehicle_id)
            catalog_intel_rows = get_catalog_part_intelligence(conn, vehicle_id=vehicle_id)
            market_research_queue_items = list_market_research_queue_items(conn, vehicle_id=vehicle_id)
            market_research_queue_counts = count_market_research_queue_items(conn, vehicle_id=vehicle_id)

        opportunities = [_present_opportunity_card(row) for row in opportunity_rows]
        presented_market_research_queue_items = [
            _present_market_research_queue_item(queue_item)
            for queue_item in market_research_queue_items
        ]
        queue_item_by_opportunity_id: dict[int, dict] = {}
        queue_item_by_vehicle_part_id: dict[int, dict] = {}
        for queue_item in presented_market_research_queue_items:
            opportunity_key = _optional_int(queue_item.get("opportunity_id"))
            vehicle_part_key = _optional_int(queue_item.get("vehicle_part_id"))
            if opportunity_key is not None and opportunity_key not in queue_item_by_opportunity_id:
                queue_item_by_opportunity_id[opportunity_key] = queue_item
            if vehicle_part_key is not None and vehicle_part_key not in queue_item_by_vehicle_part_id:
                queue_item_by_vehicle_part_id[vehicle_part_key] = queue_item
        trip_item_by_opportunity = {}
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
            opportunity["market_queue_item"] = (
                queue_item_by_opportunity_id.get(int(opportunity["opportunity_id"]))
                or queue_item_by_vehicle_part_id.get(int(opportunity["vehicle_part_id"]))
            )

        # Catalog (RockAuto) intelligence by part name (prior data, not market proof).
        catalog_intel_by_part = {}
        for intel_row in catalog_intel_rows:
            key = (intel_row.get("part_name") or "").strip().lower()
            if key and key not in catalog_intel_by_part:
                catalog_intel_by_part[key] = intel_row
        for opp in opportunities:
            opp["catalog_intel"] = catalog_intel_by_part.get((opp.get("part_name") or "").strip().lower())

        high_chance = [opp for opp in opportunities if _is_high_chance_pull(opp)]
        explore = [opp for opp in opportunities if not _is_high_chance_pull(opp)]
        vehicle_overview = _present_vehicle_overview(header, opportunities)

        # Free candidate ideas (heuristic; no sold-comps), excluding already-saved parts.
        saved_part_ids = {
            int(opp["vehicle_part_id"]) for opp in opportunities if opp.get("vehicle_part_id") is not None
        }
        candidate_ideas = []
        try:
            vehicle_parts_summary = get_vehicle_parts(vehicle_id)
            candidate_ideas = [
                _present_candidate_idea(idea)
                for idea in build_candidate_ideas(
                    vehicle_parts_summary, exclude_vehicle_part_ids=saved_part_ids
                )
            ]
            for idea in candidate_ideas:
                idea["catalog_intel"] = catalog_intel_by_part.get(
                    (idea.get("part_name") or "").strip().lower()
                )
                idea_vehicle_part_id = _optional_int(idea.get("vehicle_part_id"))
                idea["market_queue_item"] = (
                    queue_item_by_vehicle_part_id.get(idea_vehicle_part_id)
                    if idea_vehicle_part_id is not None
                    else None
                )
        except Exception:  # noqa: BLE001 - candidate ideas are best-effort, never block the page
            candidate_ideas = []

        auto_refresh_market_queue = any(
            queue_item["status"] in {"queued", "researching"}
            for queue_item in presented_market_research_queue_items
        )

        return render_template(
            "vehicle.html",
            app_name=app.config["APP_NAME"],
            vehicle=vehicle_overview,
            high_chance=high_chance,
            explore=explore,
            candidate_ideas=candidate_ideas,
            part_catalog=part_catalog,
            field_note_outcomes=ALLOWED_FIELD_NOTE_OUTCOMES,
            manual_checks=manual_checks,
            manual_check_states=ALLOWED_MANUAL_CHECK_STATES,
            include_closed=include_closed,
            active_trip=active_trip,
            data_to_collect_checklist=DATA_TO_COLLECT_CHECKLIST,
            market_research_queue_items=presented_market_research_queue_items,
            market_research_queue_counts=market_research_queue_counts,
            auto_refresh_market_queue=auto_refresh_market_queue,
        )

    # Manual part inspection. Saves a field note; only spends a search if the
    # operator ticked "Research market". Page loads never reach here.
    @app.post("/vehicle/<int:vehicle_id>/check-part")
    def vehicle_check_part(vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        part_name = _optional_text(request.form.get("part_name"))
        physically_there_value = request.form.get("physically_there")
        physically_there = (
            True if physically_there_value is None else _bool_query_param(physically_there_value)
        )
        state = _optional_text(request.form.get("state")) or "unknown"
        present = _bool_query_param(request.form.get("present")) if physically_there else None
        notes = _optional_text(request.form.get("notes"))
        oem = _optional_text(request.form.get("oem"))
        side = _optional_text(request.form.get("side"))
        color = _optional_text(request.form.get("color"))
        trim = _optional_text(request.form.get("trim"))
        wants_research = _bool_query_param(request.form.get("research"))

        with _open_database(app, write=True) as conn:
            check = create_manual_vehicle_part_check(
                conn,
                vehicle_id,
                part_name=part_name,
                notes=notes,
                present=present,
                state=state,
                oem=oem,
                side=side,
                color=color,
                trim=trim,
                physically_there=physically_there,
            )
            if not check.get("ok"):
                flash("Pick a catalog part that exists on this vehicle.", "success")
                return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

            if not wants_research:
                flash(f"Checked {check['part_name']} -> {check['outcome']} (no search used).", "success")
                return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

            result = research_manual_vehicle_part_check(
                conn,
                vehicle_id,
                check["vehicle_part_id"],
                feedback_id=check["feedback_id"],
                observed_notes=notes,
                oem=oem,
                side=side,
                color=color,
                trim=trim,
                max_searches=1,
            )
        if not result.get("ok"):
            flash(
                f"Checked {check['part_name']}. {result.get('message') or 'Could not research the market.'}",
                "success",
            )
        else:
            flash(
                f"Checked {check['part_name']}. {result['message']} "
                f"(sold-comps searches used: {result['searches_used']})",
                "success",
            )
        return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

    # Free candidate generation: saves discovery targets only. NO sold-comps.
    @app.post("/vehicle/<int:vehicle_id>/generate-candidates")
    def vehicle_generate_candidates(vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        with _open_database(app, write=True) as conn:
            header = get_vehicle_header(conn, vehicle_id)
            if header is None:
                abort(404)
        vehicle_parts_summary = get_vehicle_parts(vehicle_id)
        discovery_candidate_parts = build_discovery_candidates(vehicle_parts_summary)
        triage_output = {
            "vehicle_id": vehicle_id,
            "discovery_candidate_parts": discovery_candidate_parts,
        }
        with _open_database(app, write=True) as conn:
            existing = {
                int(o["vehicle_part_id"])
                for o in get_vehicle_operator_opportunities(conn, vehicle_id, include_test_data=True)
            }
        saved = OpportunityPipeline()._save_discovery_opportunities(
            vehicle_parts_summary, triage_output, already_saved_part_ids=existing
        )
        flash(
            f"Generated {len(saved)} discovery target(s) for free (no searches used).",
            "success",
        )
        return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

    # Budget-capped manual research of one part: exactly one sold-comps search.
    @app.post("/vehicle/<int:vehicle_id>/research-part")
    def vehicle_research_part(vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        vehicle_part_id = _optional_int(request.form.get("vehicle_part_id"))
        part_name = _optional_text(request.form.get("part_name"))
        with _open_database(app, write=True) as conn:
            if vehicle_part_id is None and part_name is not None:
                resolved = get_vehicle_part_by_name(conn, vehicle_id, part_name)
                if resolved is not None:
                    vehicle_part_id = int(resolved["vehicle_part_id"])
            if vehicle_part_id is None:
                flash("Could not find that part on this vehicle.", "success")
                return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))
            result = research_vehicle_part(
                conn,
                vehicle_id,
                vehicle_part_id,
                observed_notes=_optional_text(request.form.get("notes")),
                oem=_optional_text(request.form.get("oem")),
                side=_optional_text(request.form.get("side")),
                color=_optional_text(request.form.get("color")),
                trim=_optional_text(request.form.get("trim")),
                max_searches=1,
            )
        if not result.get("ok"):
            flash(result.get("message") or "Could not research that part.", "success")
        else:
            flash(
                f"{result['message']} (sold-comps searches used: {result['searches_used']})",
                "success",
            )
        return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

    @app.post("/vehicle/<int:vehicle_id>/research-queue/add")
    def vehicle_research_queue_add(vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        vehicle_part_id = _optional_int(request.form.get("vehicle_part_id"))
        part_name = _optional_text(request.form.get("part_name"))
        request_kind = _required_text(request.form.get("request_kind"))
        opportunity_id = _optional_int(request.form.get("opportunity_id"))

        if vehicle_part_id is None or part_name is None:
            abort(400)

        with _open_database(app, write=True) as conn:
            queue_item = enqueue_market_research_item(
                conn,
                vehicle_id=vehicle_id,
                vehicle_part_id=vehicle_part_id,
                part_name=part_name,
                request_kind=request_kind,
                opportunity_id=opportunity_id,
            )

        if queue_item.get("created"):
            flash(f"Added {part_name} to the market research queue.", "success")
        else:
            flash(f"{part_name} is already in the market research queue.", "success")
        return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

    @app.post("/vehicle/<int:vehicle_id>/research-queue/start")
    def vehicle_research_queue_start(vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        with _open_database(app) as conn:
            queue_counts = count_market_research_queue_items(conn, vehicle_id=vehicle_id)

        if queue_counts["queued"] <= 0 and queue_counts["researching"] <= 0:
            flash("No queued market research items for this vehicle.", "success")
            return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

        if app.config.get("MARKET_QUEUE_SYNC"):
            _run_market_research_queue_worker(app)
            flash("Processed the queued market research items.", "success")
        else:
            started = _start_market_research_queue_worker(app)
            if started:
                flash("Started the market research queue. This page will refresh while items complete.", "success")
            else:
                flash("Market research queue is already running. This page will refresh while items complete.", "success")
        return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

    # Save a field note for a catalog part (observed status). NO sold-comps.
    @app.post("/vehicle/<int:vehicle_id>/add-part")
    def vehicle_add_part(vehicle_id: int):
        next_url = _optional_text(request.form.get("next"))
        part_name = _optional_text(request.form.get("part_name"))
        outcome = _optional_text(request.form.get("outcome")) or "unknown"
        if outcome not in ALLOWED_FIELD_NOTE_OUTCOMES:
            abort(400)
        notes = _optional_text(request.form.get("notes"))
        oem = _optional_text(request.form.get("oem"))
        with _open_database(app, write=True) as conn:
            resolved = get_vehicle_part_by_name(conn, vehicle_id, part_name) if part_name else None
            if resolved is None:
                flash("Pick a catalog part that exists on this vehicle.", "success")
                return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))
            create_field_feedback(
                conn,
                {
                    "vehicle_id": vehicle_id,
                    "vehicle_part_id": int(resolved["vehicle_part_id"]),
                    "part_name": resolved["part_name"],
                    "outcome": outcome,
                    "operator_notes": notes,
                    "human_feedback_json": {"submitted_from": "operator_web_add_part", "oem": oem},
                    "source": "operator",
                },
            )
        flash(f"Field note saved: {resolved['part_name']} -> {outcome}.", "success")
        return redirect(next_url or url_for("vehicle", vehicle_id=vehicle_id))

