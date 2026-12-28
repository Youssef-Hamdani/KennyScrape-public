# Project Map

## Root Entrypoints
- `main.py`: central CLI / control panel under `src/`. It exposes `scrape`, `opportunities`, `market`, and `all`.

## Commands
- `scrape`
  file/function: `src/main.py` -> `run_scrape()` -> `src/pipelines/kenny_inventory_pipeline.py::KennyInventoryPipeline.Run`
  purpose: runs the Kenny inventory scrape and ingestion pipeline with the same default branch/date configuration that `src/main.py` already used
  status: fully wired
- `opportunities`
  file/function: `src/main.py` -> `run_opportunities()` -> `src/pipelines/opportunity_pipeline.py::OpportunityPipeline.Run`
  purpose: runs the triage + opportunity pipeline for a supplied `--vehicle-id` or the newest eligible vehicle from `pick_recent_vehicle()`
  status: fully wired
- `market`
  file/function: `src/main.py` -> `run_market()` -> `src/processing/market_lookup.py::run_sold_market_lookup`
  purpose: runs direct sold-comps market lookup and persistence when an explicit target is supplied with `--vehicle-part-id`, `--vehicle-vin`, or `--vehicle-url`
  status: fully wired for explicit targets; prints `not wired yet` when no target is provided
- `all`
  file/function: `src/main.py` -> `run_all()`
  purpose: runs scrape, then the standalone market step if a target is explicitly supplied, then the opportunity pipeline
  status: fully wired, with the market stage intentionally skipping to `not wired yet` when no explicit market target is provided

## External / Dynamic Entrypoints
- `scripts/run_operator_web.py`: manual Flask app launcher that calls `src/operator_web/app.py::create_app`.
- `src/operator_web/app.py`: app factory and direct Flask runner. Dynamic HTTP entrypoint, not called from `src/main.py`.
- `src/operator_web/routes/dashboard.py`: registers GET routes for dashboard and branch/catalog browsing.
- `src/operator_web/routes/vehicles.py`: registers GET/POST routes for vehicle detail, candidate generation, manual part checks, manual market research, and queue actions.
- `src/operator_web/routes/opportunities.py`: registers GET/POST routes for opportunity detail, discovery market research, RockAuto fetches, status updates, and feedback capture.
- `src/operator_web/routes/trips.py`: registers GET/POST routes for operator trip lifecycle and trip item state changes.
- `src/operator_web/queue_workers.py`: background thread worker for queued market research. This is a dynamic runtime entrypoint started by the web app.
- `scripts/rockauto_lookup.py`: manual catalog-intelligence CLI for RockAuto lookups. It remains a standalone manual tool.
- `scripts/record_feedback.py`: manual CLI for recording operator field feedback and failure memory.
- `src/agent/tools/tools.py`: programmatic tool surface for agent-style calls. It is a callable helper layer, not a root CLI entrypoint.

## Utility / Support Modules
- `src/pipelines/`: static orchestration layer. `kenny_inventory_pipeline.py` owns the scrape pipeline, and `opportunity_pipeline.py` owns triage/market/opportunity persistence flow.
- `src/processing/`: scrape ingestion, VIN decoding, market lookup, and catalog support functions used by pipelines.
- `src/db/` and `src/db/repos/`: SQLite connection, schema, and repository helpers shared across pipelines, scripts, and the web app.
- `src/clients/KennyScraper/`: Kenny-specific scraping/browser client code, branch constants, URL builders, and scraped object models.
- `src/clients/Ebay/`: sold-comps lookup client used by market research workflows.
- `src/clients/VinEnrich/`: VIN enrichment client helpers used during scrape enrichment.
- `src/agent/workflows/`: deterministic and optional-LLM triage/market reasoning layers.
- `src/agent/opportunities/`: discovery, scoring, and memory-context helpers used by the opportunity pipeline.
- `src/agent/research/`: one-shot manual/discovery research helpers used by the operator UI and queue worker.
- `src/agent/catalog/` and `src/catalog_sources/`: RockAuto catalog lookup and catalog-intelligence support modules.
- `src/operator_web/`: Flask UI, route registration, queue worker, presenters, templates, and helpers for operator-facing workflows.
- `src/scripts/`: project-local smoke tests and developer test runners for the agent, market, triage, and operator flows.
- `scripts/`: top-level manual utilities and legacy runners that are still useful but are not part of the normalized root CLI.
- `data/`: runtime or exported data artifacts used outside the source tree.
- `non_code/`: planning notes, architecture assets, images, and other documentation/reference material.
- `.agents/` and `.claude/`: local agent/tooling support directories rather than application runtime entrypoints.
