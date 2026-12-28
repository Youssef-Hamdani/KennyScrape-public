"""Flask operator UI app factory."""

from __future__ import annotations

import threading
from pathlib import Path

from flask import Flask

from agent.catalog.rockauto_lookup import lookup_and_store_part as _default_lookup_and_store_part
from operator_web.routes.dashboard import register_dashboard_routes
from operator_web.routes.opportunities import register_opportunity_routes
from operator_web.routes.trips import register_trip_routes
from operator_web.routes.vehicles import register_vehicle_routes
from operator_web.support import DEFAULT_DB_PATH, DEFAULT_SCHEMA_PATH, _run_discovery_opportunity_market_research, _run_vehicle_part_market_research

lookup_and_store_part = _default_lookup_and_store_part


def create_app(
    db_path: str | Path | None = None,
    schema_path: str | Path | None = None,
    *,
    market_queue_sync: bool = False,
    market_queue_processors: dict | None = None,
) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).resolve().parent / "templates"),
        static_folder=str(Path(__file__).resolve().parent / "static"),
    )
    app.config["SECRET_KEY"] = "scrapyard-operator-local"
    app.config["DB_PATH"] = Path(db_path or DEFAULT_DB_PATH)
    app.config["SCHEMA_PATH"] = Path(schema_path or DEFAULT_SCHEMA_PATH)
    app.config["APP_NAME"] = "Scrapyard Operator"
    app.config["MARKET_QUEUE_SYNC"] = market_queue_sync
    app.config["MARKET_QUEUE_PROCESSORS"] = {
        "discovery_opportunity": (
            (market_queue_processors or {}).get("discovery_opportunity")
            or _run_discovery_opportunity_market_research
        ),
        "vehicle_part": (
            (market_queue_processors or {}).get("vehicle_part")
            or _run_vehicle_part_market_research
        ),
    }
    app.extensions["market_research_queue"] = {
        "lock": threading.Lock(),
        "running": False,
    }

    @app.template_filter("money")
    def money_filter(value) -> str:
        if value is None:
            return "-"
        return f"${float(value):,.2f}"

    @app.template_filter("score")
    def score_filter(value) -> str:
        if value is None:
            return "-"
        return f"{float(value):.2f}"

    @app.template_filter("pct")
    def pct_filter(value) -> str:
        if value is None:
            return "-"
        return f"{round(float(value) * 100)}"

    register_dashboard_routes(app)
    register_vehicle_routes(app)
    register_opportunity_routes(app, lookup_and_store_part=lookup_and_store_part)
    register_trip_routes(app)
    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=5000, debug=True)
